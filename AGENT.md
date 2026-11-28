# AGENT.md — PinProof Agent Architecture & Stack

**PinProof** is an autonomous, evidence-backed, lifecycle-triggered LDO substitution qualification agent for KiCad 10.

---

## 1. Agent Architecture & Workflow
PinProof executes a deterministic **LangGraph `StateGraph`** pipeline (`src/pinproof/orchestrator/graph.py`):

1. **`ingest_pcn`** — Reads a component lifecycle notice (PCN/EOL JSON or Mailpit trigger) identifying the affected reference designator and obsolete MPN.
2. **`load_kicad_context`** — Computes pre-run **SHA-256 baseline hashes** of the KiCad 10 project (`.kicad_sch`, `.kicad_pcb`, `.kicad_pro`), loads `board_constraints.yaml`, and extracts read-only netlist/pinout context.
3. **`extract_evidence`** — Runs **Docling** inside an isolated OS subprocess to parse candidate datasheet PDFs and map parameters into a strict Pydantic v2 `CandidateSpec` schema with `page`, `bbox`, `verbatim_text`, and `evidence_status` (`GUARANTEED_BOUND`, `TYPICAL_ONLY`, `GRAPH_ONLY`, `NOT_SPECIFIED`, `CONFLICT`).
4. **`verify_z3`** — Executes **Two-Phase Z3 Formal Verification** (`src/pinproof/verifier/z3_kernel.py`):
   - **Phase 1 (`D(x)` SAT)**: Proves the declared board operating envelope is non-vacuous.
   - **Phase 2 (`D(x) ∧ ¬S_k(x)`)**: Checks 8 LDO rules (`VIN_OPERATING_MAX`, `VOUT_ACCURACY`, `IOUT_LOAD_RANGE`, `DROPOUT_HEADROOM`, `IQ_SHUTDOWN`, `COUT_ESR_STABILITY`, `THERMAL_SCREEN`, `PIN_PACKAGE_PARITY`) and extracts concrete counterexamples on `SAT`.
5. **`policy_gate`** — Deterministic out-of-band gate (`DefaultTier1PolicyGate`) verifying Tier 1 metadata-only boundaries, zero missing/typical-only overrides, and kill-switch state.
6. **`stage_kicad_eco`** — Stages a lossless S-expression metadata patch (`MPN`, `Value`, `Datasheet`) inside an **isolated Git worktree**, runs post-patch KiCad ERC/DRC and netlist-equality checks, and outputs a **Pending Human Approval** ECO bundle.

---

## 2. Tools, Frameworks & Models
- **Orchestration**: `langgraph` (`StateGraph`), `pydantic` v2 (frozen schemas with `extra="forbid"`), `pyyaml`
- **Formal Verification**: `z3-solver` (exact rational/real arithmetic via Python `Decimal`/`Fraction` normalization)
- **Document Parsing**: `docling` (isolated subprocess with CPU/RAM/wall-clock caps)
- **Hardware CAD Integration**: `kicad-cli` read-only wrappers & lossless KiCad 10 S-expression patcher (`src/pinproof/kicad/`)
- **Backend & Live Streaming**: `fastapi`, `uvicorn`, Server-Sent Events (SSE), SQLite + append-only SHA-256 hash-chained `audit_log.jsonl` (`zone3/`)
- **Frontend Console**: React 19, TypeScript, Vite, Tailwind CSS v4, Radix UI, `lucide-react` (`frontend/`)

---

## 3. Safety & Guardrail Boundaries
- **Zero-Tool LLM Boundary**: Any schema-mapping LLM step holds zero filesystem, shell, network, Git, or KiCad write tools.
- **Original Project Lock**: Original KiCad files are hashed before execution and never modified in place; all ECO staging occurs in ephemeral Git worktrees with zero automatic remote pushes.
- **Out-of-Band Kill Switch**: `POST /api/runs/{run_id}/kill` / `POST /safety/kill-switch` atomically increments the execution epoch, cancels active runs, deletes staging worktrees, blocks post-kill writes, and re-verifies original KiCad SHA-256 hashes.
- **Tamper-Evident Audit Chain**: Every stage transition, PDF SHA-256, Z3 verdict, and policy decision is chained via `prev_hash` → `entry_hash` and independently verifiable via `pinproof audit verify`.
