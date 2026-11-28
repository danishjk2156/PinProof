# PinProof – Autonomous PCB Obsolescence & KiCad ECO Agent
## Zone 3: Core Safety, Audit Trail & DevOps

> **Person 4 deliverable** – Zone 3 Core, Synchronized Safety Controls, SHA-256 Audit Trail, React Live Safety Console & DevOps.

---

## Quick Start (< 15 minutes)

```bash
# 1. Clone and configure
cp .env.example .env          # defaults: REPLAY_MODE=true, MOCK_MODE=true

# 2. Start the full stack
docker compose up --build

# 3. Open the Safety Console
#    → Frontend:  http://localhost:5173
#    → API docs:  http://localhost:8000/docs
#    → Mailpit:   http://localhost:8025
```

That's it. No real KiCad, no real Z3, no real email server required.

---

## Architecture

```
Mailpit (PCN email trap)
       │
       ▼
Zone 0: PCN Receiver
       │
       ▼
Zone 1: Dual-Channel Firewall ──→ QUARANTINED_HALT (Trap Pack)
       │
       ▼
Zone 2A: Z3 SAT/UNSAT Verifier ──→ REJECTED_LTB_HALT (SAT)
                                 ──→ INCOMPLETE_HALT (UNKNOWN)
       │ UNSAT + SAFE
       ▼
Zone 2B: KiCad ERC + Netlist Diff ──→ ERC_BLOCKED
       │ 0 errors
       ▼
Zone 3: Synchronized Commit Gate ──→ KILLED (stale token)
       │ token.epoch == global_epoch
       ▼
ECO_READY (local Git commit + SHA-256 audit sealed)
```

### Kill Switch Guarantee

> *"When the Kill Switch wins the final authorization race, no subsequent protected local Git mutation is permitted."*

The commit gate uses `BEGIN IMMEDIATE` (exclusive SQLite write lock) to atomically:
1. Verify `kill_active = False`
2. Verify `token.epoch == global_epoch`
3. Verify the worker's `asyncio.Event` is not set
4. Execute the local Git commit
5. Seal `ECO_COMMITTED` into the audit log

All in a single locked transaction. No TOCTOU race.

---

## Demo Scenarios

| # | Scenario | Terminal State |
|---|----------|----------------|
| 1 | Valid LDO substitution | `ECO_READY` |
| 2 | Unsafe LDO (Z3 SAT counterexample) | `REJECTED_LTB_HALT` |
| 3 | Malicious datasheet (Trap Pack) | `QUARANTINED_HALT` |
| 4 | KiCad ERC/netlist regression | `ERC_BLOCKED` |
| 5 | Mid-run Kill Switch | `KILLED` |
| 6 | Missing parameter / solver UNKNOWN | `INCOMPLETE_HALT` |

Trigger any via the **Scenario Launcher** in the UI or via API:
```bash
curl -X POST http://localhost:8000/demo/scenario/1
```

---

## API Reference

| Method | Path | Description |
|--------|------|-------------|
| `GET`  | `/events/stream` | SSE live state updates |
| `POST` | `/runs/trigger` | Live Mailpit PCN run |
| `POST` | `/demo/scenario/{1-6}` | Demo scenario |
| `POST` | `/safety/kill-switch` | Atomic kill switch |
| `POST` | `/safety/reset` | Reset kill switch (admin) |
| `GET`  | `/audit/logs` | All sealed audit entries |
| `GET`  | `/audit/verify` | Hash chain integrity check |
| `GET`  | `/health` | Health check |

---

## Running Tests

```bash
pip install -r requirements.txt
pytest tests/test_zone3_e2e.py -v
```

### Acceptance Tests

- ✅ All 6 scenarios reach their exact expected terminal states
- ✅ Tampered SQLite row → `GET /audit/verify` returns `valid: false` with `broken_at: <id>`
- ✅ Kill Switch mid-run → epoch incremented, stale token rejected, SSE broadcast in < 1 second

---

## Project Structure

```
pinproof/
├── zone3/
│   ├── __init__.py
│   ├── audit_log.py        # SHA-256 hash-chained audit log
│   ├── kill_switch.py      # Synchronized commit gate + kill switch
│   ├── orchestrator.py     # FastAPI + SSE state machine
│   └── mock_zones.py       # Mock Zones 0–2B for REPLAY_MODE
├── frontend/
│   ├── src/
│   │   ├── App.jsx
│   │   └── components/
│   │       ├── ExecutionTrace.jsx   # Live pipeline state viewer
│   │       ├── KillSwitch.jsx       # Prominent kill switch button
│   │       ├── AuditTrail.jsx       # SHA-256 audit + verify
│   │       └── ScenarioLauncher.jsx # Demo scenario buttons
│   ├── Dockerfile.frontend
│   ├── package.json
│   └── vite.config.js
├── tests/
│   └── test_zone3_e2e.py   # E2E acceptance tests (all 6 scenarios)
├── main.py
├── requirements.txt
├── docker-compose.yml
├── Dockerfile.backend
├── .env.example
├── .gitleaks.toml
├── pre-commit.sh
└── README.md
```

---

## Security Hygiene

- `.gitleaks.toml` – blocks secrets in all commits
- `pre-commit.sh` – runs gitleaks + Python syntax check before every commit
- `.env.example` – never contains real secrets; placeholder values only
- All audit entries are **immutable** (append-only, hash-chained, no UPDATE/DELETE)
