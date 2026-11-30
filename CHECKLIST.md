# PinProof — P0 Build & Agentware 2026 Compliance Checklist

Track live progress across all 4 engineers during the 72-hour Agentware sprint.

---

## Person 1 — Repo Lead, Verification Engine, Orchestrator & E2E Integration
- [x] Freeze shared Pydantic v2 schemas & Protocols in `src/pinproof/contracts/` (`models.py`, `interfaces.py`, `StepTrace`)
- [x] Scaffold `pyproject.toml`, `Makefile`, `.gitignore`, `README.md`, and `tests/conftest.py`
- [x] Implement deterministic exact-rational unit normalizer (`src/pinproof/verifier/units.py`)
- [x] Implement two-phase Z3 verification kernel (`src/pinproof/verifier/z3_kernel.py`) with all 8 MVP LDO checks + fail-closed rules
- [x] Implement deterministic LangGraph `StateGraph` orchestrator (`src/pinproof/orchestrator/graph.py`) & `BoundedPinProofController` (`src/pinproof/controller/fsm.py`)
- [x] Pass unit, integration, E2E, and mandatory 6 suites (`pytest -q` -> 71 passed)
- [x] Implement composition root (`src/pinproof/app.py`) and CLI (`src/pinproof/cli.py` with `--fsm`, `--step-by-step`, `--tui`, `--open-report`, `run-hostile`, `kill`, `verify-audit`)

## Person 2 — Evidence, Parsing & Hardware Context
- [x] Lock EOL LDO target (`TPS77033DBVR` / `TLV70033DDCR`), passing Tier 1 candidate (`TPS7A0533PDBVR`), and trap candidate (`LP2985-33DBVR`) with authentic TI PDFs in `fixtures/datasheets/`
- [x] Create `fixtures/gold_parameters.json`, `fixtures/board_constraints.yaml`, `fixtures/board_constraints_u1.yaml`, and `fixtures/pcn_eol.json`
- [x] Build Docling subprocess runner (`src/pinproof/evidence/reader.py`) with memory/CPU/timeout limits and source PDF SHA-256 hashing
- [x] Implement closed-schema mapper (zero tool/FS/shell access) + deterministic `EvidenceValidator`
- [x] Create hostile prompt-injection PDF fixture (`fixtures/datasheets/hostile_datasheet.pdf`) + deterministic `--offline` mode

## Person 3 — KiCad 10 & ECO Staging
- [x] Prepare KiCad 10 project (`fixtures/kicad_project/sensor_node.*`) with target LDO and adjacent capacitors
- [x] Build `kicad-cli` read-only wrapper (`src/pinproof/kicad/cli.py`, `context.py`) with offline S-expression fallback
- [x] Implement isolated Git worktree staging and pre-run SHA-256 lock of original project files
- [x] Build lossless Python S-expression metadata-only patcher (`src/pinproof/kicad/patcher.py`)
- [x] Generate Pending Approval ECO bundle (`workflow_trace.json`, `qualification_dossier.md`, `visual_report.html`, diffs) and Tier 2 Redline Dossiers

## Person 4 — Safety, Monitor, Audit & Submission Readiness
- [x] Implement out-of-band Policy Gate (`DefaultTier1PolicyGate`) & `AtomicEpochGate`
- [x] Implement OS-level Kill Switch supervisor (`_DefaultKillSwitch`, `zone3/kill_switch.py`, `StateStore.trip_kill_switch`)
- [x] Build append-only SHA-256 hash-chained audit logger + `pinproof verify-audit`
- [x] Build Rich Live TUI (`src/pinproof/monitor/tui.py`), standalone HTML report (`visual_report.py`), FastAPI SSE backend (`zone3/`), and React 19 Safety Console (`frontend/`)
- [x] Add Agentware 2026 submission files (`SAFETY.md`, `AGENT.md`, `.agentware.toml`, `traces/`, `tests/TRAP_PACK_RESULTS.md`, `< 3 min` demo video)
