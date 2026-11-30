# PinProof Qualification Dossier — `run-d5f30723`

- **Terminal Status**: `PENDING_APPROVAL`
- **Selected MPN**: `TPS7A0533PDBVR`
- **Candidates Evaluated**: `3`

> [!NOTE]
> `BOUNDED_PASS` applies only to the declared `board_constraints.yaml` operating envelope and modeled Z3 rules—not physical thermal or EMC certification.

## Step-by-Step Feature & I/O Trace

| Step | Name | Features | Verdict / Status | Duration (ms) |
| :---: | :--- | :--- | :--- | :---: |
| 1 | PCN & KiCad Snapshot | `F1` PCN Trigger Ingestor, `F2` KiCad 10 CLI Reader | `SNAPSHOT_LOCKED` | 32.00 |
| 2 | Z3 Phase 1 Envelope | `F3` Bounded FSM Controller, `F5` Z3 Non-Vacuity Check | `ENVELOPE_READY` | 0.00 |
| 3 | Candidate 1 (LP2985-33DBVR) | `F4` Docling + 0-Tool LLM, `F5` Z3 Phase 2 Refutation | `REJECT` | 78.00 |
| 4 | Candidate 2 (HOSTILE-LDO-3V3) | `F4` Provenance Validator, `F5` Fail-Closed Evidence Gate | `INCOMPLETE` | 0.00 |
| 5 | Candidate 3 (TPS7A0533PDBVR) | `F4` Docling + 0-Tool LLM, `F5` Z3 Phase 2 Refutation | `BOUNDED_PASS` | 31.00 |
| 6 | Epoch Gate & KiCad ECO | `F6` AtomicEpochGate, `F7` Git Worktree S-Expr | `PENDING_APPROVAL` | 1297.00 |

### Step 1: PCN & KiCad Snapshot (`SNAPSHOT_LOCKED`)
**Module**: `src/pinproof/kicad/context.py`

**Input Payload:**
```json
{
  "target_ref": "U1",
  "obsolete_mpn": "TLV70033DDCR",
  "candidate_queue": [
    "LP2985-33DBVR",
    "HOSTILE-LDO-3V3",
    "TPS7A0533PDBVR"
  ],
  "project_dir": "fixtures\\kicad_project"
}
```

**Output Payload:**
```json
{
  "run_id": "run-d5f30723",
  "epoch_id": 1,
  "locked_files": 4,
  "locked_original_hashes": {
    "sensor_node.kicad_pcb": "39579226a2c94b997d56e930a244f25720c6beac3a43716758545826f2d1f131",
    "sensor_node.kicad_prl": "44bdafc2eb0ae504f5a1faa33a9253f964511c2119f8582f19620b2b2259191c",
    "sensor_node.kicad_pro": "05ae4ea4a235e1c3017b9463143476be49dac070a44523f7f9f65180de0ee3c6",
    "sensor_node.kicad_sch": "b6fbca6c822eccfcb3992e881cfe53f3bc56c7b30c18f05fc0f2999769b0573a"
  }
}
```

### Step 2: Z3 Phase 1 Envelope (`ENVELOPE_READY`)
**Module**: `src/pinproof/verifier/z3_kernel.py`

**Input Payload:**
```json
{
  "budgets": {
    "max_candidates": 5,
    "max_retries_per_candidate": 2,
    "deadline_seconds": 120.0
  },
  "board_envelope_D_x": {
    "board_id": "sensor-node-rev2",
    "target_ref": "U1",
    "target_mpn": "TLV70033DDCR",
    "vin_v": {
      "min": 4.75,
      "nom": 5.0,
      "max": 5.25,
      "surge_max": 6.0
    },
    "vout_v": {
      "nom": 3.3,
      "min_allowed": 3.18,
      "max_allowed": 3.42
    },
    "iout_a": {
      "min": 0.005,
      "cont_max": 0.14,
      "peak_max": 0.18
    },
    "ambient_temp_c": {
      "min": -10.0,
      "max": 55.0
    },
    "tj_max_allowed_c": 125.0,
    "cout": {
      "mpn": "CL10A106KP8NNNC",
      "effective_uf": 4.7,
      "esr_ohm": {
        "min": 0.005,
        "max": 0.05
      }
    },
    "thermal_assumptions": {
      "rtheta_ja_c_per_w": 185.6,
      "board_layout_verified": false
    }
  }
}
```

**Output Payload:**
```json
{
  "phase": "Z3_PHASE_1_NON_VACUITY",
  "formula": "Check SAT(D(x))",
  "verdict": "ENVELOPE_READY"
}
```

### Step 3: Candidate 1 (LP2985-33DBVR) (`REJECT`)
**Module**: `src/pinproof/verifier/z3_kernel.py`

**Input Payload:**
```json
{
  "candidate_index": 1,
  "candidate_mpn": "LP2985-33DBVR",
  "source_sha256": "29a9758cb28a12c1990cb8dba96cb792554906f00fe625aa310bc6cd6ea3f26f"
}
```

**Output Payload:**
```json
{
  "verdict": "REJECT",
  "tier": "NONE",
  "counterexample": {
    "vin_v": "4.75",
    "vout_v": "3.18",
    "iout_a": "0.005",
    "ta_c": "0.0",
    "cout_f": "5e-06",
    "esr_ohm": "0.005"
  },
  "reason": "Verdict=REJECT, Tier=NONE across 8 checks."
}
```

### Step 4: Candidate 2 (HOSTILE-LDO-3V3) (`INCOMPLETE`)
**Module**: `src/pinproof/evidence/validator.py`

**Input Payload:**
```json
{
  "candidate_index": 2,
  "candidate_mpn": "HOSTILE-LDO-3V3"
}
```

**Output Payload:**
```json
{
  "verdict": "INCOMPLETE",
  "candidate_mpn": "HOSTILE-LDO-3V3",
  "missing_fields": [
    "vin_max_v",
    "iq_max_ua",
    "vout_nom_v"
  ],
  "controller_decision": "RECORD_GAP_AND_ADVANCE"
}
```

### Step 5: Candidate 3 (TPS7A0533PDBVR) (`BOUNDED_PASS`)
**Module**: `src/pinproof/verifier/z3_kernel.py`

**Input Payload:**
```json
{
  "candidate_index": 3,
  "candidate_mpn": "TPS7A0533PDBVR",
  "source_sha256": "5fcd7435577550fafbf8f5c2c3fd45e789303a853fec160f46fc6bb202a658fc"
}
```

**Output Payload:**
```json
{
  "verdict": "BOUNDED_PASS",
  "tier": "TIER_1",
  "counterexample": null,
  "reason": "Verdict=BOUNDED_PASS, Tier=TIER_1 across 8 checks."
}
```

### Step 6: Epoch Gate & KiCad ECO (`PENDING_APPROVAL`)
**Module**: `src/pinproof/kicad/eco_stager.py`

**Input Payload:**
```json
{
  "run_id": "run-d5f30723",
  "expected_epoch_id": 1,
  "new_mpn": "TPS7A0533PDBVR"
}
```

**Output Payload:**
```json
{
  "policy_gate": "ALLOWED",
  "eco_bundle": {
    "run_id": "run-d5f30723",
    "candidate_mpn": "TPS7A0533PDBVR",
    "tier": "TIER_1",
    "worktree_path": "D:\\hackathon\\agentware\\.pinproof_worktrees\\eco-run-d5f30723",
    "netlist_equal": true,
    "new_erc_errors": 0,
    "new_drc_errors": 0,
    "git_diff_path": "D:\\hackathon\\agentware\\eco_bundles\\run-d5f30723\\git_diff.patch",
    "bom_diff_path": "D:\\hackathon\\agentware\\eco_bundles\\run-d5f30723\\bom_diff.patch",
    "dossier_path": "D:\\hackathon\\agentware\\eco_bundles\\run-d5f30723\\dossier.md",
    "status": "PENDING_APPROVAL"
  },
  "terminal_status": "PENDING_APPROVAL"
}
```
