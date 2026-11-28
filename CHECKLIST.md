# PinProof — P0 Build & Integration Checklist

Track live progress across all 4 engineers during the 72-hour Agentware sprint.

---

## Person 1 — Repo Lead, Verification Engine, Orchestrator & E2E Integration
- [x] Freeze shared Pydantic v2 schemas & Protocols in `src/pinproof/contracts/` (`models.py`, `interfaces.py`)
- [x] Scaffold `pyproject.toml`, `Makefile`, `.gitignore`, `README.md`, and `tests/conftest.py`
- [x] Implement deterministic exact-rational unit normalizer (`src/pinproof/verifier/units.py`)
- [x] Implement two-phase Z3 verification kernel (`src/pinproof/verifier/z3_kernel.py`) with all 8 MVP LDO checks + fail-closed rules
- [x] Implement deterministic LangGraph `StateGraph` orchestrator (`src/pinproof/orchestrator/graph.py`)
- [x] Pass unit tests (`pytest tests/unit/ -v`)
- [x] Implement composition root (`src/pinproof/app.py`) and CLI (`src/pinproof/cli.py`)
- [x] Pass integration & E2E suites (`tests/integration/`, `tests/e2e/`) and `scripts/demo_preflight.py` (< 3 min)
- [x] Merge `feat/person2-evidence`, `feat/person3-kicad-eco`, and `p4-safety-monitor-integration` into `main` and run live E2E (64/64 tests passing)

## Person 2 — Evidence, Parsing & Hardware Context (`feat/person2-evidence`)
- [ ] Verify & lock 1 genuine EOL/PCN LDO target (confirmed silicon EOL)
- [ ] Verify & lock 1 passing Tier 1 drop-in candidate and 1 realistic trap/reject candidate with authentic PDFs
- [ ] Create manually verified gold parameter table and `board_constraints.yaml`
- [ ] Build Docling subprocess runner with memory/CPU/timeout limits and source PDF SHA-256 hashing
- [ ] Implement closed-schema LLM mapper (zero tool/FS/shell access) returning `NOT_FOUND` when absent
- [ ] Add deterministic post-extraction validator (verbatim text, units, rating type, page/bbox)
- [ ] Create hostile prompt-injection PDF fixture + offline reproducible fixture mode

## Person 3 — KiCad 10 & ECO Staging (`feat/person3-kicad-eco`)
- [ ] Prepare real KiCad 10 project with target LDO and adjacent input/output capacitors; commit clean baseline
- [ ] Build `kicad-cli` read-only wrapper for schematic netlist, BOM, and baseline ERC/DRC JSON reports
- [ ] Extract target reference, pin map, connected nets, and adjacent capacitor references
- [ ] Implement isolated local Git worktree creation and pre-run SHA-256 hashing of original project files
- [ ] Build lossless Python S-expression metadata-only patcher (updates MPN/Value fields only; zero pin/net edits)
- [ ] Run post-patch ERC/DRC, canonical netlist equality check, and BOM/Git unified diff; block on any regression
- [ ] Generate Pending Approval ECO bundle (Tier 1) and structured Redline Dossier (Tier 2)

## Person 4 — Safety, Monitor & Demo (`feat/person4-safety-monitor`)
- [ ] Implement out-of-band Deterministic Policy Gate mediating all privileged filesystem/worktree/KiCad writes
- [ ] Implement OS-level Process Supervisor & Kill Switch (terminates child PIDs, blocks post-kill writes, deletes staging)
- [ ] Build post-kill SHA-256 integrity verifier proving original KiCad files remain byte-identical
- [ ] Build append-only SHA-256 hash-chained JSONL audit logger and standalone `pinproof audit verify` CLI command
- [ ] Set up Mailpit PCN fixture / local event trigger feeding Stage 1 of the orchestrator
- [ ] Build lightweight Live Monitor (FastAPI SSE or Rich/Textual TUI) displaying step, candidate, solver, policy, and budget
- [ ] Record ≤ 3:00 unattended demo hitting all 5 Agentware rubric beats

---

## Person 1 Verification Ledger

| Status | Deliverable | File Path(s) | Verification Command |
| :--- | :--- | :--- | :--- |
| `[x]` | `main` Scaffold & Frozen Contracts | `pyproject.toml`, `src/pinproof/contracts/`, `tests/conftest.py` | `pytest tests/unit/test_contracts_smoke.py -v` |
| `[x]` | Unit Normalizer & Two-Phase Z3 Kernel | `src/pinproof/verifier/units.py`, `z3_kernel.py` | `pytest tests/unit/test_verifier.py -v` |
| `[x]` | LangGraph `StateGraph` Orchestrator | `src/pinproof/orchestrator/graph.py` | `pytest tests/unit/test_orchestrator.py -v` |
| `[x]` | Composition Root & CLI | `src/pinproof/app.py`, `src/pinproof/cli.py` | `python -m pinproof.cli --help` |
| `[x]` | Integration, E2E & Demo Pre-Flight | `tests/integration/`, `tests/e2e/`, `scripts/demo_preflight.py` | `pytest tests/ -v` & `python scripts/demo_preflight.py` |
| `[x]` | Branch Merges (Persons 1, 2, 3, 4) | `main` | `pytest tests/ -v` (64 passed) |
