"""Integration tests for frozen contracts, YAML loading, and SHA-256 project baseline."""

from __future__ import annotations

from pathlib import Path

from pinproof.app import compute_project_sha256_map, load_board_constraints
from pinproof.contracts import BoardConstraints, VerificationKernel
from pinproof.verifier.z3_kernel import Z3LdoVerifier


def test_z3_verifier_satisfies_protocol() -> None:
    verifier = Z3LdoVerifier()
    assert isinstance(verifier, VerificationKernel)


def test_board_constraints_yaml_roundtrip(tmp_path: Path) -> None:
    yaml_file = tmp_path / "board_constraints.yaml"
    yaml_file.write_text(
        """
board_id: "sensor-node-rev2"
target_ref: "U3"
target_mpn: "TLV70033DDCR"
vin_v: { min: 4.75, nom: 5.0, max: 5.25, surge_max: 6.0 }
vout_v: { nom: 3.3, min_allowed: 3.20, max_allowed: 3.40 }
iout_a: { min: 0.005, cont_max: 0.150, peak_max: 0.180 }
ambient_temp_c: { min: -10.0, max: 55.0 }
tj_max_allowed_c: 125.0
cout:
  mpn: "CL10A106KP8NNNC"
  effective_uf: 4.7
  esr_ohm: { min: 0.005, max: 0.050 }
thermal_assumptions:
  rtheta_ja_c_per_w: 180.0
  board_layout_verified: false
""".strip(),
        encoding="utf-8",
    )
    loaded = load_board_constraints(yaml_file)
    assert isinstance(loaded, BoardConstraints)
    assert loaded.target_ref == "U3"
    assert loaded.cout.effective_uf == 4.7


def test_compute_project_sha256_map(tmp_path: Path) -> None:
    (tmp_path / "sensor.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
    (tmp_path / "sensor.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")
    hashes = compute_project_sha256_map(tmp_path)
    assert set(hashes.keys()) == {"sensor.kicad_sch", "sensor.kicad_pcb"}
    assert all(len(v) == 64 for v in hashes.values())
