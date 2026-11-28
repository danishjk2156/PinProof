"""Unit tests for deterministic unit normalizer and two-phase Z3 kernel."""

from __future__ import annotations

from fractions import Fraction

import pytest

from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    EvidenceStatus,
    KiCadContext,
    Tier,
    Verdict,
    Z3Status,
)
from pinproof.verifier.units import (
    MissingOrInvalidValueError,
    UnknownUnitError,
    normalize_to_si,
)
from pinproof.verifier.z3_kernel import Z3LdoVerifier


def test_unit_normalization_exact() -> None:
    val, unit = normalize_to_si("235", "mV", "V")
    assert val == Fraction(235, 1000)
    assert unit == "V"

    cap, c_unit = normalize_to_si("4.7", "µF", "F")
    assert cap == Fraction(47, 10_000_000)
    assert c_unit == "F"


def test_unit_normalization_fails_closed() -> None:
    with pytest.raises(MissingOrInvalidValueError):
        normalize_to_si("NOT_FOUND", "V", "V")
    with pytest.raises(UnknownUnitError):
        normalize_to_si("5.0", "furlongs", "V")


def test_z3_passing_tier1_candidate(
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_passing_candidate: CandidateSpec,
) -> None:
    verifier = Z3LdoVerifier()
    res = verifier.verify(mock_board_constraints, mock_kicad_context, mock_passing_candidate)
    assert res.phase1_domain_sat is True
    assert res.verdict == Verdict.BOUNDED_PASS
    assert res.tier == Tier.TIER_1
    assert len(res.rules) == 8
    assert all(r.status == Verdict.BOUNDED_PASS for r in res.rules)


def test_z3_trap_candidate_rejected_with_counterexample(
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_trap_candidate: CandidateSpec,
) -> None:
    verifier = Z3LdoVerifier()
    res = verifier.verify(mock_board_constraints, mock_kicad_context, mock_trap_candidate)
    assert res.phase1_domain_sat is True
    assert res.verdict == Verdict.REJECT
    assert res.tier == Tier.NONE
    vin_rule = next(r for r in res.rules if r.rule_id == "VIN_OPERATING_AND_ABS_MAX")
    assert vin_rule.z3_result == Z3Status.SAT
    assert vin_rule.counterexample is not None
    assert float(vin_rule.counterexample["vin_v"]) > 5.0


def test_z3_phase1_inconsistent_domain_aborts(
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_passing_candidate: CandidateSpec,
) -> None:
    bad_constraints = mock_board_constraints.model_copy(deep=True)
    bad_constraints.vin_v.min = 6.0
    bad_constraints.vin_v.max = 4.0  # Contradictory domain D(x)
    verifier = Z3LdoVerifier()
    res = verifier.verify(bad_constraints, mock_kicad_context, mock_passing_candidate)
    assert res.phase1_domain_sat is False
    assert res.verdict == Verdict.MODEL_INCONSISTENT
    assert res.tier == Tier.NONE


def test_z3_incomplete_on_missing_or_typical_only(
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_incomplete_candidate: CandidateSpec,
    mock_passing_candidate: CandidateSpec,
) -> None:
    verifier = Z3LdoVerifier()
    res = verifier.verify(mock_board_constraints, mock_kicad_context, mock_incomplete_candidate)
    assert res.verdict == Verdict.INCOMPLETE
    assert res.tier == Tier.NONE

    typ = mock_passing_candidate.model_copy(deep=True)
    typ.parameters["v_dropout_max_v"].evidence_status = EvidenceStatus.TYPICAL_ONLY
    res_typ = verifier.verify(mock_board_constraints, mock_kicad_context, typ)
    assert res_typ.verdict == Verdict.INCOMPLETE


def test_z3_pin_synonym_and_tier2_escalation(
    mock_board_constraints: BoardConstraints,
    mock_kicad_context: KiCadContext,
    mock_passing_candidate: CandidateSpec,
) -> None:
    verifier = Z3LdoVerifier()
    # Synonyms (VIN vs IN, VOUT vs OUT) should still pass Tier 1
    syn = mock_passing_candidate.model_copy(deep=True)
    syn.pin_map = {"1": "VIN", "2": "VSS", "3": "CE", "4": "DNC", "5": "VOUT"}
    res_syn = verifier.verify(mock_board_constraints, mock_kicad_context, syn)
    assert res_syn.verdict == Verdict.BOUNDED_PASS
    assert res_syn.tier == Tier.TIER_1

    # Different package -> TIER_2 HUMAN_REVIEW
    pkg_diff = mock_passing_candidate.model_copy(deep=True)
    pkg_diff.package_code = "SOIC-8"
    res_pkg = verifier.verify(mock_board_constraints, mock_kicad_context, pkg_diff)
    assert res_pkg.verdict == Verdict.HUMAN_REVIEW
    assert res_pkg.tier == Tier.TIER_2

    # Unrecognized pin label -> INCOMPLETE
    unk = mock_passing_candidate.model_copy(deep=True)
    unk.pin_map["4"] = "MYSTERY_PIN"
    res_unk = verifier.verify(mock_board_constraints, mock_kicad_context, unk)
    assert res_unk.verdict == Verdict.INCOMPLETE
