"""Frozen Pydantic v2 data contracts shared across all four PinProof subsystems."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class EvidenceStatus(str, Enum):
    """Confidence classification for an extracted datasheet parameter."""

    GUARANTEED_BOUND = "GUARANTEED_BOUND"
    TYPICAL_ONLY = "TYPICAL_ONLY"
    GRAPH_ONLY = "GRAPH_ONLY"
    NOT_SPECIFIED = "NOT_SPECIFIED"
    CONFLICT = "CONFLICT"


class Verdict(str, Enum):
    """Conservative qualification outcome for a replacement candidate."""

    REJECT = "REJECT"
    BOUNDED_PASS = "BOUNDED_PASS"
    INCOMPLETE = "INCOMPLETE"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    MODEL_INCONSISTENT = "MODEL_INCONSISTENT"


class Tier(str, Enum):
    """Engineering change automation tier."""

    TIER_1 = "TIER_1"
    TIER_2 = "TIER_2"
    NONE = "NONE"


class RatingType(str, Enum):
    """Datasheet rating classification."""

    MIN = "min"
    NOM = "nom"
    MAX = "max"
    ABS_MAX = "abs_max"
    TYPICAL = "typical"


class Z3Status(str, Enum):
    """Raw Z3 solver result for a single phase or rule check."""

    SAT = "SAT"
    UNSAT = "UNSAT"
    UNKNOWN = "UNKNOWN"
    SKIPPED = "SKIPPED"


class PcnEvent(BaseModel):
    """Lifecycle alert (PCN/EOL) triggering a PinProof qualification run."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    source: str = Field(description="e.g., 'mailpit' or 'local_fixture'")
    affected_mpn: str
    manufacturer: str
    status: Literal["EOL", "NRFND", "LTB", "PCN_CHANGE"]
    notice_id: str
    effective_date: str | None = None
    last_time_buy_date: str | None = None
    recommended_replacements: list[str] = Field(default_factory=list)
    received_at_utc: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_subject: str = ""


class VoltageEnvelope(BaseModel):
    """Input voltage operating and surge envelope (V)."""

    model_config = ConfigDict(extra="forbid")

    min: float
    nom: float
    max: float
    surge_max: float


class VoutEnvelope(BaseModel):
    """Allowed output rail voltage band (V)."""

    model_config = ConfigDict(extra="forbid")

    nom: float
    min_allowed: float
    max_allowed: float


class IoutEnvelope(BaseModel):
    """Board load current envelope (A)."""

    model_config = ConfigDict(extra="forbid")

    min: float
    cont_max: float
    peak_max: float


class TempEnvelope(BaseModel):
    """Ambient temperature envelope (deg C)."""

    model_config = ConfigDict(extra="forbid")

    min: float
    max: float


class EsrRange(BaseModel):
    """Capacitor ESR range (Ohm)."""

    model_config = ConfigDict(extra="forbid")

    min: float
    max: float


class CoutSpec(BaseModel):
    """Output capacitor installed on the board."""

    model_config = ConfigDict(extra="forbid")

    mpn: str
    effective_uf: float
    esr_ohm: EsrRange


class ThermalAssumptions(BaseModel):
    """Conservative thermal screening assumptions."""

    model_config = ConfigDict(extra="forbid")

    rtheta_ja_c_per_w: float
    board_layout_verified: bool = False


class BoardConstraints(BaseModel):
    """Engineer-authored operating envelope manifest (board_constraints.yaml)."""

    model_config = ConfigDict(extra="forbid")

    board_id: str
    target_ref: str
    target_mpn: str
    vin_v: VoltageEnvelope
    vout_v: VoutEnvelope
    iout_a: IoutEnvelope
    ambient_temp_c: TempEnvelope
    tj_max_allowed_c: float
    cout: CoutSpec
    thermal_assumptions: ThermalAssumptions


class EvidenceItem(BaseModel):
    """Single provenance-backed parameter extracted from a manufacturer datasheet."""

    model_config = ConfigDict(extra="forbid")

    value: str | None = Field(
        default=None,
        description="Exact numeric string or 'NOT_FOUND' when absent.",
    )
    unit: str | None = None
    rating_type: RatingType | None = None
    conditions: str = ""
    evidence_status: EvidenceStatus
    page: int | None = None
    bbox: list[float] | None = Field(
        default=None,
        description="Bounding box [x0, y0, x1, y1] on the source page.",
    )
    verbatim_text: str = ""
    source_sha256: str = ""


class CandidateSpec(BaseModel):
    """Structured replacement candidate specification produced by Zone 1 / Evidence pipeline."""

    model_config = ConfigDict(extra="forbid")

    mpn: str = Field(description="Canonical comparison MPN.")
    raw_mpn: str = Field(description="Verbatim manufacturer ordering part number.")
    manufacturer: str = ""
    source_sha256: str
    datasheet_rev: str = ""
    package_code: str
    footprint: str = ""
    pin_map: dict[str, str] = Field(
        description="Physical pin number (str) -> canonical or raw pin function.",
    )
    parameters: dict[str, EvidenceItem] = Field(default_factory=dict)


class RuleCheckResult(BaseModel):
    """Outcome of a single deterministic or Z3-verified engineering check."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    status: Verdict
    z3_result: Z3Status = Z3Status.SKIPPED
    counterexample: dict[str, Any] | None = None
    evidence_ref: dict[str, Any] | None = None
    message: str = ""


class VerificationResult(BaseModel):
    """Full formal verification report emitted by Person 1's Z3 kernel."""

    model_config = ConfigDict(extra="forbid")

    candidate_mpn: str
    verdict: Verdict
    tier: Tier
    phase1_domain_sat: bool
    rules: list[RuleCheckResult] = Field(default_factory=list)
    summary: str = ""


class AdjacentComponent(BaseModel):
    """Adjacent passive component (e.g. input/output capacitor) connected to the LDO."""

    model_config = ConfigDict(extra="forbid")

    ref: str
    value: str
    mpn: str = ""
    net: str


class KiCadContext(BaseModel):
    """Read-only hardware context extracted from a KiCad 10 project via kicad-cli."""

    model_config = ConfigDict(extra="forbid")

    project_dir: str
    target_ref: str
    target_mpn: str
    package_code: str = ""
    footprint: str = ""
    pin_map: dict[str, str] = Field(default_factory=dict)
    connected_nets: dict[str, str] = Field(default_factory=dict)
    adjacent_caps: list[AdjacentComponent] = Field(default_factory=list)
    baseline_erc_path: str = ""
    baseline_drc_path: str = ""
    baseline_netlist_path: str = ""
    original_sha256_map: dict[str, str] = Field(default_factory=dict)


class EcoBundle(BaseModel):
    """Staged Pending-Approval ECO package produced in an isolated Git worktree."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    candidate_mpn: str
    tier: Tier
    worktree_path: str
    netlist_equal: bool
    new_erc_errors: int = 0
    new_drc_errors: int = 0
    git_diff_path: str = ""
    bom_diff_path: str = ""
    dossier_path: str = ""
    status: Literal["PENDING_APPROVAL", "TIER_2_REDLINE", "BLOCKED", "ROLLED_BACK"]


class PolicyDecision(BaseModel):
    """Out-of-band Policy Gate authorization decision."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool
    action: str
    reason: str
    rule_id: str
    timestamp_utc: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AuditRecord(BaseModel):
    """Single entry in the SHA-256 hash-chained JSONL audit log."""

    model_config = ConfigDict(extra="forbid")

    seq: int
    timestamp_utc: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    run_id: str
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    record_hash: str


class StepTrace(BaseModel):
    """Structured step-by-step Feature + Visual + Input/Output trace emitted by the bounded controller."""

    model_config = ConfigDict(extra="forbid")

    step_number: int
    step_name: str
    feature_ids: list[str] = Field(default_factory=list)
    feature_names: list[str] = Field(default_factory=list)
    module_path: str = ""
    status: Literal["RUNNING", "PASS", "REJECT", "INCOMPLETE", "HALTED", "KILLED"] = "PASS"
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_payload: dict[str, Any] = Field(default_factory=dict)
    visual_widgets: list[dict[str, Any]] = Field(default_factory=list)
    verdict_or_status: str = ""
    duration_ms: float = 0.0
