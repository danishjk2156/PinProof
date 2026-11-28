"""Unit tests for Person 3: KiCad 10 CLI wrapper, context extractor, lossless S-expression patcher, and ECO stager."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from pinproof.contracts import (
    CandidateSpec,
    KiCadContext,
    KiCadStager,
    PolicyDecision,
    PolicyGate,
    RuleCheckResult,
    Tier,
    Verdict,
    VerificationResult,
    Z3Status,
)
from pinproof.kicad import (
    ALLOWLISTED_METADATA_FIELDS,
    DefaultTier1PolicyGate,
    DisallowedFieldPatchError,
    KiCadCliNotFoundError,
    KiCadCliRunner,
    KiCadContextExtractor,
    KiCadEcoStager,
    KiCadProcessKilledError,
    SymbolNotFoundError,
    compare_canonical_netlists,
    compute_project_sha256_map,
    derive_offline_netlist_and_bom,
    diff_new_error_violations,
    extract_drc_violations,
    extract_erc_violations,
    parse_sexpr,
    patch_schematic_metadata,
    run_isolated_subprocess,
    verify_project_sha256_unchanged,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PROJECT_DIR = REPO_ROOT / "fixtures" / "kicad_project"


class FakeKillSwitch:
    """In-memory KillSwitchSupervisor test double recording registered PIDs."""

    def __init__(self) -> None:
        self.registered_pids: list[tuple[str, int]] = []
        self._killed_runs: dict[str, str] = {}

    def register_pid(self, run_id: str, pid: int) -> None:
        self.registered_pids.append((run_id, pid))

    def is_killed(self, run_id: str) -> bool:
        return run_id in self._killed_runs

    def trigger_kill(self, run_id: str, reason: str) -> None:
        self._killed_runs[run_id] = reason


class RecordingPolicyGate:
    """PolicyGate wrapper recording every authorized/denied action."""

    def __init__(
        self,
        *,
        deny_actions: set[str] | None = None,
        inner: PolicyGate | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.deny_actions = deny_actions or set()
        self.inner = inner or DefaultTier1PolicyGate()

    def authorize(self, action: str, context: dict[str, Any]) -> PolicyDecision:
        self.calls.append((action, dict(context)))
        if action in self.deny_actions:
            return PolicyDecision(
                allowed=False,
                action=action,
                reason=f"Explicitly denied '{action}' in test policy gate.",
                rule_id="TEST_DENY",
            )
        return self.inner.authorize(action, context)


def _create_fake_kicad_cli(
    tmp_path: Path,
    *,
    post_erc_error: bool = False,
    post_drc_error: bool = False,
    mutate_post_netlist: bool = False,
    sleep_seconds: float = 0.0,
) -> Path:
    """Create a real executable Python script mimicking KiCad 10 `kicad-cli` behavior.

    Using a real executable script exercises actual `subprocess.Popen(..., start_new_session=True)`,
    real POSIX process group creation (`pgid == pid`), Kill Switch `os.killpg` termination, and
    real CLI argument handling.
    """
    src_root = str(REPO_ROOT / "src")
    script = tmp_path / "fake-kicad-cli"
    script.write_text(
        f"""#!{sys.executable}
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, {src_root!r})
from pinproof.kicad.context import derive_offline_netlist_and_bom

args = sys.argv[1:]
if {sleep_seconds!r} > 0:
    time.sleep({sleep_seconds!r})

if args == ["--version"]:
    print("10.0.0-test")
    sys.exit(0)

out_idx = args.index("-o") + 1
output_path = Path(args[out_idx])
input_path = Path(args[-1])
is_worktree = "eco-" in str(input_path)

if args[:3] == ["sch", "export", "netlist"]:
    net_text, _ = derive_offline_netlist_and_bom(input_path)
    if {mutate_post_netlist!r} and is_worktree:
        net_text = net_text.replace('(pin "5")', '(pin "4")', 1)
    output_path.write_text(net_text, encoding="utf-8")
    sys.exit(0)

if args[:3] == ["sch", "export", "bom"]:
    _, bom_text = derive_offline_netlist_and_bom(input_path)
    output_path.write_text(bom_text, encoding="utf-8")
    sys.exit(0)

if args[:2] == ["sch", "erc"]:
    violations = []
    if {post_erc_error!r} and is_worktree:
        violations.append({{
            "type": "pin_not_connected",
            "severity": "error",
            "description": "Injected post-ECO ERC error on U1",
            "excluded": False,
        }})
    report = {{
        "$schema": "https://schemas.kicad.org/erc.v1.json",
        "kicad_version": "10.0.0",
        "source": input_path.name,
        "sheets": [{{"path": "/", "violations": violations}}],
    }}
    output_path.write_text(json.dumps(report), encoding="utf-8")
    sys.exit(5 if violations else 0)

if args[:2] == ["pcb", "drc"]:
    assert "--schematic-parity" in args, "DRC must include --schematic-parity"
    parity = []
    if {post_drc_error!r} and is_worktree:
        parity.append({{
            "type": "footprint_mismatch",
            "severity": "error",
            "description": "Injected schematic-parity DRC error on U1",
            "excluded": False,
        }})
    report = {{
        "$schema": "https://schemas.kicad.org/drc.v1.json",
        "kicad_version": "10.0.0",
        "source": input_path.name,
        "violations": [],
        "unconnected_items": [],
        "schematic_parity": parity,
    }}
    output_path.write_text(json.dumps(report), encoding="utf-8")
    sys.exit(5 if parity else 0)

print(f"Unsupported fake-kicad-cli args: {{args}}", file=sys.stderr)
sys.exit(2)
""",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if os.name == "nt":
        py_script = script.with_suffix(".py")
        script.rename(py_script)
        cmd_wrapper = tmp_path / "fake-kicad-cli.cmd"
        cmd_wrapper.write_text(
            f'@echo off\r\n"{sys.executable}" "{py_script}" %*\r\n',
            encoding="utf-8",
        )
        return cmd_wrapper
    return script


def _init_temp_git_repo_with_fixture(tmp_path: Path) -> tuple[Path, Path]:
    """Create a real temporary Git repository containing a copy of `fixtures/kicad_project/`."""
    repo_dir = tmp_path / "repo"
    proj_dir = repo_dir / "fixtures" / "kicad_project"
    shutil.copytree(FIXTURE_PROJECT_DIR, proj_dir)

    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test User",
            "-c",
            "user.email=test@local.invalid",
            "commit",
            "-m",
            "chore: initial KiCad 10 fixture",
        ],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    return repo_dir, proj_dir


def test_protocols_and_real_kicad10_fixture_validity() -> None:
    stager = KiCadEcoStager()
    assert isinstance(stager, KiCadStager)
    assert isinstance(DefaultTier1PolicyGate(), PolicyGate)

    assert (FIXTURE_PROJECT_DIR / "sensor_node.kicad_pro").is_file()
    assert (FIXTURE_PROJECT_DIR / "sensor_node.kicad_sch").is_file()
    assert (FIXTURE_PROJECT_DIR / "sensor_node.kicad_pcb").is_file()

    # Validate .kicad_pro JSON and .kicad_sch / .kicad_pcb S-expressions parse cleanly
    pro_data = json.loads((FIXTURE_PROJECT_DIR / "sensor_node.kicad_pro").read_text(encoding="utf-8"))
    assert pro_data["meta"]["filename"] == "sensor_node.kicad_pro"

    sch_roots = parse_sexpr((FIXTURE_PROJECT_DIR / "sensor_node.kicad_sch").read_text(encoding="utf-8"))
    assert len(sch_roots) == 1 and sch_roots[0].tag == "kicad_sch"

    pcb_roots = parse_sexpr((FIXTURE_PROJECT_DIR / "sensor_node.kicad_pcb").read_text(encoding="utf-8"))
    assert len(pcb_roots) == 1 and pcb_roots[0].tag == "kicad_pcb"


def test_context_extraction_via_isolated_kicad_cli_and_readonly_hashes(tmp_path: Path) -> None:
    fake_cli = _create_fake_kicad_cli(tmp_path)
    registered: list[tuple[int, int]] = []
    kill_switch = FakeKillSwitch()

    runner = KiCadCliRunner(
        kicad_cli_bin=str(fake_cli),
        register_process=lambda pid, pgid: registered.append((pid, pgid)),
        kill_switch=kill_switch,
    )
    extractor = KiCadContextExtractor(runner)

    pre_hashes = compute_project_sha256_map(FIXTURE_PROJECT_DIR)
    ctx = extractor.extract(
        FIXTURE_PROJECT_DIR,
        "U1",
        output_dir=tmp_path / "ctx_out",
        run_id="run-ctx-01",
    )

    assert isinstance(ctx, KiCadContext)
    assert ctx.target_ref == "U1"
    assert ctx.target_mpn == "TLV70033DDCR"
    assert ctx.package_code == "SOT-23-5 (DBV)"
    assert ctx.footprint == "Package_TO_SOT_SMD:SOT-23-5"
    assert ctx.pin_map == {"1": "IN", "2": "GND", "3": "EN", "4": "NC", "5": "OUT"}
    assert ctx.connected_nets == {"1": "VIN", "2": "GND", "3": "VIN", "4": "NC", "5": "VOUT"}

    caps_by_ref = {cap.ref: cap for cap in ctx.adjacent_caps}
    assert set(caps_by_ref.keys()) == {"C1", "C2"}
    assert caps_by_ref["C1"].value == "1uF"
    assert caps_by_ref["C1"].mpn == "CL10A105KA8NNNC"
    assert caps_by_ref["C1"].net == "VIN"
    assert caps_by_ref["C2"].value == "4.7uF"
    assert caps_by_ref["C2"].mpn == "CL10A106KP8NNNC"
    assert caps_by_ref["C2"].net == "VOUT"

    # Baseline ERC/DRC/netlist artifacts written outside project_dir
    assert Path(ctx.baseline_erc_path).is_file()
    assert Path(ctx.baseline_drc_path).is_file()
    assert Path(ctx.baseline_netlist_path).is_file()
    assert not Path(ctx.baseline_erc_path).is_relative_to(FIXTURE_PROJECT_DIR)

    # Every subprocess ran in an isolated session (pgid == pid != parent pgrp) & registered
    assert len(registered) == 4  # netlist, bom, erc, drc
    parent_pgrp = os.getpgrp() if hasattr(os, "getpgrp") else os.getpid()
    for pid, pgid in registered:
        assert pid > 0
        assert pgid == pid
        assert pgid != parent_pgrp
    assert len(kill_switch.registered_pids) == 4

    # Original project files remain 100% byte-identical
    unchanged, post_hashes = verify_project_sha256_unchanged(FIXTURE_PROJECT_DIR, pre_hashes)
    assert unchanged is True
    assert post_hashes == ctx.original_sha256_map


def test_context_offline_fallback_and_missing_cli_error(tmp_path: Path) -> None:
    missing_runner = KiCadCliRunner(kicad_cli_bin="definitely-nonexistent-kicad-cli-bin")
    assert missing_runner.is_available() is False

    strict_extractor = KiCadContextExtractor(missing_runner, allow_offline_fallback=False)
    with pytest.raises(KiCadCliNotFoundError):
        strict_extractor.extract(FIXTURE_PROJECT_DIR, "U1", output_dir=tmp_path / "strict")

    offline_extractor = KiCadContextExtractor(missing_runner, allow_offline_fallback=True)
    ctx = offline_extractor.extract(FIXTURE_PROJECT_DIR, "U1", output_dir=tmp_path / "offline")
    assert ctx.target_mpn == "TLV70033DDCR"
    assert ctx.connected_nets == {"1": "VIN", "2": "GND", "3": "VIN", "4": "NC", "5": "VOUT"}


def test_kill_switch_terminates_running_isolated_subprocess(tmp_path: Path) -> None:
    slow_cli = _create_fake_kicad_cli(tmp_path, sleep_seconds=30.0)
    kill_switch = FakeKillSwitch()
    registered: list[tuple[int, int]] = []

    def _trigger_after_delay() -> None:
        time.sleep(0.25)
        kill_switch.trigger_kill("run-kill-proc", "Emergency operator stop")

    killer = threading.Thread(target=_trigger_after_delay, daemon=True)
    killer.start()

    start = time.monotonic()
    with pytest.raises(KiCadProcessKilledError):
        run_isolated_subprocess(
            [str(slow_cli), "--version"],
            timeout_s=15.0,
            register_process=lambda pid, pgid: registered.append((pid, pgid)),
            kill_switch=kill_switch,
            run_id="run-kill-proc",
            poll_interval_s=0.05,
        )
    elapsed = time.monotonic() - start
    killer.join(timeout=2.0)

    assert elapsed < 5.0
    assert len(registered) == 1
    assert len(kill_switch.registered_pids) == 1


def test_patch_lossless_metadata_only_preserves_everything_byte_for_byte() -> None:
    original_text = (FIXTURE_PROJECT_DIR / "sensor_node.kicad_sch").read_text(encoding="utf-8")
    updates = {
        "Value": "TPS7A0533PDBVR",
        "MPN": "TPS7A0533PDBVR",
        "Datasheet": "https://www.ti.com/lit/ds/symlink/tps7a05.pdf",
        "Description": "200mA Ultra-Low-Iq LDO Regulator, 3.3V Fixed Output, SOT-23-5",
    }

    result = patch_schematic_metadata(original_text, "U1", updates, filename="sensor_node.kicad_sch")

    assert result.target_ref == "U1"
    assert result.original_sha256 != result.patched_sha256
    assert set(result.changed_fields.keys()) == set(updates.keys())
    # Exactly 4 properties changed in place -> 4 removed lines + 4 added lines = 8 diff lines
    assert result.lines_changed == 8

    # Confirm lib_symbols, wires, C1, C2, UUIDs, and Footprint remain 100% untouched
    assert '(property "Footprint" "Package_TO_SOT_SMD:SOT-23-5"' in result.patched_text
    assert '(property "Package" "SOT-23-5 (DBV)"' in result.patched_text
    assert '(uuid "a1b2c3d4-0010-4000-8000-000000000001")' in result.patched_text
    assert '(property "MPN" "CL10A105KA8NNNC"' in result.patched_text
    assert '(property "MPN" "CL10A106KP8NNNC"' in result.patched_text
    assert '(symbol "Regulator_Linear:TLV70033_SOT23-5"' in result.patched_text


def test_patch_inserts_missing_allowlisted_field_and_rejects_disallowed_fields() -> None:
    original_text = (FIXTURE_PROJECT_DIR / "sensor_node.kicad_sch").read_text(encoding="utf-8")

    # Reject every disallowed field
    for forbidden in ("Reference", "Footprint", "Package", "lib_id", "uuid", "at"):
        assert forbidden not in ALLOWLISTED_METADATA_FIELDS
        with pytest.raises(DisallowedFieldPatchError):
            patch_schematic_metadata(original_text, "U1", {forbidden: "MUTATED"})

    # Reject missing symbol reference
    with pytest.raises(SymbolNotFoundError):
        patch_schematic_metadata(original_text, "U99", {"Value": "TPS7A0533PDBVR"})

    # Removing Manufacturer from U1 and patching it back should cleanly insert the property
    stripped = original_text.replace(
        '\t\t(property "Manufacturer" "Texas Instruments"\n'
        "\t\t\t(at 101.6 81.28 0)\n"
        "\t\t\t(effects\n"
        "\t\t\t\t(font\n"
        "\t\t\t\t\t(size 1.27 1.27)\n"
        "\t\t\t\t)\n"
        "\t\t\t\t(hide yes)\n"
        "\t\t\t)\n"
        "\t\t)\n",
        "",
        1,
    )
    res = patch_schematic_metadata(stripped, "U1", {"Manufacturer": "Texas Instruments"})
    assert res.changed_fields == {"Manufacturer": (None, "Texas Instruments")}
    assert '(property "Manufacturer" "Texas Instruments"' in res.patched_text


def test_canonical_netlist_comparison_detects_connectivity_and_footprint_drift(tmp_path: Path) -> None:
    sch_path = FIXTURE_PROJECT_DIR / "sensor_node.kicad_sch"
    base_net, _ = derive_offline_netlist_and_bom(sch_path)

    # Metadata-only patch -> 100% canonical netlist equality
    patched_sch = tmp_path / "patched.kicad_sch"
    patch_res = patch_schematic_metadata(
        sch_path.read_text(encoding="utf-8"),
        "U1",
        {"Value": "TPS7A0533PDBVR", "MPN": "TPS7A0533PDBVR"},
    )
    patched_sch.write_text(patch_res.patched_text, encoding="utf-8")
    post_net, _ = derive_offline_netlist_and_bom(patched_sch)
    diff_ok = compare_canonical_netlists(base_net, post_net, target_ref="U1")
    assert diff_ok.equal is True

    # Footprint drift -> MUST fail
    bad_fp_net = post_net.replace("Package_TO_SOT_SMD:SOT-23-5", "Package_TO_SOT_SMD:SOT-23-6")
    diff_fp = compare_canonical_netlists(base_net, bad_fp_net, target_ref="U1")
    assert diff_fp.equal is False
    assert "U1" in diff_fp.footprint_changes

    # Connectivity drift -> MUST fail
    bad_conn_net = post_net.replace('(pin "5")', '(pin "4")', 1)
    diff_conn = compare_canonical_netlists(base_net, bad_conn_net, target_ref="U1")
    assert diff_conn.equal is False
    assert "VOUT" in diff_conn.net_changes

    # Non-target component mutation -> MUST fail
    bad_c1_net = post_net.replace('(value "1uF")', '(value "10uF")', 1)
    diff_c1 = compare_canonical_netlists(base_net, bad_c1_net, target_ref="U1")
    assert diff_c1.equal is False
    assert "C1" in diff_c1.non_target_changes


def test_erc_and_drc_new_error_delta_ignores_exclusions_and_warnings() -> None:
    baseline_erc = {
        "sheets": [
            {
                "path": "/",
                "violations": [
                    {"type": "lib_symbol_issues", "severity": "warning", "description": "warn", "excluded": False},
                    {"type": "existing_err", "severity": "error", "description": "known", "excluded": False},
                ],
            }
        ]
    }
    post_erc_clean = {
        "sheets": [
            {
                "path": "/",
                "violations": [
                    {"type": "lib_symbol_issues", "severity": "warning", "description": "warn", "excluded": False},
                    {"type": "existing_err", "severity": "error", "description": "known", "excluded": False},
                    {"type": "ignored_err", "severity": "error", "description": "excl", "excluded": True},
                ],
            }
        ]
    }
    post_erc_new_err = {
        "sheets": [
            {
                "path": "/",
                "violations": [
                    {"type": "existing_err", "severity": "error", "description": "known", "excluded": False},
                    {"type": "pin_not_connected", "severity": "error", "description": "new!", "excluded": False},
                ],
            }
        ]
    }
    assert (
        len(diff_new_error_violations(extract_erc_violations(baseline_erc), extract_erc_violations(post_erc_clean)))
        == 0
    )
    assert (
        len(diff_new_error_violations(extract_erc_violations(baseline_erc), extract_erc_violations(post_erc_new_err)))
        == 1
    )

    base_drc = {"violations": [], "unconnected_items": [], "schematic_parity": []}
    post_drc = {
        "violations": [],
        "unconnected_items": [],
        "schematic_parity": [
            {"type": "extra_footprint", "severity": "error", "description": "parity", "excluded": False}
        ],
    }
    assert len(diff_new_error_violations(extract_drc_violations(base_drc), extract_drc_violations(post_drc))) == 1


def test_tier1_eco_staging_isolated_worktree_pending_approval(
    tmp_path: Path,
    mock_passing_candidate: CandidateSpec,
    mock_verification_pass: VerificationResult,
) -> None:
    repo_dir, proj_dir = _init_temp_git_repo_with_fixture(tmp_path)
    fake_cli = _create_fake_kicad_cli(tmp_path)
    policy = RecordingPolicyGate()
    kill_switch = FakeKillSwitch()
    registered_procs: list[tuple[int, int]] = []

    cli_runner = KiCadCliRunner(
        kicad_cli_bin=str(fake_cli),
        register_process=lambda pid, pgid: registered_procs.append((pid, pgid)),
        kill_switch=kill_switch,
    )
    stager = KiCadEcoStager(
        cli_runner=cli_runner,
        policy_gate=policy,
        kill_switch=kill_switch,
        register_process=lambda pid, pgid: registered_procs.append((pid, pgid)),
        repo_root=repo_dir,
        worktree_root=tmp_path / "worktrees",
        bundles_root=tmp_path / "bundles",
    )

    pre_hashes = compute_project_sha256_map(proj_dir)
    ctx = stager.read_context(proj_dir, "U1")
    bundle = stager.stage_eco("run-tier1-001", ctx, mock_passing_candidate, mock_verification_pass)

    assert bundle.status == "PENDING_APPROVAL"
    assert bundle.tier == Tier.TIER_1
    assert bundle.netlist_equal is True
    assert bundle.new_erc_errors == 0
    assert bundle.new_drc_errors == 0
    assert Path(bundle.worktree_path).is_dir()
    assert Path(bundle.git_diff_path).is_file()
    assert Path(bundle.bom_diff_path).is_file()
    assert Path(bundle.dossier_path).is_file()

    # PolicyGate mediated read + stage_eco + git_worktree_create + kicad_patch_metadata
    actions = [action for action, _ in policy.calls]
    assert "kicad_read_context" in actions
    assert "stage_eco" in actions
    assert "git_worktree_create" in actions
    assert "kicad_patch_metadata" in actions

    # Both git and kicad-cli subprocesses registered with KillSwitch / process callback
    assert len(registered_procs) >= 8
    assert len(kill_switch.registered_pids) >= 5

    # Verify isolated local branch exists and main branch was NEVER touched
    wt_branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=bundle.worktree_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert wt_branch == "pinproof/eco-run-tier1-001"

    main_log_count = subprocess.run(
        ["git", "rev-list", "--count", "main"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert main_log_count == "1"

    # Diff is clean and minimal: only U1 metadata lines changed
    diff_text = Path(bundle.git_diff_path).read_text(encoding="utf-8")
    assert '-		(property "Value" "TLV70033DDCR"' in diff_text
    assert '+		(property "Value" "TPS7A0533PDBVR"' in diff_text
    assert '-		(property "MPN" "TLV70033DDCR"' in diff_text
    assert '+		(property "MPN" "TPS7A0533PDBVR"' in diff_text
    assert "Footprint" not in diff_text
    assert "wire" not in diff_text

    # Original project files remain 100% byte-identical
    unchanged, _ = verify_project_sha256_unchanged(proj_dir, pre_hashes)
    assert unchanged is True

    # Rollback cleans up the worktree and branch cleanly
    assert stager.rollback_eco("run-tier1-001", repo_root=repo_dir) is True
    assert not Path(bundle.worktree_path).exists()


@pytest.mark.parametrize(
    ("cli_kwargs", "expected_field"),
    [
        ({"post_erc_error": True}, "new_erc_errors"),
        ({"post_drc_error": True}, "new_drc_errors"),
        ({"mutate_post_netlist": True}, "netlist_equal"),
    ],
)
def test_tier1_eco_blocks_on_erc_drc_or_netlist_regression(
    tmp_path: Path,
    mock_passing_candidate: CandidateSpec,
    mock_verification_pass: VerificationResult,
    cli_kwargs: dict[str, bool],
    expected_field: str,
) -> None:
    repo_dir, proj_dir = _init_temp_git_repo_with_fixture(tmp_path)
    fake_cli = _create_fake_kicad_cli(tmp_path, **cli_kwargs)
    stager = KiCadEcoStager(
        cli_runner=KiCadCliRunner(kicad_cli_bin=str(fake_cli)),
        repo_root=repo_dir,
        worktree_root=tmp_path / "worktrees",
        bundles_root=tmp_path / "bundles",
    )

    pre_hashes = compute_project_sha256_map(proj_dir)
    ctx = stager.read_context(proj_dir, "U1")
    bundle = stager.stage_eco(f"run-block-{expected_field}", ctx, mock_passing_candidate, mock_verification_pass)

    assert bundle.status == "BLOCKED"
    assert bundle.worktree_path == ""
    if expected_field == "netlist_equal":
        assert bundle.netlist_equal is False
    else:
        assert getattr(bundle, expected_field) == 1

    # Original project files remain 100% byte-identical
    unchanged, _ = verify_project_sha256_unchanged(proj_dir, pre_hashes)
    assert unchanged is True


def test_tier2_and_rejected_candidates_never_patch_and_emit_redline_dossier(
    tmp_path: Path,
    mock_trap_candidate: CandidateSpec,
    mock_verification_reject: VerificationResult,
    mock_passing_candidate: CandidateSpec,
    mock_verification_pass: VerificationResult,
) -> None:
    repo_dir, proj_dir = _init_temp_git_repo_with_fixture(tmp_path)
    fake_cli = _create_fake_kicad_cli(tmp_path)
    wt_root = tmp_path / "worktrees"
    bundles_root = tmp_path / "bundles"

    stager = KiCadEcoStager(
        cli_runner=KiCadCliRunner(kicad_cli_bin=str(fake_cli)),
        repo_root=repo_dir,
        worktree_root=wt_root,
        bundles_root=bundles_root,
    )

    pre_hashes = compute_project_sha256_map(proj_dir)
    ctx = stager.read_context(proj_dir, "U1")

    # Case 1: REJECT verdict -> Tier 2 redline dossier, NO worktree, NO KiCad edits
    reject_bundle = stager.stage_eco("run-reject-001", ctx, mock_trap_candidate, mock_verification_reject)
    assert reject_bundle.status == "TIER_2_REDLINE"
    assert reject_bundle.worktree_path == ""
    assert Path(reject_bundle.dossier_path).is_file()
    dossier_json = json.loads((bundles_root / "run-reject-001" / "dossier.json").read_text(encoding="utf-8"))
    assert dossier_json["kicad_files_modified"] is False
    assert dossier_json["original_sha256_verified"] is True
    assert dossier_json["verification"]["verdict"] == "REJECT"
    assert not wt_root.exists() or list(wt_root.iterdir()) == []

    # Case 2: Defense-in-depth physical pinout mismatch even with BOUNDED_PASS + TIER_1
    remapped_candidate = mock_passing_candidate.model_copy(deep=True)
    remapped_candidate.pin_map = {"1": "GND", "2": "IN", "3": "EN", "4": "NC", "5": "OUT"}
    mismatch_bundle = stager.stage_eco("run-pin-mismatch", ctx, remapped_candidate, mock_verification_pass)
    assert mismatch_bundle.status == "TIER_2_REDLINE"
    assert mismatch_bundle.tier == Tier.TIER_2
    assert mismatch_bundle.worktree_path == ""
    mismatch_json = json.loads((bundles_root / "run-pin-mismatch" / "dossier.json").read_text(encoding="utf-8"))
    assert any("Pin map mismatch" in reason for reason in mismatch_json["extra_reasons"])

    # Case 3: HUMAN_REVIEW + TIER_2 verdict
    human_review = VerificationResult(
        candidate_mpn=mock_passing_candidate.mpn,
        verdict=Verdict.HUMAN_REVIEW,
        tier=Tier.TIER_2,
        phase1_domain_sat=True,
        rules=[
            RuleCheckResult(
                rule_id="THERMAL_SCREEN",
                status=Verdict.HUMAN_REVIEW,
                z3_result=Z3Status.SKIPPED,
                message="Board thermal layout unverified.",
            )
        ],
        summary="Escalated to human thermal review.",
    )
    hr_bundle = stager.stage_eco("run-hr-001", ctx, mock_passing_candidate, human_review)
    assert hr_bundle.status == "TIER_2_REDLINE"
    assert hr_bundle.worktree_path == ""

    unchanged, _ = verify_project_sha256_unchanged(proj_dir, pre_hashes)
    assert unchanged is True


def test_policy_gate_denial_and_active_kill_switch_block_staging(
    tmp_path: Path,
    mock_passing_candidate: CandidateSpec,
    mock_verification_pass: VerificationResult,
) -> None:
    repo_dir, proj_dir = _init_temp_git_repo_with_fixture(tmp_path)
    fake_cli = _create_fake_kicad_cli(tmp_path)
    pre_hashes = compute_project_sha256_map(proj_dir)

    # PolicyGate denies kicad_patch_metadata -> rolls back worktree & returns BLOCKED
    denying_gate = RecordingPolicyGate(deny_actions={"kicad_patch_metadata"})
    stager = KiCadEcoStager(
        cli_runner=KiCadCliRunner(kicad_cli_bin=str(fake_cli)),
        policy_gate=denying_gate,
        repo_root=repo_dir,
        worktree_root=tmp_path / "worktrees",
        bundles_root=tmp_path / "bundles",
    )
    ctx = stager.read_context(proj_dir, "U1")
    blocked = stager.stage_eco("run-policy-deny", ctx, mock_passing_candidate, mock_verification_pass)
    assert blocked.status == "BLOCKED"
    assert blocked.worktree_path == ""
    assert not (tmp_path / "worktrees" / "eco-run-policy-deny").exists()

    # Pre-triggered Kill Switch -> immediately returns ROLLED_BACK
    kill_switch = FakeKillSwitch()
    kill_switch.trigger_kill("run-killed-001", "Pre-stage halt")
    killed_stager = KiCadEcoStager(
        cli_runner=KiCadCliRunner(kicad_cli_bin=str(fake_cli)),
        kill_switch=kill_switch,
        repo_root=repo_dir,
        worktree_root=tmp_path / "worktrees",
        bundles_root=tmp_path / "bundles",
    )
    rolled_back = killed_stager.stage_eco("run-killed-001", ctx, mock_passing_candidate, mock_verification_pass)
    assert rolled_back.status == "ROLLED_BACK"
    assert rolled_back.worktree_path == ""

    unchanged, _ = verify_project_sha256_unchanged(proj_dir, pre_hashes)
    assert unchanged is True
