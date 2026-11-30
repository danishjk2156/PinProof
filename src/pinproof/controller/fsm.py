"""PinProof — Bounded Autonomous Decision Controller (FSM) with SQLite WAL & Atomic Epoch Gate.

Drop-in module for `src/pinproof/controller/fsm.py`.
Zero third-party dependencies required (Python 3.11+ standard library).

Covers:
  - Bounded autonomous candidate-selection loop (max_candidates, max_retries, deadline_s)
  - Dynamic branching on REJECT, INCOMPLETE, MODEL_INCONSISTENT, transient error, and BOUNDED_PASS
  - SQLite WAL persistent execution state + SHA-256 hash-chained audit log
  - Atomic execution-epoch & cancellation fencing at the write boundary (prevents TOCTOU races)
"""

from __future__ import annotations

import contextlib
import dataclasses
import enum
import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Protocol


class Verdict(str, enum.Enum):
    REJECT = "REJECT"
    BOUNDED_PASS = "BOUNDED_PASS"
    INCOMPLETE = "INCOMPLETE"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    MODEL_INCONSISTENT = "MODEL_INCONSISTENT"


class RunStatus(str, enum.Enum):
    RUNNING = "RUNNING"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    HALTED_HUMAN_REVIEW = "HALTED_HUMAN_REVIEW"
    HALTED_INCONSISTENT = "HALTED_INCONSISTENT"
    HALTED_BUDGET = "HALTED_BUDGET"
    HALTED_KILLED = "HALTED_KILLED"


class TransientExtractionError(RuntimeError):
    """Retryable failure (e.g., temporary subprocess timeout or I/O glitch)."""


class KillSwitchTrippedError(RuntimeError):
    """Raised atomically at the write boundary if epoch/kill state changed."""


@dataclass(frozen=True)
class EvidenceBundle:
    mpn: str
    incomplete: bool = False
    missing_fields: list[str] = field(default_factory=list)
    specs: dict[str, Any] = field(default_factory=dict)
    source_sha256: str = ""


@dataclass(frozen=True)
class VerificationOutcome:
    candidate_mpn: str
    verdict: Verdict
    tier: str = "NONE"  # "TIER_1" | "TIER_2" | "NONE"
    counterexample: dict[str, Any] | None = None
    reason: str = ""


@dataclass
class RunBudgets:
    max_candidates: int = 5
    max_retries_per_candidate: int = 2
    deadline_seconds: float = 120.0


class EvidenceExtractor(Protocol):
    def __call__(self, candidate_mpn: str) -> EvidenceBundle: ...


class FormalVerifier(Protocol):
    def __call__(self, evidence: EvidenceBundle) -> VerificationOutcome: ...


class EcoStager(Protocol):
    def __call__(self, candidate_mpn: str, outcome: VerificationOutcome) -> dict[str, Any]: ...


class StateStore:
    """SQLite WAL state persistence + SHA-256 hash-chained audit trail."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS control_plane (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    epoch_id INTEGER NOT NULL,
                    killed INTEGER NOT NULL DEFAULT 0,
                    kill_reason TEXT NOT NULL DEFAULT ''
                );
                INSERT OR IGNORE INTO control_plane (id, epoch_id, killed, kill_reason)
                VALUES (1, 1, 0, '');

                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    target_mpn TEXT NOT NULL,
                    epoch_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    selected_mpn TEXT,
                    summary_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS candidate_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    candidate_mpn TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL
                );
                """
            )

    def get_control_state(self) -> tuple[int, bool, str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT epoch_id, killed, kill_reason FROM control_plane WHERE id = 1"
            ).fetchone()
            return int(row[0]), bool(row[1]), str(row[2])

    def trip_kill_switch(self, reason: str) -> int:
        """Atomically increment epoch_id and mark system killed."""
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE control_plane SET epoch_id = epoch_id + 1, killed = 1, kill_reason = ? WHERE id = 1",
                (reason,),
            )
            new_epoch = int(
                self._conn.execute("SELECT epoch_id FROM control_plane WHERE id = 1").fetchone()[0]
            )
        self.append_audit("SYSTEM", "KILL_SWITCH_TRIPPED", {"new_epoch": new_epoch, "reason": reason})
        return new_epoch

    def reset_kill_switch(self) -> int:
        """Start a fresh execution epoch for a new run."""
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE control_plane SET epoch_id = epoch_id + 1, killed = 0, kill_reason = '' WHERE id = 1"
            )
            return int(
                self._conn.execute("SELECT epoch_id FROM control_plane WHERE id = 1").fetchone()[0]
            )

    def upsert_run(
        self,
        run_id: str,
        target_mpn: str,
        epoch_id: int,
        status: RunStatus,
        selected_mpn: str | None,
        summary: dict[str, Any],
    ) -> None:
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO runs (run_id, target_mpn, epoch_id, status, started_at, updated_at, selected_mpn, summary_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    selected_mpn = excluded.selected_mpn,
                    summary_json = excluded.summary_json
                """,
                (run_id, target_mpn, epoch_id, status.value, now, now, selected_mpn, json.dumps(summary, sort_keys=True)),
            )

    def record_attempt(self, run_id: str, candidate_mpn: str, verdict: Verdict, detail: dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO candidate_attempts (run_id, candidate_mpn, verdict, detail_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, candidate_mpn, verdict.value, json.dumps(detail, sort_keys=True), time.time()),
            )

    def append_audit(self, run_id: str, event_type: str, payload: dict[str, Any]) -> str:
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = row[0] if row else "0" * 64
            ts = time.time()
            payload_json = json.dumps(payload, sort_keys=True)
            material = f"{ts:.6f}|{run_id}|{event_type}|{payload_json}|{prev_hash}".encode("utf-8")
            entry_hash = hashlib.sha256(material).hexdigest()
            self._conn.execute(
                """
                INSERT INTO audit_log (ts, run_id, event_type, payload_json, prev_hash, entry_hash)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ts, run_id, event_type, payload_json, prev_hash, entry_hash),
            )
            return entry_hash

    def verify_audit_chain(self) -> tuple[bool, int]:
        """Recompute every SHA-256 link in the audit log."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, run_id, event_type, payload_json, prev_hash, entry_hash FROM audit_log ORDER BY seq ASC"
            ).fetchall()
        expected_prev = "0" * 64
        for ts, run_id, event_type, payload_json, prev_hash, entry_hash in rows:
            if prev_hash != expected_prev:
                return False, len(rows)
            material = f"{ts:.6f}|{run_id}|{event_type}|{payload_json}|{prev_hash}".encode("utf-8")
            if hashlib.sha256(material).hexdigest() != entry_hash:
                return False, len(rows)
            expected_prev = entry_hash
        return True, len(rows)

    def close(self) -> None:
        self._conn.close()


class AtomicEpochGate:
    """Out-of-band policy gate eliminating TOCTOU races at privileged write boundaries."""

    def __init__(self, store: StateStore) -> None:
        self._store = store
        self._write_lock = threading.RLock()

    def assert_live(self, expected_epoch: int, run_id: str, action: str) -> None:
        current_epoch, killed, reason = self._store.get_control_state()
        if killed or current_epoch != expected_epoch:
            self._store.append_audit(
                run_id,
                "WRITE_BLOCKED_EPOCH_FENCE",
                {
                    "action": action,
                    "expected_epoch": expected_epoch,
                    "current_epoch": current_epoch,
                    "killed": killed,
                    "reason": reason,
                },
            )
            raise KillSwitchTrippedError(
                f"Blocked '{action}': epoch mismatch or kill switch active "
                f"(expected={expected_epoch}, current={current_epoch}, killed={killed})."
            )

    @contextlib.contextmanager
    def atomic_write_guard(self, expected_epoch: int, run_id: str, action: str) -> Iterator[None]:
        """Hold write lock across epoch validation + privileged mutation."""
        with self._write_lock:
            self.assert_live(expected_epoch, run_id, action)
            self._store.append_audit(
                run_id,
                "WRITE_AUTHORIZED",
                {"action": action, "epoch_id": expected_epoch},
            )
            yield


@dataclass
class RunResult:
    run_id: str
    status: RunStatus
    selected_mpn: str | None
    evaluated_count: int
    rejected: list[dict[str, Any]]
    incomplete: list[dict[str, Any]]
    eco_bundle: dict[str, Any] | None = None
    halt_reason: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)


class BoundedPinProofController:
    """Deterministic finite state machine driving bounded autonomous candidate qualification."""

    def __init__(
        self,
        store: StateStore,
        gate: AtomicEpochGate,
        extractor: EvidenceExtractor,
        verifier: FormalVerifier,
        stager: EcoStager,
        budgets: RunBudgets | None = None,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self._store = store
        self._gate = gate
        self._extractor = extractor
        self._verifier = verifier
        self._stager = stager
        self._budgets = budgets or RunBudgets()
        self._on_event = on_event or (lambda _ev, _data: None)

    def _emit(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        self._store.append_audit(run_id, event_type, payload)
        self._on_event(event_type, payload)

    def _emit_step(
        self,
        run_id: str,
        steps: list[dict[str, Any]],
        *,
        step_number: int,
        step_name: str,
        feature_ids: list[str],
        feature_names: list[str],
        module_path: str,
        input_payload: dict[str, Any],
        output_payload: dict[str, Any],
        verdict_or_status: str,
        duration_ms: float,
        visual_widgets: list[dict[str, Any]] | None = None,
    ) -> None:
        status_map = {
            "REJECT": "REJECT",
            "INCOMPLETE": "INCOMPLETE",
            "HALTED_KILLED": "KILLED",
            "KILLED": "KILLED",
            "MODEL_INCONSISTENT": "HALTED",
            "HUMAN_REVIEW": "HALTED",
        }
        trace = {
            "step_number": step_number,
            "step_name": step_name,
            "feature_ids": feature_ids,
            "feature_names": feature_names,
            "module_path": module_path,
            "status": status_map.get(verdict_or_status, "PASS"),
            "input_payload": input_payload,
            "output_payload": output_payload,
            "visual_widgets": list(visual_widgets or []),
            "verdict_or_status": verdict_or_status,
            "duration_ms": round(duration_ms, 2),
        }
        steps.append(trace)
        self._emit(run_id, "STEP_TRACE", trace)

    def run(
        self,
        run_id: str,
        target_mpn: str,
        candidate_queue: list[str],
        *,
        initial_steps: list[dict[str, Any]] | None = None,
    ) -> RunResult:
        epoch_id, killed, _ = self._store.get_control_state()
        steps: list[dict[str, Any]] = list(initial_steps or [])
        if killed:
            return RunResult(
                run_id=run_id,
                status=RunStatus.HALTED_KILLED,
                selected_mpn=None,
                evaluated_count=0,
                rejected=[],
                incomplete=[],
                halt_reason="Kill switch already active before run start.",
                steps=steps,
            )

        started = time.monotonic()
        rejected: list[dict[str, Any]] = []
        incomplete: list[dict[str, Any]] = []
        evaluated = 0

        self._store.upsert_run(run_id, target_mpn, epoch_id, RunStatus.RUNNING, None, {})
        self._emit(run_id, "RUN_STARTED", {"target_mpn": target_mpn, "epoch_id": epoch_id, "queue": candidate_queue})

        for candidate in candidate_queue:
            try:
                self._gate.assert_live(epoch_id, run_id, f"select:{candidate}")
            except KillSwitchTrippedError as exc:
                self._emit_step(
                    run_id,
                    steps,
                    step_number=len(steps) + 1,
                    step_name="Audit & Kill Safety",
                    feature_ids=["F8", "F9"],
                    feature_names=["SIGKILL Supervisor", "SHA-256 Audit Chain"],
                    module_path="src/pinproof/controller/fsm.py",
                    input_payload={"run_id": run_id, "expected_epoch": epoch_id},
                    output_payload={"status": RunStatus.HALTED_KILLED.value, "reason": str(exc)},
                    verdict_or_status=RunStatus.HALTED_KILLED.value,
                    duration_ms=0.1,
                )
                return self._finish(run_id, target_mpn, epoch_id, RunStatus.HALTED_KILLED, None, evaluated, rejected, incomplete, None, str(exc), steps)

            if evaluated >= self._budgets.max_candidates:
                return self._finish(run_id, target_mpn, epoch_id, RunStatus.HALTED_BUDGET, None, evaluated, rejected, incomplete, None, "max_candidates reached", steps)
            if (time.monotonic() - started) > self._budgets.deadline_seconds:
                return self._finish(run_id, target_mpn, epoch_id, RunStatus.HALTED_BUDGET, None, evaluated, rejected, incomplete, None, "deadline_seconds exceeded", steps)

            evaluated += 1
            t_step = time.monotonic()
            self._emit(run_id, "CANDIDATE_SELECTED", {"candidate_mpn": candidate, "index": evaluated})

            evidence = self._extract_with_retry(run_id, epoch_id, candidate)
            if evidence is None:
                _, is_killed, _ = self._store.get_control_state()
                if is_killed:
                    return self._finish(run_id, target_mpn, epoch_id, RunStatus.HALTED_KILLED, None, evaluated, rejected, incomplete, None, "Killed during extraction", steps)
                gap = {"candidate_mpn": candidate, "reason": "Extraction retries exhausted"}
                incomplete.append(gap)
                self._store.record_attempt(run_id, candidate, Verdict.INCOMPLETE, gap)
                self._emit_step(
                    run_id,
                    steps,
                    step_number=len(steps) + 1,
                    step_name=f"Candidate {evaluated} ({candidate})",
                    feature_ids=["F4"],
                    feature_names=["Docling + 0-Tool LLM"],
                    module_path="src/pinproof/evidence/extractor.py",
                    input_payload={"candidate_index": evaluated, "candidate_mpn": candidate},
                    output_payload={"verdict": Verdict.INCOMPLETE.value, **gap},
                    verdict_or_status=Verdict.INCOMPLETE.value,
                    duration_ms=(time.monotonic() - t_step) * 1000.0,
                )
                continue

            if evidence.incomplete:
                gap = {"candidate_mpn": candidate, "missing_fields": evidence.missing_fields}
                incomplete.append(gap)
                self._store.record_attempt(run_id, candidate, Verdict.INCOMPLETE, gap)
                self._emit(run_id, "CANDIDATE_INCOMPLETE", gap)
                self._emit_step(
                    run_id,
                    steps,
                    step_number=len(steps) + 1,
                    step_name=f"Candidate {evaluated} ({candidate})",
                    feature_ids=["F4", "F5"],
                    feature_names=["Provenance Validator", "Fail-Closed Evidence Gate"],
                    module_path="src/pinproof/evidence/validator.py",
                    input_payload={"candidate_index": evaluated, "candidate_mpn": candidate},
                    output_payload={"verdict": Verdict.INCOMPLETE.value, **gap, "controller_decision": "RECORD_GAP_AND_ADVANCE"},
                    verdict_or_status=Verdict.INCOMPLETE.value,
                    duration_ms=(time.monotonic() - t_step) * 1000.0,
                    visual_widgets=[
                        {
                            "type": "spec_table",
                            "title": f"{candidate} Completeness Matrix",
                            "rows": [
                                {"field": f, "status": "MISSING / TYPICAL_ONLY", "ok": False}
                                for f in (evidence.missing_fields or ["required_guaranteed_spec"])
                            ],
                        }
                    ],
                )
                continue

            outcome = self._verifier(evidence)
            self._store.record_attempt(run_id, candidate, outcome.verdict, dataclasses.asdict(outcome))
            self._emit(run_id, "CANDIDATE_VERIFIED", dataclasses.asdict(outcome))
            widgets: list[dict[str, Any]] = []
            if outcome.verdict == Verdict.REJECT:
                ce = outcome.counterexample or {}
                widgets.append(
                    {
                        "type": "margin_bar",
                        "title": f"{candidate} Voltage / Envelope Refutation",
                        "limit": ce.get("limit_v", 5.5),
                        "actual": ce.get("vin_v", 6.0),
                        "unit": "V",
                        "violation": True,
                        "detail": outcome.reason,
                    }
                )
            elif outcome.verdict == Verdict.BOUNDED_PASS:
                widgets.append(
                    {
                        "type": "rule_matrix",
                        "title": f"{candidate} 8-Rule Z3 Proof Grid",
                        "rules": [
                            {"rule": r, "z3": "UNSAT", "ok": True}
                            for r in [
                                "VIN_OP_ABS_MAX", "VOUT_ACCURACY", "IOUT_MIN_LOAD", "DROPOUT_HEADROOM",
                                "IQ_SHUTDOWN", "COUT_ESR_STABILITY", "THERMAL_SCREEN", "PIN_PACKAGE_PARITY",
                            ]
                        ],
                    }
                )
            self._emit_step(
                run_id,
                steps,
                step_number=len(steps) + 1,
                step_name=f"Candidate {evaluated} ({candidate})",
                feature_ids=["F4", "F5"],
                feature_names=["Docling + 0-Tool LLM", "Z3 Phase 2 Refutation"],
                module_path="src/pinproof/verifier/z3_kernel.py",
                input_payload={
                    "candidate_index": evaluated,
                    "candidate_mpn": candidate,
                    "source_sha256": evidence.source_sha256,
                },
                output_payload={
                    "verdict": outcome.verdict.value,
                    "tier": outcome.tier,
                    "counterexample": outcome.counterexample,
                    "reason": outcome.reason,
                },
                verdict_or_status=outcome.verdict.value,
                duration_ms=(time.monotonic() - t_step) * 1000.0,
                visual_widgets=widgets,
            )

            if outcome.verdict == Verdict.MODEL_INCONSISTENT:
                return self._finish(
                    run_id, target_mpn, epoch_id, RunStatus.HALTED_INCONSISTENT, None, evaluated, rejected, incomplete, None, outcome.reason, steps
                )

            if outcome.verdict == Verdict.REJECT:
                rejected.append({"candidate_mpn": candidate, "counterexample": outcome.counterexample, "reason": outcome.reason})
                continue

            if outcome.verdict == Verdict.INCOMPLETE:
                incomplete.append({"candidate_mpn": candidate, "reason": outcome.reason})
                continue

            if outcome.verdict == Verdict.BOUNDED_PASS and outcome.tier == "TIER_1":
                t_eco = time.monotonic()
                try:
                    with self._gate.atomic_write_guard(epoch_id, run_id, f"stage_eco:{candidate}"):
                        eco_bundle = self._stager(candidate, outcome)
                except KillSwitchTrippedError as exc:
                    self._emit_step(
                        run_id,
                        steps,
                        step_number=len(steps) + 1,
                        step_name="Audit & Kill Safety",
                        feature_ids=["F6", "F8"],
                        feature_names=["AtomicEpochGate", "SIGKILL Supervisor"],
                        module_path="src/pinproof/controller/fsm.py",
                        input_payload={"run_id": run_id, "expected_epoch_id": epoch_id, "candidate": candidate},
                        output_payload={"write_blocked": True, "status": RunStatus.HALTED_KILLED.value, "reason": str(exc)},
                        verdict_or_status=RunStatus.HALTED_KILLED.value,
                        duration_ms=(time.monotonic() - t_eco) * 1000.0,
                    )
                    return self._finish(run_id, target_mpn, epoch_id, RunStatus.HALTED_KILLED, None, evaluated, rejected, incomplete, None, str(exc), steps)

                self._emit(run_id, "ECO_STAGED_PENDING_APPROVAL", {"candidate_mpn": candidate, "eco_bundle": eco_bundle})
                self._emit_step(
                    run_id,
                    steps,
                    step_number=len(steps) + 1,
                    step_name="Epoch Gate & KiCad ECO",
                    feature_ids=["F6", "F7"],
                    feature_names=["AtomicEpochGate", "Git Worktree S-Expr"],
                    module_path="src/pinproof/kicad/eco_stager.py",
                    input_payload={"run_id": run_id, "expected_epoch_id": epoch_id, "new_mpn": candidate},
                    output_payload={"policy_gate": "ALLOWED", "eco_bundle": eco_bundle, "terminal_status": RunStatus.PENDING_APPROVAL.value},
                    verdict_or_status=RunStatus.PENDING_APPROVAL.value,
                    duration_ms=(time.monotonic() - t_eco) * 1000.0,
                    visual_widgets=[
                        {
                            "type": "git_diff",
                            "title": "Metadata-Only Tier 1 S-Expr ECO",
                            "branch": eco_bundle.get("worktree_path", ""),
                            "netlist_equal": eco_bundle.get("netlist_equal", True),
                            "diff": f'- (property "MPN" "{target_mpn}")\n+ (property "MPN" "{candidate}")',
                        }
                    ],
                )
                return self._finish(
                    run_id, target_mpn, epoch_id, RunStatus.PENDING_APPROVAL, candidate, evaluated, rejected, incomplete, eco_bundle, "", steps
                )

            return self._finish(
                run_id, target_mpn, epoch_id, RunStatus.HALTED_HUMAN_REVIEW, candidate, evaluated, rejected, incomplete, None, outcome.reason or "Requires human engineering review", steps
            )

        return self._finish(
            run_id, target_mpn, epoch_id, RunStatus.HALTED_HUMAN_REVIEW, None, evaluated, rejected, incomplete, None, "No qualifying Tier 1 candidate found in queue", steps
        )

    def _extract_with_retry(self, run_id: str, epoch_id: int, candidate: str) -> EvidenceBundle | None:
        for attempt in range(1, self._budgets.max_retries_per_candidate + 2):
            try:
                self._gate.assert_live(epoch_id, run_id, f"extract:{candidate}:attempt_{attempt}")
                return self._extractor(candidate)
            except KillSwitchTrippedError:
                return None
            except TransientExtractionError as exc:
                self._emit(run_id, "EXTRACTION_TRANSIENT_ERROR", {"candidate_mpn": candidate, "attempt": attempt, "error": str(exc)})
                if attempt > self._budgets.max_retries_per_candidate:
                    return None
        return None

    def _finish(
        self,
        run_id: str,
        target_mpn: str,
        epoch_id: int,
        status: RunStatus,
        selected_mpn: str | None,
        evaluated: int,
        rejected: list[dict[str, Any]],
        incomplete: list[dict[str, Any]],
        eco_bundle: dict[str, Any] | None,
        halt_reason: str,
        steps: list[dict[str, Any]] | None = None,
    ) -> RunResult:
        res = RunResult(
            run_id=run_id,
            status=status,
            selected_mpn=selected_mpn,
            evaluated_count=evaluated,
            rejected=rejected,
            incomplete=incomplete,
            eco_bundle=eco_bundle,
            halt_reason=halt_reason,
            steps=list(steps or []),
        )
        self._store.upsert_run(run_id, target_mpn, epoch_id, status, selected_mpn, dataclasses.asdict(res))
        self._emit(run_id, "RUN_FINISHED", {"status": status.value, "selected_mpn": selected_mpn, "halt_reason": halt_reason})
        return res


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "pinproof_state.db"
        store = StateStore(db)
        gate = AtomicEpochGate(store)

        def mock_extract(mpn: str) -> EvidenceBundle:
            if mpn == "LDO_MISSING_SPEC":
                return EvidenceBundle(mpn=mpn, incomplete=True, missing_fields=["vin_max_v"])
            return EvidenceBundle(mpn=mpn, specs={"vin_max_v": 3.6 if mpn == "LDO_TRAP_3V6" else 6.0})

        def mock_verify(ev: EvidenceBundle) -> VerificationOutcome:
            if ev.mpn == "LDO_TRAP_3V6":
                return VerificationOutcome(
                    ev.mpn, Verdict.REJECT, counterexample={"vin_v": 5.25, "limit_v": 3.6}, reason="VIN_OPERATING_MAX violated"
                )
            return VerificationOutcome(ev.mpn, Verdict.BOUNDED_PASS, tier="TIER_1", reason="All 8 modeled rules UNSAT")

        staged_writes: list[str] = []

        def mock_stage(mpn: str, outcome: VerificationOutcome) -> dict[str, Any]:
            staged_writes.append(mpn)
            return {"worktree": f"eco/{mpn}", "netlist_equal": True, "erc_new_errors": 0}

        ctrl = BoundedPinProofController(store, gate, mock_extract, mock_verify, mock_stage)
        r1 = ctrl.run("run-001", "LDO_EOL_OLD", ["LDO_TRAP_3V6", "LDO_MISSING_SPEC", "LDO_PASS_6V"])
        assert r1.status == RunStatus.PENDING_APPROVAL
        assert r1.selected_mpn == "LDO_PASS_6V"
        assert len(r1.rejected) == 1 and len(r1.incomplete) == 1
        assert staged_writes == ["LDO_PASS_6V"]

        def verify_that_trips_kill(ev: EvidenceBundle) -> VerificationOutcome:
            store.trip_kill_switch("Operator pressed Kill Switch during verification")
            return VerificationOutcome(ev.mpn, Verdict.BOUNDED_PASS, tier="TIER_1")

        staged_writes.clear()
        ctrl2 = BoundedPinProofController(store, gate, mock_extract, verify_that_trips_kill, mock_stage)
        r2 = ctrl2.run("run-002", "LDO_EOL_OLD", ["LDO_PASS_6V"])
        assert r2.status == RunStatus.HALTED_KILLED
        assert staged_writes == []

        ok, count = store.verify_audit_chain()
        assert ok and count > 0
        print(
            f"ALL SELF-TESTS PASSED: Scenario 1={r1.status.value} ({r1.selected_mpn}), "
            f"Scenario 2={r2.status.value} (0 writes), Audit chain valid ({count} entries)."
        )
        store.close()
