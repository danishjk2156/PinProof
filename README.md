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

## Quickstart

```bash
pip install -e ".[dev]"
pytest tests/unit/ -v
```

### Offline / Reproducible Mode
PinProof supports `--offline` execution using verified local datasheet fixtures so judges and teammates can run the full pipeline deterministically without paid LLM API keys.
