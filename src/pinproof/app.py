"""PinProof composition root wiring subsystems, SHA-256 baseline, and orchestrator."""

from __future__ import annotations

import hashlib
import json
import os
import signal
from pathlib import Path
from typing import Any

import yaml

from pinproof.contracts import (
    AuditLogger,
    AuditRecord,
    BoardConstraints,
    CandidateSpec,
    EcoBundle,
    EvidenceExtractor,
    KiCadContext,
    KiCadStager,
    KillSwitchSupervisor,
    MonitorBus,
    PcnEvent,
    PcnTrigger,
    PolicyDecision,
    PolicyGate,
    VerificationKernel,
    VerificationResult,
)
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pinproof.orchestrator.graph import OrchestratorDeps


def resolve_datasheet_pdf(
    candidate_mpn: str,
    manifest_path: Path = Path("fixtures/datasheets/manifest.json"),
) -> Path:
    """Resolve a candidate MPN to its local datasheet PDF via manifest.json."""
    if manifest_path.exists():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            for entry in data.get("datasheets", []):
                if str(entry.get("mpn", "")).strip().upper() == candidate_mpn.strip().upper():
                    return Path(entry["local_path"])
        except Exception:
            pass
    return Path(f"fixtures/datasheets/{candidate_mpn}.pdf")


def compute_project_sha256_map(project_dir: Path) -> dict[str, str]:
    """Compute SHA-256 hashes of all files in a KiCad project directory before any run."""
    hashes: dict[str, str] = {}
    if not project_dir.exists():
        return hashes
    for file_path in sorted(p for p in project_dir.rglob("*") if p.is_file()):
        rel = file_path.relative_to(project_dir).as_posix()
        hashes[rel] = hashlib.sha256(file_path.read_bytes()).hexdigest()
    return hashes


def load_board_constraints(constraints_path: Path) -> BoardConstraints:
    """Load and validate board_constraints.yaml against the frozen Pydantic schema."""
    raw = yaml.safe_load(constraints_path.read_text(encoding="utf-8"))
    return BoardConstraints.model_validate(raw)


def verify_audit_jsonl(log_path: Path) -> tuple[bool, str]:
    """Verify a SHA-256 hash-chained JSONL audit log file."""
    if not log_path.exists():
        return False, f"Audit log not found: {log_path}"
    prev_hash = "0" * 64
    lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    for idx, line in enumerate(lines, start=1):
        try:
            rec = AuditRecord.model_validate_json(line)
        except Exception as exc:
            return False, f"Line {idx} invalid AuditRecord JSON: {exc}"
        if rec.prev_hash != prev_hash:
            return False, f"Chain break at seq {rec.seq}: prev_hash mismatch."
        canonical = json.dumps(
            {
                "seq": rec.seq,
                "run_id": rec.run_id,
                "event_type": rec.event_type,
                "payload": rec.payload,
                "prev_hash": rec.prev_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if rec.record_hash != expected:
            return False, f"Tamper detected at seq {rec.seq}: record_hash mismatch."
        prev_hash = rec.record_hash
    return True, f"Verified {len(lines)} audit records cleanly."


class _DefaultFilePcnTrigger:
    def __init__(self, pcn_path: Path | None) -> None:
        self._pcn_path = pcn_path

    def fetch_latest(self) -> PcnEvent | None:
        if self._pcn_path is None or not self._pcn_path.exists():
            return None
        return PcnEvent.model_validate_json(self._pcn_path.read_text(encoding="utf-8"))


class _DefaultPolicyGate:
    def __init__(self, kill_switch: KillSwitchSupervisor) -> None:
        self._kill_switch = kill_switch

    def authorize(self, action: str, context: dict[str, Any]) -> PolicyDecision:
        run_id = str(context.get("run_id", ""))
        if run_id and self._kill_switch.is_killed(run_id):
            return PolicyDecision(
                allowed=False,
                action=action,
                reason="Run terminated by KillSwitchSupervisor.",
                rule_id="KILL_SWITCH_ACTIVE",
            )
        return PolicyDecision(
            allowed=True,
            action=action,
            reason="Authorized by default policy gate.",
            rule_id="DEFAULT_ALLOW",
        )


class _DefaultKillSwitch:
    """Process-level KillSwitchSupervisor with real OS PID termination and SQLite control-plane sync."""

    def __init__(self, state_db_path: Path | None = None) -> None:
        self._killed: dict[str, str] = {}
        self._pids: dict[str, list[int]] = {}
        self._state_db_path = state_db_path

    def register_pid(self, run_id: str, pid: int) -> None:
        self._pids.setdefault(run_id, []).append(pid)

    def is_killed(self, run_id: str) -> bool:
        if run_id in self._killed:
            return True
        if self._state_db_path and self._state_db_path.exists():
            try:
                from pinproof.controller.fsm import StateStore
                st = StateStore(self._state_db_path)
                try:
                    _ep, killed, _reason = st.get_control_state()
                    return killed
                finally:
                    st.close()
            except Exception:
                return False
        return False

    def trigger_kill(self, run_id: str, reason: str) -> None:
        self._killed[run_id] = reason
        for pid in list(self._pids.get(run_id, [])):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                pass


class _DefaultJsonlAuditLogger:
    def __init__(self, log_path: Path) -> None:
        self._log_path = log_path
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        self._seq = 0
        self._prev_hash = "0" * 64

    def append(self, run_id: str, event_type: str, payload: dict[str, Any]) -> AuditRecord:
        self._seq += 1
        canonical = json.dumps(
            {
                "seq": self._seq,
                "run_id": run_id,
                "event_type": event_type,
                "payload": payload,
                "prev_hash": self._prev_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        rec_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        rec = AuditRecord(
            seq=self._seq,
            run_id=run_id,
            event_type=event_type,
            payload=payload,
            prev_hash=self._prev_hash,
            record_hash=rec_hash,
        )
        self._prev_hash = rec_hash
        with self._log_path.open("a", encoding="utf-8") as fh:
            fh.write(rec.model_dump_json() + "\n")
        return rec

    def verify_chain(self) -> bool:
        ok, _ = verify_audit_jsonl(self._log_path)
        return ok


class _DefaultMonitorBus:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def emit(self, run_id: str, stage: str, data: dict[str, Any]) -> None:
        self.events.append({"run_id": run_id, "stage": stage, "data": data})


def build_pinproof_app(
    *,
    pcn_path: Path | None = None,
    audit_log_path: Path = Path("audit_logs/pinproof_audit.jsonl"),
    offline: bool = True,
    trigger: PcnTrigger | None = None,
    extractor: EvidenceExtractor | None = None,
    verifier: VerificationKernel | None = None,
    stager: KiCadStager | None = None,
    policy_gate: PolicyGate | None = None,
    kill_switch: KillSwitchSupervisor | None = None,
    audit: AuditLogger | None = None,
    monitor: MonitorBus | None = None,
) -> tuple[Any, OrchestratorDeps]:
    """Build the PinProof LangGraph application with injected or real subsystem defaults."""
    from pinproof.evidence import DoclingEvidenceExtractor
    from pinproof.kicad import DefaultTier1PolicyGate, KiCadEcoStager
    from pinproof.orchestrator.graph import OrchestratorDeps, build_orchestrator_graph
    from pinproof.verifier.z3_kernel import Z3LdoVerifier

    ks = kill_switch or _DefaultKillSwitch()
    base_pg = policy_gate or DefaultTier1PolicyGate()

    class _KillAwarePolicyGate:
        def authorize(self, action: str, context: dict[str, Any]) -> PolicyDecision:
            rid = str(context.get("run_id", ""))
            if rid and ks.is_killed(rid):
                return PolicyDecision(
                    allowed=False,
                    action=action,
                    reason="Run terminated by KillSwitchSupervisor.",
                    rule_id="KILL_SWITCH_ACTIVE",
                )
            return base_pg.authorize(action, context)

    pg = _KillAwarePolicyGate()
    al = audit or _DefaultJsonlAuditLogger(audit_log_path)
    mb = monitor or _DefaultMonitorBus()
    vk = verifier or Z3LdoVerifier()
    tr = trigger or _DefaultFilePcnTrigger(pcn_path)
    ex = extractor or DoclingEvidenceExtractor(offline_mode=offline)
    st = stager or KiCadEcoStager(policy_gate=pg, kill_switch=ks, allow_offline_fallback=offline)

    deps = OrchestratorDeps(
        trigger=tr,
        extractor=ex,
        verifier=vk,
        stager=st,
        policy_gate=pg,
        kill_switch=ks,
        audit=al,
        monitor=mb,
    )
    return build_orchestrator_graph(deps), deps
