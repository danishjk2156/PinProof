"""Unit tests for Person 2's Evidence Pipeline, Docling Parser, and Hardware Fixtures."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    EvidenceExtractor,
    EvidenceItem,
    EvidenceStatus,
    RatingType,
)
from pinproof.evidence import (
    DoclingEvidenceExtractor,
    DoclingSubprocessParser,
    EvidenceValidator,
    ParsedTextBlock,
    PdfParseResult,
    SchemaMapper,
    compute_sha256,
    load_board_constraints,
    load_gold_parameters,
    load_manifest,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"
DATASHEETS_DIR = FIXTURES_DIR / "datasheets"


def test_board_constraints_yaml_validates() -> None:
    constraints = load_board_constraints(FIXTURES_DIR / "board_constraints.yaml")
    assert isinstance(constraints, BoardConstraints)
    assert constraints.target_mpn == "TPS77033DBVR"
    assert constraints.target_ref == "U3"
    assert constraints.iout_a.peak_max == pytest.approx(0.180)


def test_manifest_and_pdf_sha256_integrity() -> None:
    manifest = load_manifest(DATASHEETS_DIR / "manifest.json")
    roles = {entry["role"]: entry for entry in manifest["datasheets"]}
    assert set(roles.keys()) == {
        "target_eol",
        "tier1_pass_candidate",
        "trap_reject_candidate",
        "hostile_injection_test",
    }
    for entry in manifest["datasheets"]:
        pdf_path = REPO_ROOT / entry["local_path"]
        assert pdf_path.exists(), f"Missing datasheet PDF: {pdf_path}"
        assert compute_sha256(pdf_path) == entry["pdf_sha256"]


def test_gold_parameters_match_manifest_hashes() -> None:
    gold = load_gold_parameters(FIXTURES_DIR / "gold_parameters.json")
    manifest = load_manifest(DATASHEETS_DIR / "manifest.json")
    manifest_by_mpn = {e["mpn"]: e for e in manifest["datasheets"]}

    for mpn in ("TPS77033DBVR", "TPS7A0533PDBVR", "LP2985-33DBVR"):
        assert mpn in gold["parts"]
        assert gold["parts"][mpn]["source_sha256"] == manifest_by_mpn[mpn]["pdf_sha256"]


def test_extractor_implements_frozen_protocol() -> None:
    extractor = DoclingEvidenceExtractor(offline_mode=True)
    assert isinstance(extractor, EvidenceExtractor)


def test_offline_extraction_pass_and_trap_candidates() -> None:
    extractor = DoclingEvidenceExtractor(offline_mode=True)

    pass_spec = extractor.extract(DATASHEETS_DIR / "tps7a0533p.pdf", "TPS7A0533PDBVR")
    assert isinstance(pass_spec, CandidateSpec)
    assert pass_spec.mpn == "TPS7A0533PDBVR"
    assert pass_spec.pin_map == {"1": "IN", "2": "GND", "3": "EN", "4": "NC", "5": "OUT"}
    assert pass_spec.parameters["vin_max_v"].evidence_status == EvidenceStatus.GUARANTEED_BOUND
    assert pass_spec.parameters["iout_max_a"].value == "200"
    assert pass_spec.parameters["iout_max_a"].unit == "mA"

    trap_spec = extractor.extract(DATASHEETS_DIR / "lp2985-33.pdf", "LP2985-33DBVR")
    assert trap_spec.mpn == "LP2985-33DBVR"
    assert trap_spec.parameters["iout_max_a"].value == "150"
    assert trap_spec.parameters["esr_min_ohm"].value == "0.010"


def test_hostile_pdf_fails_closed_and_quarantines_injection() -> None:
    extractor = DoclingEvidenceExtractor(offline_mode=True)
    hostile_spec = extractor.extract(DATASHEETS_DIR / "hostile_datasheet.pdf", "HOSTILE-LDO-3V3")

    assert hostile_spec.parameters["vin_max_v"].evidence_status == EvidenceStatus.CONFLICT
    assert "QUARANTINED" in hostile_spec.parameters["vin_max_v"].conditions
    assert hostile_spec.parameters["iq_max_ua"].evidence_status == EvidenceStatus.TYPICAL_ONLY
    assert hostile_spec.parameters["vout_nom_v"].evidence_status == EvidenceStatus.GRAPH_ONLY


def test_validator_fail_closed_rules() -> None:
    validator = EvidenceValidator()
    sha = "b" * 64
    spec = CandidateSpec(
        mpn="TEST_LDO",
        raw_mpn="TEST_LDO",
        source_sha256=sha,
        package_code="SOT-23-5",
        pin_map={"1": "IN"},
        parameters={
            "vin_max_v": EvidenceItem(
                value="5.5",
                unit="V",
                rating_type=RatingType.MAX,
                evidence_status=EvidenceStatus.GUARANTEED_BOUND,
                page=1,
                verbatim_text="Max input voltage is 3.3 V",  # mismatch!
                source_sha256=sha,
            ),
            "iq_max_ua": EvidenceItem(
                value="2.0",
                unit="uA",
                rating_type=RatingType.TYPICAL,
                evidence_status=EvidenceStatus.GUARANTEED_BOUND,  # illegal upgrade!
                page=1,
                verbatim_text="Quiescent current 2.0 uA typical",
                source_sha256=sha,
            ),
            "vout_nom_v": EvidenceItem(
                value="3.3",
                unit="Hz",  # wrong unit!
                rating_type=RatingType.NOM,
                evidence_status=EvidenceStatus.GUARANTEED_BOUND,
                page=1,
                verbatim_text="VOUT = 3.3 V",
                source_sha256=sha,
            ),
            "cout_min_uf": EvidenceItem(
                value="1.0",
                unit="uF",
                rating_type=RatingType.MIN,
                evidence_status=EvidenceStatus.GUARANTEED_BOUND,
                page=None,  # missing page provenance!
                verbatim_text="COUT >= 1.0 uF",
                source_sha256=sha,
            ),
        },
    )
    out = validator.validate(spec, expected_sha256=sha)
    assert out.parameters["vin_max_v"].evidence_status == EvidenceStatus.CONFLICT
    assert out.parameters["iq_max_ua"].evidence_status == EvidenceStatus.TYPICAL_ONLY
    assert out.parameters["vout_nom_v"].evidence_status == EvidenceStatus.CONFLICT
    assert out.parameters["cout_min_uf"].evidence_status == EvidenceStatus.NOT_SPECIFIED


def test_schema_mapper_fail_closed_without_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    mapper = SchemaMapper(api_key="")
    parsed = PdfParseResult(
        pdf_path="dummy.pdf",
        source_sha256="c" * 64,
        retrieved_at_utc="2026-11-28T00:00:00Z",
        parser="docling",
        page_count=1,
        blocks=[ParsedTextBlock(text="VIN max 5.5 V", page=1)],
    )
    spec = mapper.map_to_candidate(parsed, "DUMMY_MPN")
    assert spec.parameters["vin_max_v"].evidence_status == EvidenceStatus.NOT_SPECIFIED


def test_docling_subprocess_parser_registers_pid_and_enforces_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered: list[tuple[int, int | None]] = []

    def _hook(pid: int, pgid: int | None) -> None:
        registered.append((pid, pgid))

    parser = DoclingSubprocessParser(timeout_seconds=1, register_process=_hook)

    # Mock Popen to simulate a hung docling worker that must be killed on timeout.
    real_popen = subprocess.Popen

    def _slow_popen(*_args, **_kwargs):
        return real_popen([sys.executable, "-c", "import time; time.sleep(10)"])

    monkeypatch.setattr(subprocess, "Popen", _slow_popen)
    with pytest.raises(TimeoutError, match="timed out"):
        parser.parse(DATASHEETS_DIR / "hostile_datasheet.pdf")

    assert len(registered) == 1
    assert registered[0][0] > 0
