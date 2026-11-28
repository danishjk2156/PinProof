"""Smoke tests verifying frozen contracts and shared mock fixtures."""

from __future__ import annotations

from pinproof.contracts import (
    AuditRecord,
    BoardConstraints,
    CandidateSpec,
    EcoBundle,
    EvidenceStatus,
    KiCadContext,
    PcnEvent,
    PolicyDecision,
    Tier,
    Verdict,
    VerificationResult,
)


def test_mock_fixtures_validate(
    mock_pcn_event: PcnEvent,
    mock_board_constraints: BoardConstraints,
    mock_passing_candidate: CandidateSpec,
    mock_trap_candidate: CandidateSpec,
    mock_incomplete_candidate: CandidateSpec,
    mock_kicad_context: KiCadContext,
    mock_verification_pass: VerificationResult,
    mock_verification_reject: VerificationResult,
) -> None:
    assert mock_pcn_event.status == "EOL"
    assert mock_board_constraints.target_ref == "U3"
    assert mock_passing_candidate.parameters["vin_max_v"].evidence_status == EvidenceStatus.GUARANTEED_BOUND
    assert mock_trap_candidate.mpn == "TRAP_LDO_3V3"
    assert mock_incomplete_candidate.parameters["rtheta_ja_c_per_w"].evidence_status == EvidenceStatus.NOT_SPECIFIED
    assert mock_kicad_context.pin_map["1"] == "IN"
    assert mock_verification_pass.verdict == Verdict.BOUNDED_PASS
    assert mock_verification_pass.tier == Tier.TIER_1
    assert mock_verification_reject.verdict == Verdict.REJECT


def test_eco_policy_and_audit_models() -> None:
    eco = EcoBundle(
        run_id="run-1",
        candidate_mpn="TPS7A0533PDBVR",
        tier=Tier.TIER_1,
        worktree_path=".pinproof_worktrees/run-1",
        netlist_equal=True,
        status="PENDING_APPROVAL",
    )
    policy = PolicyDecision(
        allowed=True,
        action="stage_eco",
        reason="Tier 1 verified",
        rule_id="POLICY_TIER1_ONLY",
    )
    audit = AuditRecord(
        seq=1,
        run_id="run-1",
        event_type="ECO_STAGED",
        payload={"mpn": eco.candidate_mpn},
        prev_hash="0" * 64,
        record_hash="c" * 64,
    )
    assert eco.netlist_equal is True
    assert policy.allowed is True
    assert audit.seq == 1
