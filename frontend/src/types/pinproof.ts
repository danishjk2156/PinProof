export type EvidenceStatus =
  | "GUARANTEED_BOUND"
  | "TYPICAL_ONLY"
  | "GRAPH_ONLY"
  | "NOT_SPECIFIED"
  | "CONFLICT";

export type Verdict = "REJECT" | "BOUNDED_PASS" | "INCOMPLETE" | "HUMAN_REVIEW";
export type Tier = "TIER_1" | "TIER_2" | "NONE";
export type Z3Status = "SAT" | "UNSAT" | "UNKNOWN";
export type PolicyActionDecision = "ALLOW" | "DENY" | "HALT";

export interface BoardConstraints {
  board_id: string;
  target_ref: string;
  target_mpn: string;
  vin_v: {
    min: number;
    nom: number;
    max: number;
    surge_max: number;
  };
  vout_v: {
    nom: number;
    min_allowed: number;
    max_allowed: number;
  };
  iout_a: {
    min: number;
    cont_max: number;
    peak_max: number;
  };
  ambient_temp_c: {
    min: number;
    max: number;
  };
  tj_max_allowed_c: number;
  cout: {
    mpn: string;
    effective_uf: number;
    esr_ohm: {
      min: number;
      max: number;
    };
  };
  thermal_assumptions: {
    rtheta_ja_c_per_w: number;
    board_layout_verified: boolean;
  };
}

export interface ParameterEvidence {
  value: string;
  unit: string;
  rating_type: string;
  conditions: string;
  evidence_status: EvidenceStatus;
  page: number;
  bbox: [number, number, number, number];
  verbatim_text: string;
}

export interface CandidateSpec {
  mpn: string;
  source_sha256: string;
  datasheet_rev: string;
  package_code: string;
  pin_map: Record<string, string>;
  parameters: Record<string, ParameterEvidence>;
}

export interface RuleResult {
  rule_id: string;
  status: string;
  z3_result: Z3Status;
  measured?: string;
  limit?: string;
  param_key?: string;
  counterexample?: Record<string, string>;
  evidence_ref?: {
    page: number;
    source_sha256: string;
  };
}

export interface VerificationResult {
  candidate_mpn: string;
  verdict: Verdict;
  tier: Tier;
  phase1_domain_sat: boolean;
  rules: RuleResult[];
}

export interface AuditEvent {
  seq: number;
  timestamp: string;
  stage: string;
  actor: string;
  action: string;
  policy_decision: PolicyActionDecision;
  prev_hash: string;
  entry_hash: string;
  details: string;
}

export interface EcoStagingData {
  worktree_path: string;
  branch_name: string;
  netlist_identical: boolean;
  new_erc_errors: number;
  new_drc_errors: number;
  unified_diff: string;
  status: "PENDING_APPROVAL" | "TIER_2_REDLINE" | "HALTED" | "IDLE";
}

export interface KillSwitchReport {
  killed: boolean;
  terminated_pids: number[];
  worktree_deleted: boolean;
  post_kill_writes_blocked: boolean;
  original_sha256_verified: boolean;
  timestamp: string;
}

export type NavView =
  | "monitor"
  | "trace"
  | "hardware"
  | "verification"
  | "eco"
  | "audit";

export interface StepTrace {
  step_number: number;
  step_name: string;
  feature_ids: string[];
  feature_names: string[];
  module_path: string;
  input_payload: Record<string, unknown>;
  output_payload: Record<string, unknown>;
  verdict_or_status: string;
  duration_ms: number;
}

export type PipelineStageState = "pending" | "active" | "done" | "error" | "halted";

export interface PipelineStage {
  id: number;
  label: string;
  status: PipelineStageState;
}
