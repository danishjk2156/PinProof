"""Shared pytest fixtures for all PinProof subsystems (Persons 1–4)."""

from __future__ import annotations

import pytest

from pinproof.contracts import (
    AdjacentComponent,
    BoardConstraints,
    CandidateSpec,
    CoutSpec,
    EsrRange,
    EvidenceItem,
    EvidenceStatus,
    IoutEnvelope,
    KiCadContext,
    PcnEvent,
    RatingType,
    RuleCheckResult,
    TempEnvelope,
    ThermalAssumptions,
    Tier,
    Verdict,
    VerificationResult,
    VoltageEnvelope,
    VoutEnvelope,
    Z3Status,
)


def _ev(
    value: str | None,
    unit: str | None,
    rating_type: RatingType | None,
    status: EvidenceStatus = EvidenceStatus.GUARANTEED_BOUND,
    page: int = 4,
    verbatim: str = "Mock datasheet entry",
) -> EvidenceItem:
    return EvidenceItem(
        value=value,
        unit=unit,
        rating_type=rating_type,
        conditions="Recommended operating",
        evidence_status=status,
        page=page,
        bbox=[72.0, 310.0, 512.0, 326.0],
        verbatim_text=verbatim,
        source_sha256="a" * 64,
    )


@pytest.fixture
def mock_pcn_event() -> PcnEvent:
    return PcnEvent(
        event_id="pcn-001",
        source="local_fixture",
        affected_mpn="TLV70033DDCR",
        manufacturer="Texas Instruments",
        status="EOL",
        notice_id="PCN-2026-001",
        effective_date="2026-12-31",
        last_time_buy_date="2026-11-15",
        recommended_replacements=["TPS7A0533PDBVR", "LP2985-33DBVR"],
        raw_subject="EOL Notice for TLV70033DDCR",
    )


@pytest.fixture
def mock_board_constraints() -> BoardConstraints:
    return BoardConstraints(
        board_id="sensor-node-rev2",
        target_ref="U3",
        target_mpn="TLV70033DDCR",
        vin_v=VoltageEnvelope(min=4.75, nom=5.0, max=5.25, surge_max=6.0),
        vout_v=VoutEnvelope(nom=3.3, min_allowed=3.20, max_allowed=3.40),
        iout_a=IoutEnvelope(min=0.005, cont_max=0.150, peak_max=0.180),
        ambient_temp_c=TempEnvelope(min=-10.0, max=55.0),
        tj_max_allowed_c=125.0,
        cout=CoutSpec(
            mpn="CL10A106KP8NNNC",
            effective_uf=4.7,
            esr_ohm=EsrRange(min=0.005, max=0.050),
        ),
        thermal_assumptions=ThermalAssumptions(
            rtheta_ja_c_per_w=180.0,
            board_layout_verified=False,
        ),
    )


@pytest.fixture
def mock_passing_candidate() -> CandidateSpec:
    return CandidateSpec(
        mpn="TPS7A0533PDBVR",
        raw_mpn="TPS7A0533PDBVR",
        manufacturer="Texas Instruments",
        source_sha256="a" * 64,
        datasheet_rev="Rev D (2025-09)",
        package_code="SOT-23-5 (DBV)",
        footprint="Package_TO_SOT_SMD:SOT-23-5",
        pin_map={"1": "IN", "2": "GND", "3": "EN", "4": "NC", "5": "OUT"},
        parameters={
            "vin_min_v": _ev("1.4", "V", RatingType.MIN),
            "vin_max_v": _ev("5.5", "V", RatingType.MAX),
            "vin_abs_max_v": _ev("6.0", "V", RatingType.ABS_MAX),
            "vout_nom_v": _ev("3.3", "V", RatingType.NOM),
            "vout_tol_pct": _ev("1.5", "%", RatingType.MAX),
            "iout_max_a": _ev("0.200", "A", RatingType.MAX),
            "v_dropout_max_v": _ev("0.235", "V", RatingType.MAX),
            "iq_max_ua": _ev("3.0", "uA", RatingType.MAX),
            "cout_min_uf": _ev("1.0", "uF", RatingType.MIN),
            "cout_max_uf": _ev("47.0", "uF", RatingType.MAX),
            "esr_min_ohm": _ev("0.001", "Ohm", RatingType.MIN),
            "esr_max_ohm": _ev("1.0", "Ohm", RatingType.MAX),
            "rtheta_ja_c_per_w": _ev("185.0", "C/W", RatingType.MAX),
            "tj_max_c": _ev("125.0", "C", RatingType.MAX),
        },
    )


@pytest.fixture
def mock_trap_candidate(mock_passing_candidate: CandidateSpec) -> CandidateSpec:
    """Candidate that fails VIN operating max and dropout/ESR checks."""
    trap = mock_passing_candidate.model_copy(deep=True)
    trap.mpn = "TRAP_LDO_3V3"
    trap.raw_mpn = "TRAP_LDO_3V3"
    trap.parameters["vin_max_v"] = _ev("5.0", "V", RatingType.MAX, verbatim="Max VIN = 5.0 V")
    trap.parameters["v_dropout_max_v"] = _ev("1.8", "V", RatingType.MAX, verbatim="VDO = 1.8 V")
    return trap


@pytest.fixture
def mock_incomplete_candidate(mock_passing_candidate: CandidateSpec) -> CandidateSpec:
    """Candidate with missing / typical-only critical parameters."""
    inc = mock_passing_candidate.model_copy(deep=True)
    inc.mpn = "INCOMPLETE_LDO_3V3"
    inc.raw_mpn = "INCOMPLETE_LDO_3V3"
    inc.parameters["rtheta_ja_c_per_w"] = _ev(
        "NOT_FOUND", None, None, status=EvidenceStatus.NOT_SPECIFIED, verbatim=""
    )
    return inc


@pytest.fixture
def mock_kicad_context() -> KiCadContext:
    return KiCadContext(
        project_dir="kicad_project",
        target_ref="U3",
        target_mpn="TLV70033DDCR",
        package_code="SOT-23-5 (DBV)",
        footprint="Package_TO_SOT_SMD:SOT-23-5",
        pin_map={"1": "IN", "2": "GND", "3": "EN", "4": "NC", "5": "OUT"},
        connected_nets={"1": "+5V", "2": "GND", "3": "+5V", "4": "NC", "5": "+3V3"},
        adjacent_caps=[
            AdjacentComponent(ref="C1", value="1uF", mpn="CL10A105KA8NNNC", net="+5V"),
            AdjacentComponent(ref="C2", value="4.7uF", mpn="CL10A106KP8NNNC", net="+3V3"),
        ],
        original_sha256_map={"sensor_node.kicad_sch": "b" * 64},
    )


@pytest.fixture
def mock_verification_pass() -> VerificationResult:
    return VerificationResult(
        candidate_mpn="TPS7A0533PDBVR",
        verdict=Verdict.BOUNDED_PASS,
        tier=Tier.TIER_1,
        phase1_domain_sat=True,
        rules=[
            RuleCheckResult(
                rule_id="VIN_OPERATING_MAX",
                status=Verdict.BOUNDED_PASS,
                z3_result=Z3Status.UNSAT,
            )
        ],
        summary="All 8 modeled LDO checks UNSAT for violation within declared bounds.",
    )


@pytest.fixture
def mock_verification_reject() -> VerificationResult:
    return VerificationResult(
        candidate_mpn="TRAP_LDO_3V3",
        verdict=Verdict.REJECT,
        tier=Tier.NONE,
        phase1_domain_sat=True,
        rules=[
            RuleCheckResult(
                rule_id="VIN_OPERATING_MAX",
                status=Verdict.REJECT,
                z3_result=Z3Status.SAT,
                counterexample={"vin_v": "5.25", "limit_v": "5.0"},
                evidence_ref={"page": 4, "source_sha256": "a" * 64},
            )
        ],
        summary="Rejected on VIN_OPERATING_MAX.",
    )
