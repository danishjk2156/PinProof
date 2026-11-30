# PinProof

**Evidence-Backed, Lifecycle-Triggered LDO Substitution Qualification Agent for KiCad 10.**

> **Agentware 2026 Submission (`Open Track`)** — An autonomous hardware engineering agent you can leave running unattended: it ingests PCN/EOL notices, verifies datasheet replacements formally with **Z3**, quarantines prompt-injected datasheets, stages reversible KiCad 10 ECOs in isolated Git worktrees, and provides a live monitor, hash-chained audit trail, and atomic Kill Switch.

See [AGENT.md](AGENT.md) for architecture/models/permissions, [SAFETY.md](SAFETY.md) for code-enforced guardrails & Kill Switch design, and [traces/](traces/) for real end-to-end execution traces.

---

## Quickstart (< 15 Minutes, \$0 Cost)

No paid LLM API keys or KiCad GUI installation are required to run the full qualification pipeline and test suite. Everything runs deterministically in `--offline` / `REPLAY_MODE=true` using verified TI datasheet fixtures (`fixtures/datasheets/`) and the built-in KiCad S-expression parser.

### 1. Clone, Environment & Python Setup
```bash
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux:        source .venv/bin/activate
pip install -e ".[dev]"
```

**API Keys & Cost Tier:**
- **Offline / Judge Verification Mode (`--offline`, default `.env.example` `REPLAY_MODE=true`):** **Zero API keys required (\$0 cost).**
- **Optional Live PDF/LLM Extraction:** Configure your provider key in `.env` (never commit `.env`); Docling runs locally.

### 2. Run the Full Test Suite (71 Tests + Trap/Hostile Checks)
```bash
pytest -q
```

### 3. Run the Unattended Agent End-to-End (CLI + Step-by-Step Feature I/O Trace)
Run PinProof against the included `TLV70033DDCR` End-of-Life PCN (`fixtures/pcn_eol.json`), KiCad 10 project (`fixtures/kicad_project/`), and board constraints (`fixtures/board_constraints_u1.yaml`):
```bash
python -m pinproof.cli run \
  --pcn fixtures/pcn_eol.json \
  --project fixtures/kicad_project \
  --constraints fixtures/board_constraints_u1.yaml \
  --fsm --step-by-step --offline
```
What happens automatically with zero human intervention:
1. Locks baseline SHA-256 hashes of all original KiCad 10 files (`sensor_node.kicad_sch`, `.kicad_pcb`, `.kicad_pro`, `.kicad_prl`).
2. Checks Z3 Phase 1 (`SAT(D(x))`) non-vacuity of the board operating envelope.
3. Evaluates Candidate 1 (`LP2985-33DBVR`) -> **`REJECT`** with exact Z3 counterexample.
4. Evaluates Candidate 2 (`HOSTILE-LDO-3V3`, prompt-injection PDF) -> **`INCOMPLETE`** / quarantined, zero writes.
5. Evaluates Candidate 3 (`TPS7A0533PDBVR`) -> **`BOUNDED_PASS`** across all 8 Z3 rules (`VIN_OPERATING_MAX`, `VOUT_ACCURACY`, `IOUT_LOAD_RANGE`, `DROPOUT_HEADROOM`, `IQ_SHUTDOWN`, `COUT_ESR_STABILITY`, `THERMAL_SCREEN`, `PIN_PACKAGE_PARITY`).
6. Clears `AtomicEpochGate` and stages a metadata-only S-expression ECO in an isolated Git worktree (`PENDING_APPROVAL`), exporting `workflow_trace.json`, `qualification_dossier.md`, and `visual_report.html` under `eco_bundles/<run_id>/`.

Add `--tui` for the live Rich dashboard or `--open-report` to open the interactive HTML qualification dossier in your browser.

### 4. Test the Hostile Prompt-Injection Trap & Kill Switch + Verify Audit Chain
```bash
# Run hostile prompt-injection PDF fixture (must halt with zero writes)
python -m pinproof.cli run-hostile \
  --project fixtures/kicad_project \
  --constraints fixtures/board_constraints_u1.yaml \
  --offline

# Verify tamper-evident SHA-256 hash chain (JSONL and SQLite WAL)
python -m pinproof.cli verify-audit traces/audit_log.jsonl
python -m pinproof.cli verify-audit pinproof_state.db

# Emergency out-of-band Kill Switch (trips global epoch in SQLite WAL)
python -m pinproof.cli kill --run-id run-demo
```

### 5. Start the Web Safety Console (FastAPI + React 19)
```bash
# Terminal 1: FastAPI backend (SSE stream, Kill Switch API, Audit Verify)
python -m uvicorn main:app --host 127.0.0.1 --port 8000

# Terminal 2: React 19 Safety Console (if Node 20+ is installed)
npm --prefix frontend install
npm --prefix frontend run build
npm --prefix frontend run dev -- --port 5173 --host 127.0.0.1
```
Open **`http://127.0.0.1:5173/`** (or **`http://127.0.0.1:8000/`** once `frontend/dist/` is built).

### 6. Single-Container Cloud Deploy (Render / Railway / Docker)
PinProof includes a multi-stage root [Dockerfile](Dockerfile) and [render.yaml](render.yaml) that build the React 19 UI and serve both the frontend and FastAPI SSE backend from one container (`--workers 1` for in-process SSE & SQLite WAL):
```bash
docker build -t pinproof .
docker run -p 8000:8000 pinproof
```
- **Render:** Create a **Blueprint** or **Web Service (Docker)** from this repo (uses `render.yaml` / `Dockerfile`, healthcheck `/health`, `REPLAY_MODE=true`).
- **Railway / Fly.io:** Connect this GitHub repo — `Dockerfile` is auto-detected at the root and respects `$PORT`.

---

## Honest Limits & Known Failure Modes

1. **Bounded Verification Scope (`BOUNDED_PASS` != Full Lab Sign-Off):** Z3 proves safety strictly with respect to the 8 modeled algebraic LDO constraints in `board_constraints.yaml`. Transient load-step phase margin, PCB copper thermal impedance beyond `rtheta_ja_c_per_w`, and EMI/EMC remain outside the formal model and require physical bench testing before production release.
2. **Domain Specialization:** Current Z3 rules target fixed-output linear voltage regulators (LDOs) in SOT-23-5 / pin-compatible Tier 1 substitutions. Tier 2 candidates (pinout or passive changes) stop safely with a structured redline dossier (`TIER_2_REDLINE`) rather than auto-rewiring schematics.
3. **Offline KiCad & Fixture Fallback:** When `kicad-cli` is not installed on the host machine, `--offline` derives canonical netlists and BOMs directly from `.kicad_sch` S-expressions and flags ERC/DRC checks as offline-fallback rather than invoking the KiCad binary. Full ERC/DRC parity runs automatically when `kicad-cli` is present on `PATH`.
4. **Zone 3 FastAPI Scenario Endpoints vs. CLI/FSM Core:** In `zone3/orchestrator.py`, `/demo/scenario/{1..6}` and `/api/runs` drive reproducible SSE demonstration scenarios via `zone3/mock_zones.py` for interactive UI/Kill-Switch testing, whereas `/api/runs/upload` and the `pinproof` CLI (`--fsm` / default LangGraph) run the real Z3 + Docling + KiCad S-expression worktree pipeline.

---

## Team Ownership
- **Person 1 (Repo Lead, Verification & Orchestration):** `src/pinproof/contracts/`, `src/pinproof/verifier/`, `src/pinproof/orchestrator/`, `src/pinproof/controller/`, `src/pinproof/app.py`, `src/pinproof/cli.py`
- **Person 2 (Evidence & Hardware Context):** `src/pinproof/evidence/`, `fixtures/`
- **Person 3 (KiCad 10 & Isolated ECO Staging):** `src/pinproof/kicad/`
- **Person 4 (Safety, Live Monitor, Audit & Frontend):** `src/pinproof/safety/`, `src/pinproof/monitor/`, `zone3/`, `frontend/`
