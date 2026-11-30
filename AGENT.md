# AGENT.md — PinProof Agent Architecture, Track, Tools & Models

**PinProof** is an autonomous, evidence-backed, lifecycle-triggered LDO substitution qualification agent for KiCad 10.

- **Agentware 2026 Track:** `Open Track` (Autonomous Hardware / EDA Supply-Chain Engineering)
- **Execution Mode & Judge Cost:** `$0` in deterministic `--offline` / `REPLAY_MODE=true` (zero external LLM API keys required). Optional live extraction mode supports standard OpenAI/Anthropic/Gemini-compatible structured-output endpoints configured via `.env`.

---

## 1. Agent Architecture & Workflow

PinProof runs two complementary orchestration layers over shared contracts (`src/pinproof/contracts/`):
1. **Bounded Autonomous FSM Controller (`src/pinproof/controller/fsm.py` & `runner.py`)** — SQLite WAL state store with strict candidate/retry/time budgets, `AtomicEpochGate`, and live `StepTrace` emission (`workflow_trace.json`, `qualification_dossier.md`, `visual_report.html`).
2. **LangGraph `StateGraph` Pipeline (`src/pinproof/orchestrator/graph.py`)** — Deterministic state transitions across 6 stages:

1. **`ingest_pcn`** — Reads a component lifecycle notice (`fixtures/pcn_eol.json` or Mailpit trigger) identifying the affected reference designator and obsolete MPN.
2. **`load_kicad_context`** — Computes pre-run **SHA-256 baseline hashes** of the KiCad 10 project (`.kicad_sch`, `.kicad_pcb`, `.kicad_pro`), loads `board_constraints.yaml`, and extracts read-only netlist/pinout context (with offline S-expression fallback when `kicad-cli` is absent).
3. **`extract_evidence`** — Runs **Docling** inside an isolated OS subprocess (`src/pinproof/evidence/reader.py`) to parse candidate datasheet PDFs and map parameters into a strict Pydantic v2 `CandidateSpec` schema with `page`, `bbox`, `verbatim_text`, and `evidence_status` (`GUARANTEED_BOUND`, `TYPICAL_ONLY`, `GRAPH_ONLY`, `NOT_SPECIFIED`, `CONFLICT`).
4. **`verify_z3`** — Executes **Two-Phase Z3 Formal Verification** (`src/pinproof/verifier/z3_kernel.py`):
   - **Phase 1 (`SAT(D(x))`)**: Proves the declared board operating envelope is non-vacuous.
   - **Phase 2 (`D(x) ∧ ¬S_k(x)`)**: Checks 8 LDO rules (`VIN_OPERATING_MAX`, `VOUT_ACCURACY`, `IOUT_LOAD_RANGE`, `DROPOUT_HEADROOM`, `IQ_SHUTDOWN`, `COUT_ESR_STABILITY`, `THERMAL_SCREEN`, `PIN_PACKAGE_PARITY`) and extracts concrete counterexamples on `SAT`.
5. **`policy_gate`** — Deterministic out-of-band gate (`DefaultTier1PolicyGate` + `AtomicEpochGate`) verifying Tier 1 metadata-only boundaries, zero missing/typical-only overrides, and kill-switch epoch state.
6. **`stage_kicad_eco`** — Stages a lossless S-expression metadata patch (`MPN`, `Value`, `Datasheet`) inside an **isolated Git worktree** (`.pinproof_worktrees/eco-<run_id>`), runs post-patch KiCad ERC/DRC and canonical netlist-equality checks, and stops at **`PENDING_APPROVAL`** for human review.

---

## 2. Models Used & Tool Permissions Matrix

| Stage / Zone | Model / Engine | Permissions Granted | Hard Code Enforcement |
| :--- | :--- | :--- | :--- |
| **Zone 0 (Trigger)** | Deterministic JSON / Mailpit parser | Read PCN input only | Pydantic `extra="forbid"` (`PcnEvent`) |
| **Zone 1 (Evidence)** | Docling subprocess + 0-Tool Schema Mapper (offline fixture map in `--offline` / `REPLAY_MODE=true`; optional structured-output LLM when live) | **Zero tools** (no filesystem write, no shell, no network, no Git, no KiCad) | Subprocess CPU/RAM/wall-clock caps + `EvidenceValidator` prompt-injection quarantine |
| **Zone 2A (Verifier)** | `z3-solver` exact `Decimal`/`Fraction` arithmetic | Pure math over validated specs | Fail closed on `MODEL_INCONSISTENT` or `INCOMPLETE` |
| **Zone 2B (ECO Stager)** | Python S-expression patcher + `git worktree` / `kicad-cli` | Read-only on original repo; write **only** inside isolated worktree & `eco_bundles/` | `DefaultTier1PolicyGate` + `AtomicEpochGate` + `threading.RLock()` + SHA-256 original file lock |
| **Zone 3 (Safety & UI)** | FastAPI SSE + Rich TUI + React 19 + SQLite WAL / JSONL | Control plane & emergency Kill Switch | Hash-chained audit log (`prev_hash` -> `record_hash`) |

---

## 3. Frameworks & Stack
- **Orchestration & Contracts:** `langgraph`, `pydantic` v2, `pyyaml`, `sqlite3` (WAL)
- **Formal Verification:** `z3-solver`
- **Document Parsing:** `docling`
- **Backend & TUI:** `fastapi`, `uvicorn`, `rich`, `httpx`
- **Frontend Console:** React 19, TypeScript, Vite, Tailwind CSS v4, Radix UI, `lucide-react` (`frontend/`)
