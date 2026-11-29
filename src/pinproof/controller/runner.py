"""Adapter bridging BoundedPinProofController (SQLite WAL + AtomicEpochGate) to PinProof's real subsystems."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pinproof.app import compute_project_sha256_map
from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    MonitorBus,
    PcnEvent,
    Verdict as ContractVerdict,
    VerificationResult,
)
from pinproof.controller.fsm import (
    AtomicEpochGate,
    BoundedPinProofController,
    EvidenceBundle,
    RunBudgets,
    RunResult,
    StateStore,
    Verdict as FsmVerdict,
    VerificationOutcome,
)
from pinproof.evidence import DoclingEvidenceExtractor
from pinproof.kicad import DefaultTier1PolicyGate, KiCadEcoStager
from pinproof.verifier.z3_kernel import Z3LdoVerifier


def run_bounded_fsm(
    *,
    run_id: str,
    project_dir: Path,
    constraints: BoardConstraints,
    pcn: PcnEvent,
    db_path: Path = Path("pinproof_state.db"),
    offline: bool = True,
    budgets: RunBudgets | None = None,
    monitor: MonitorBus | None = None,
) -> RunResult:
    """Execute PinProof qualification via BoundedPinProofController + AtomicEpochGate."""
    store = StateStore(db_path)
    gate = AtomicEpochGate(store)
    extractor_impl = DoclingEvidenceExtractor(offline_mode=offline)
    verifier_impl = Z3LdoVerifier()
    policy_gate = DefaultTier1PolicyGate()
    stager_impl = KiCadEcoStager(policy_gate=policy_gate)

    before_hashes = compute_project_sha256_map(project_dir)
    kicad_ctx = stager_impl.read_context(project_dir, constraints.target_ref)

    spec_cache: dict[str, CandidateSpec] = {}
    ver_cache: dict[str, VerificationResult] = {}

    def extract_adapter(candidate_mpn: str) -> EvidenceBundle:
        pdf_path = Path(f"fixtures/datasheets/{candidate_mpn}.pdf")
        spec = extractor_impl.extract(pdf_path, candidate_mpn)
        spec_cache[candidate_mpn] = spec
        return EvidenceBundle(
            mpn=spec.mpn,
            incomplete=False,
            specs={k: v.model_dump() for k, v in spec.parameters.items()},
            source_sha256=spec.source_sha256,
        )

    def verify_adapter(evidence: EvidenceBundle) -> VerificationOutcome:
        spec = spec_cache[evidence.mpn]
        res = verifier_impl.verify(constraints, kicad_ctx, spec)
        ver_cache[evidence.mpn] = res
        verdict_map = {
            ContractVerdict.REJECT: FsmVerdict.REJECT,
            ContractVerdict.BOUNDED_PASS: FsmVerdict.BOUNDED_PASS,
            ContractVerdict.INCOMPLETE: FsmVerdict.INCOMPLETE,
            ContractVerdict.HUMAN_REVIEW: FsmVerdict.HUMAN_REVIEW,
            ContractVerdict.MODEL_INCONSISTENT: FsmVerdict.MODEL_INCONSISTENT,
        }
        ce = next((r.counterexample for r in res.rules if r.counterexample), None)
        return VerificationOutcome(
            candidate_mpn=res.candidate_mpn,
            verdict=verdict_map[res.verdict],
            tier=res.tier.value,
            counterexample=ce,
            reason=res.summary,
        )

    def stage_adapter(candidate_mpn: str, outcome: VerificationOutcome) -> dict[str, Any]:
        spec = spec_cache[candidate_mpn]
        res = ver_cache[candidate_mpn]
        bundle = stager_impl.stage_eco(run_id, kicad_ctx, spec, res)
        return bundle.model_dump()

    def on_event(ev_type: str, data: dict[str, Any]) -> None:
        if monitor is not None:
            monitor.emit(run_id, ev_type, data)

    try:
        ctrl = BoundedPinProofController(
            store=store,
            gate=gate,
            extractor=extract_adapter,
            verifier=verify_adapter,
            stager=stage_adapter,
            budgets=budgets,
            on_event=on_event,
        )
        result = ctrl.run(run_id, constraints.target_mpn, list(pcn.recommended_replacements))
        after_hashes = compute_project_sha256_map(project_dir)
        assert before_hashes == after_hashes, "Original KiCad project files modified!"
        return result
    finally:
        store.close()
