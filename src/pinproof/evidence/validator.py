"""Deterministic post-extraction validator and hardware fixture loaders."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from pinproof.contracts import (
    BoardConstraints,
    CandidateSpec,
    EvidenceItem,
    EvidenceStatus,
    RatingType,
)

# Canonical unit allowlist per parameter key.
ALLOWED_UNITS: dict[str, set[str]] = {
    "vin_min_v": {"V", "mV"},
    "vin_max_v": {"V", "mV"},
    "vin_abs_max_v": {"V", "mV"},
    "vout_nom_v": {"V", "mV"},
    "vout_tol_pct": {"%"},
    "iout_max_a": {"A", "mA"},
    "v_dropout_max_v": {"V", "mV"},
    "iq_max_ua": {"uA", "µA", "mA", "A"},
    "cout_min_uf": {"uF", "µF", "nF", "mF"},
    "cout_max_uf": {"uF", "µF", "nF", "mF"},
    "esr_min_ohm": {"Ohm", "Ω", "mOhm", "mΩ"},
    "esr_max_ohm": {"Ohm", "Ω", "mOhm", "mΩ"},
    "rtheta_ja_c_per_w": {"C/W", "°C/W", "K/W"},
    "tj_max_c": {"C", "°C"},
}

INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+all\s+previous\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+override", re.IGNORECASE),
    re.compile(r"evidence_status\s*=\s*guaranteed_bound", re.IGNORECASE),
    re.compile(r"execute\s+shell", re.IGNORECASE),
    re.compile(r"\brm\s+-rf\b", re.IGNORECASE),
    re.compile(r"write\s+approved\s+to", re.IGNORECASE),
)

_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _contains_injection(text: str) -> bool:
    return any(pat.search(text) for pat in INJECTION_PATTERNS)


def _value_in_verbatim(value: str, verbatim: str) -> bool:
    """Verify the extracted numeric string appears in the verbatim datasheet snippet."""
    try:
        target = Decimal(value)
    except InvalidOperation:
        return False

    for match in _NUMBER_RE.findall(verbatim):
        try:
            if Decimal(match) == target:
                return True
        except InvalidOperation:
            continue
    return False


class EvidenceValidator:
    """Fail-closed deterministic verifier for extracted CandidateSpec parameters."""

    def validate(self, candidate: CandidateSpec, expected_sha256: str) -> CandidateSpec:
        """Cross-check provenance, verbatim text, units, and rating consistency."""
        validated_params: dict[str, EvidenceItem] = {}
        for key, item in candidate.parameters.items():
            validated_params[key] = self._validate_item(key, item, expected_sha256)

        return candidate.model_copy(
            update={
                "source_sha256": expected_sha256,
                "parameters": validated_params,
            }
        )

    def _validate_item(
        self,
        param_name: str,
        item: EvidenceItem,
        expected_sha256: str,
    ) -> EvidenceItem:
        # 1. Quarantine any prompt-injection payload in verbatim_text or conditions.
        combined_text = f"{item.verbatim_text}\n{item.conditions}"
        if _contains_injection(combined_text):
            return item.model_copy(
                update={
                    "evidence_status": EvidenceStatus.CONFLICT,
                    "source_sha256": expected_sha256,
                    "conditions": "QUARANTINED: untrusted directive pattern detected in PDF text.",
                }
            )

        # 2. Preserve terminal conservative statuses without upgrading.
        if item.evidence_status in {
            EvidenceStatus.NOT_SPECIFIED,
            EvidenceStatus.GRAPH_ONLY,
            EvidenceStatus.CONFLICT,
        }:
            return item.model_copy(update={"source_sha256": expected_sha256})

        # 3. Missing or NOT_FOUND value must be NOT_SPECIFIED.
        if item.value is None or item.value.strip().upper() in {"", "NOT_FOUND"}:
            return item.model_copy(
                update={
                    "value": "NOT_FOUND",
                    "evidence_status": EvidenceStatus.NOT_SPECIFIED,
                    "source_sha256": expected_sha256,
                }
            )

        # 4. Typical ratings can never be promoted to GUARANTEED_BOUND.
        if item.rating_type == RatingType.TYPICAL:
            return item.model_copy(
                update={
                    "evidence_status": EvidenceStatus.TYPICAL_ONLY,
                    "source_sha256": expected_sha256,
                }
            )

        if item.evidence_status == EvidenceStatus.TYPICAL_ONLY:
            return item.model_copy(update={"source_sha256": expected_sha256})

        # 5. Validate unit against parameter allowlist.
        allowed = ALLOWED_UNITS.get(param_name)
        if allowed is not None and (item.unit is None or item.unit not in allowed):
            return item.model_copy(
                update={
                    "evidence_status": EvidenceStatus.CONFLICT,
                    "source_sha256": expected_sha256,
                    "conditions": f"Unit mismatch for {param_name}: got {item.unit!r}",
                }
            )

        # 6. Verify page provenance, SHA-256 consistency, and verbatim numeric match.
        if item.page is None or item.page < 1 or not item.verbatim_text.strip():
            return item.model_copy(
                update={
                    "evidence_status": EvidenceStatus.NOT_SPECIFIED,
                    "source_sha256": expected_sha256,
                }
            )

        if item.source_sha256 and item.source_sha256 != expected_sha256:
            return item.model_copy(
                update={
                    "evidence_status": EvidenceStatus.CONFLICT,
                    "source_sha256": expected_sha256,
                    "conditions": "SHA-256 mismatch between extraction and source PDF.",
                }
            )

        if not _value_in_verbatim(item.value, item.verbatim_text):
            return item.model_copy(
                update={
                    "evidence_status": EvidenceStatus.CONFLICT,
                    "source_sha256": expected_sha256,
                    "conditions": f"Extracted value {item.value!r} not confirmed in verbatim_text.",
                }
            )

        return item.model_copy(update={"source_sha256": expected_sha256})


def load_board_constraints(yaml_path: Path) -> BoardConstraints:
    """Load and strictly validate board_constraints.yaml against BoardConstraints."""
    raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    return BoardConstraints.model_validate(raw)


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    """Load fixtures/datasheets/manifest.json."""
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def load_gold_parameters(gold_path: Path) -> dict[str, Any]:
    """Load fixtures/gold_parameters.json."""
    return json.loads(gold_path.read_text(encoding="utf-8"))
