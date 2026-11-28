# PinProof

**Evidence-Backed, Lifecycle-Triggered LDO Substitution Qualification Agent for KiCad 10.**

PinProof ingests a component lifecycle alert (PCN/EOL), inspects the affected LDO in a KiCad 10 project, validates replacement candidates against an explicit `board_constraints.yaml` operating envelope and manufacturer datasheet evidence using a two-phase Z3 formal verifier, rejects modeled violations with concrete counterexamples, and stages only tightly constrained Tier 1 drop-in ECO proposals in an isolated Git worktree.

---

## 4-Person Team Branching & Ownership

`main` holds the frozen shared contracts (`src/pinproof/contracts/`) and mock fixtures (`tests/conftest.py`). Each engineer works on their own feature branch and exclusively owns their assigned directories:

| Engineer | Feature Branch | Owned Directories |
| :--- | :--- | :--- |
| **Person 1** (Repo Lead, Verification & Integration) | `feat/person1-verifier-orch` | `src/pinproof/contracts/`, `src/pinproof/verifier/`, `src/pinproof/orchestrator/`, `src/pinproof/app.py`, `src/pinproof/cli.py`, `tests/unit/test_verifier.py`, `tests/unit/test_orchestrator.py`, `tests/integration/`, `tests/e2e/` |
| **Person 2** (Evidence, Parsing & Hardware Context) | `feat/person2-evidence` | `src/pinproof/evidence/`, `fixtures/`, `tests/unit/test_evidence.py` |
| **Person 3** (KiCad 10 & ECO Staging) | `feat/person3-kicad-eco` | `src/pinproof/kicad/`, `kicad_project/`, `tests/unit/test_kicad.py` |
| **Person 4** (Safety, Monitor & Demo) | `feat/person4-safety-monitor` | `src/pinproof/safety/`, `src/pinproof/monitor/`, `src/pinproof/trigger/`, `tests/unit/test_safety.py`, `tests/unit/test_monitor.py` |

### Getting Started on Your Branch
```bash
git fetch origin
git checkout main
git pull origin main
git checkout -b feat/personX-your-feature
```

---

## Quickstart (< 15 Minutes)

### 1. Python Backend & CLI Setup
```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

### 2. Start the Backend API Server
```bash
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### 3. Start the React Safety Console (Dev) or Serve Production Bundle
```bash
npm --prefix frontend install
npm --prefix frontend run build
npm --prefix frontend run dev -- --port 5173 --host 127.0.0.1
```
Open **`http://127.0.0.1:5173/`** in your browser (or **`http://127.0.0.1:8000/`** once `frontend/dist/` is built, as FastAPI mounts it automatically).

### 4. CLI Usage
```bash
# Run qualification on a KiCad 10 project + constraints + PCN
pinproof run --pcn <pcn.json> --project <kicad_project_dir> --constraints <board_constraints.yaml> --offline

# Verify tamper-evident SHA-256 audit log
pinproof audit verify <audit_log.jsonl>
```

### Offline / Reproducible Mode
PinProof supports `--offline` CLI execution and an in-browser **Demo Simulator** toggle using verified local datasheet fixtures so judges and teammates can run the full pipeline deterministically without paid LLM API keys. See [AGENT.md](AGENT.md) for full agent architecture and tool documentation.
