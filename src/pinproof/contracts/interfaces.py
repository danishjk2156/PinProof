"""Frozen Python Protocol interfaces between PinProof's four subsystems."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pinproof.contracts.models import (
    AuditRecord,
    BoardConstraints,
    CandidateSpec,
    EcoBundle,
    KiCadContext,
    PcnEvent,
    PolicyDecision,
    VerificationResult,
)


@runtime_checkable
class PcnTrigger(Protocol):
    """Ingests lifecycle alerts (Mailpit or local fixture) and emits PcnEvent."""

    def fetch_latest(self) -> PcnEvent | None: ...


@runtime_checkable
class EvidenceExtractor(Protocol):
    """Extracts a provenance-backed CandidateSpec from a manufacturer datasheet PDF."""

    def extract(self, pdf_path: Path, candidate_mpn: str) -> CandidateSpec: ...


@runtime_checkable
class VerificationKernel(Protocol):
    """Runs two-phase Z3 refutation against BoardConstraints, KiCadContext, and CandidateSpec."""

    def verify(
        self,
        constraints: BoardConstraints,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
    ) -> VerificationResult: ...


@runtime_checkable
class KiCadStager(Protocol):
    """Reads KiCad 10 context and stages Tier 1 ECOs in an isolated Git worktree."""

    def read_context(self, project_dir: Path, target_ref: str) -> KiCadContext: ...

    def stage_eco(
        self,
        run_id: str,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
        verification: VerificationResult,
    ) -> EcoBundle: ...


@runtime_checkable
class PolicyGate(Protocol):
    """Out-of-band deterministic mediator for all privileged filesystem and KiCad calls."""

    def authorize(self, action: str, context: dict[str, Any]) -> PolicyDecision: ...


@runtime_checkable
class KillSwitchSupervisor(Protocol):
    """OS-level process supervisor that kills workers, blocks post-kill writes, and rolls back."""

    def register_pid(self, run_id: str, pid: int) -> None: ...

    def is_killed(self, run_id: str) -> bool: ...

    def trigger_kill(self, run_id: str, reason: str) -> None: ...


@runtime_checkable
class AuditLogger(Protocol):
    """Append-only SHA-256 hash-chained JSONL audit log."""

    def append(self, run_id: str, event_type: str, payload: dict[str, Any]) -> AuditRecord: ...

    def verify_chain(self) -> bool: ...


@runtime_checkable
class MonitorBus(Protocol):
    """Live event stream for SSE / TUI monitoring."""

    def emit(self, run_id: str, stage: str, data: dict[str, Any]) -> None: ...
