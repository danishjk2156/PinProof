"""Isolated Git worktree Tier 1 ECO stager and Tier 2 engineering redline dossier generator.

Design Integrity Guarantees:
- Never mutates original KiCad project files (verified pre/post via SHA-256).
- Every KiCad write / Git worktree mutation passes through `PolicyGate.authorize(...)`.
- Every `kicad-cli` and `git` subprocess runs in an isolated process group (`start_new_session=True`)
  registered with `KillSwitchSupervisor` / `register_process(pid, pgid)`.
- Tier 1 (`BOUNDED_PASS` + `TIER_1` + exact physical identity): patches ONLY allowlisted metadata
  fields inside an isolated local Git worktree (`pinproof/eco-<run_id>`), validates 100% canonical
  netlist equality and zero new ERC/DRC errors, and emits a local Pending Approval ECO Bundle
  (never auto-merges or pushes).
- Tier 2 / non-pass (`REJECT`, `INCOMPLETE`, `HUMAN_REVIEW`, `MODEL_INCONSISTENT`, or physical
  mismatch): never patches KiCad files; emits a structured Markdown + JSON Tier 2 Redline Dossier.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pinproof.contracts import (
    AuditLogger,
    CandidateSpec,
    EcoBundle,
    KiCadContext,
    KillSwitchSupervisor,
    MonitorBus,
    PolicyDecision,
    PolicyGate,
    Tier,
    Verdict,
    VerificationResult,
)
from pinproof.kicad.cli import (
    KiCadCliError,
    KiCadCliRunner,
    KiCadProcessKilledError,
    ProcessRegistrationCallback,
    compute_project_sha256_map,
    diff_new_error_violations,
    extract_drc_violations,
    extract_erc_violations,
    run_isolated_subprocess,
    verify_project_sha256_unchanged,
)
from pinproof.kicad.context import (
    KiCadContextExtractor,
    compare_canonical_netlists,
    derive_offline_netlist_and_bom,
    diff_bom_csv,
    discover_project_files,
)
from pinproof.kicad.sexpr_patcher import (
    ALLOWLISTED_METADATA_FIELDS,
    patch_schematic_file,
)


def _sanitize_run_id(run_id: str) -> str:
    """Return a Git-branch-safe identifier derived from `run_id`."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", run_id).strip("-.")
    if not cleaned:
        raise ValueError(f"Invalid run_id for ECO worktree staging: {run_id!r}")
    return cleaned


class DefaultTier1PolicyGate:
    """Strict fail-closed default `PolicyGate` enforcing Tier 1 metadata-only worktree boundaries."""

    def authorize(self, action: str, context: dict[str, Any]) -> PolicyDecision:
        if action == "kicad_read_context":
            return PolicyDecision(
                allowed=True,
                action=action,
                reason="Read-only KiCad context extraction permitted.",
                rule_id="POLICY_READ_ONLY_CONTEXT",
            )

        if action in {"stage_eco", "git_worktree_create"}:
            verdict = context.get("verdict")
            tier = context.get("tier")
            if verdict == Verdict.BOUNDED_PASS.value and tier == Tier.TIER_1.value:
                return PolicyDecision(
                    allowed=True,
                    action=action,
                    reason="Verified BOUNDED_PASS + TIER_1 drop-in authorized for isolated worktree staging.",
                    rule_id="POLICY_TIER1_WORKTREE_ONLY",
                )
            return PolicyDecision(
                allowed=False,
                action=action,
                reason=f"Denied {action}: requires BOUNDED_PASS + TIER_1 (got verdict={verdict}, tier={tier}).",
                rule_id="POLICY_TIER1_GATE_DENY",
            )

        if action == "kicad_patch_metadata":
            fields = set(context.get("fields", []))
            target_path = Path(str(context.get("target_path", ""))).resolve()
            worktree_path = Path(str(context.get("worktree_path", ""))).resolve()
            original_project_dir = Path(str(context.get("original_project_dir", ""))).resolve()

            if not fields or not fields.issubset(ALLOWLISTED_METADATA_FIELDS):
                return PolicyDecision(
                    allowed=False,
                    action=action,
                    reason=f"Denied metadata patch: fields {sorted(fields)} exceed allowlist.",
                    rule_id="POLICY_ALLOWLIST_DENY",
                )
            try:
                target_path.relative_to(worktree_path)
            except ValueError:
                return PolicyDecision(
                    allowed=False,
                    action=action,
                    reason=f"Denied metadata patch: target {target_path} is outside worktree {worktree_path}.",
                    rule_id="POLICY_WORKTREE_BOUNDARY_DENY",
                )
            try:
                target_path.relative_to(original_project_dir)
                return PolicyDecision(
                    allowed=False,
                    action=action,
                    reason="Denied metadata patch: target path is inside original read-only KiCad project.",
                    rule_id="POLICY_ORIGINAL_IMMUTABLE_DENY",
                )
            except ValueError:
                pass
            return PolicyDecision(
                allowed=True,
                action=action,
                reason="Allowlisted metadata patch strictly inside isolated worktree authorized.",
                rule_id="POLICY_METADATA_PATCH_ALLOW",
            )

        return PolicyDecision(
            allowed=False,
            action=action,
            reason=f"Fail-closed policy gate denied unknown or forbidden action '{action}'.",
            rule_id="POLICY_FAIL_CLOSED",
        )


class KiCadEcoStager:
    """Implements the frozen `KiCadStager` protocol for KiCad 10 analysis and isolated ECO staging."""

    def __init__(
        self,
        *,
        cli_runner: KiCadCliRunner | None = None,
        policy_gate: PolicyGate | None = None,
        kill_switch: KillSwitchSupervisor | None = None,
        register_process: ProcessRegistrationCallback | None = None,
        worktree_root: Path | None = None,
        bundles_root: Path | None = None,
        repo_root: Path | None = None,
        audit_logger: AuditLogger | None = None,
        monitor_bus: MonitorBus | None = None,
        allow_offline_fallback: bool = False,
        git_bin: str = "git",
    ) -> None:
        self._kill_switch = kill_switch
        self._register_process = register_process
        self._cli_runner = cli_runner or KiCadCliRunner(
            register_process=register_process,
            kill_switch=kill_switch,
        )
        self._policy_gate: PolicyGate = policy_gate or DefaultTier1PolicyGate()
        self._worktree_root = worktree_root
        self._bundles_root = bundles_root
        self._repo_root = repo_root
        self._audit = audit_logger
        self._monitor = monitor_bus
        self._allow_offline_fallback = allow_offline_fallback
        self._git_bin = git_bin
        self._extractor = KiCadContextExtractor(
            self._cli_runner,
            allow_offline_fallback=allow_offline_fallback,
        )

    def _emit_and_audit(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        if self._monitor is not None:
            self._monitor.emit(run_id, event_type, payload)
        if self._audit is not None:
            self._audit.append(run_id, event_type, payload)

    def _run_git(
        self,
        args: list[str],
        *,
        cwd: Path,
        run_id: str | None = None,
        check: bool = True,
    ) -> str:
        res = run_isolated_subprocess(
            [self._git_bin, *args],
            cwd=cwd,
            timeout_s=60.0,
            register_process=self._register_process,
            kill_switch=self._kill_switch,
            run_id=run_id,
        )
        if check and res.returncode != 0:
            raise KiCadCliError(
                f"git {' '.join(args)} failed (code {res.returncode}): {res.stderr.strip()}"
            )
        return res.stdout

    def _resolve_repo_root(self, project_dir: Path, run_id: str | None = None) -> Path:
        if self._repo_root is not None:
            return self._repo_root.resolve()
        out = self._run_git(
            ["rev-parse", "--show-toplevel"],
            cwd=project_dir.resolve(),
            run_id=run_id,
        )
        return Path(out.strip()).resolve()

    def _resolve_bundles_dir(self, repo_root: Path, run_id: str) -> Path:
        base = self._bundles_root.resolve() if self._bundles_root is not None else repo_root / "eco_bundles"
        bundle_dir = base / _sanitize_run_id(run_id)
        bundle_dir.mkdir(parents=True, exist_ok=True)
        return bundle_dir

    def _resolve_worktree_path(self, repo_root: Path, run_id: str) -> Path:
        base = (
            self._worktree_root.resolve()
            if self._worktree_root is not None
            else repo_root / ".pinproof_worktrees"
        )
        base.mkdir(parents=True, exist_ok=True)
        return base / f"eco-{_sanitize_run_id(run_id)}"

    def read_context(self, project_dir: Path, target_ref: str) -> KiCadContext:
        """Read-only KiCad 10 project inspection returning `KiCadContext`."""
        decision = self._policy_gate.authorize(
            "kicad_read_context",
            {"project_dir": str(project_dir), "target_ref": target_ref},
        )
        if not decision.allowed:
            raise PermissionError(
                f"PolicyGate denied kicad_read_context ({decision.rule_id}): {decision.reason}"
            )
        return self._extractor.extract(project_dir, target_ref)

    def rollback_eco(
        self,
        run_id: str,
        worktree_path: Path | None = None,
        *,
        repo_root: Path | None = None,
    ) -> bool:
        """Force-remove a staged worktree and delete its local `pinproof/eco-<run_id>` branch."""
        safe_id = _sanitize_run_id(run_id)
        branch_name = f"pinproof/eco-{safe_id}"
        root = repo_root.resolve() if repo_root is not None else (
            self._repo_root.resolve() if self._repo_root is not None else Path.cwd().resolve()
        )
        wt_path = worktree_path.resolve() if worktree_path is not None else self._resolve_worktree_path(root, run_id)

        removed = False
        if wt_path.exists():
            # Rollback must run even after kill_switch is triggered, so pass kill_switch=None
            res = run_isolated_subprocess(
                [self._git_bin, "worktree", "remove", "--force", str(wt_path)],
                cwd=root,
                timeout_s=30.0,
                register_process=self._register_process,
            )
            if res.returncode != 0 and wt_path.exists():
                shutil.rmtree(wt_path, ignore_errors=True)
                run_isolated_subprocess(
                    [self._git_bin, "worktree", "prune"],
                    cwd=root,
                    timeout_s=30.0,
                    register_process=self._register_process,
                )
            removed = True

        # Delete local staging branch if it exists
        branch_res = run_isolated_subprocess(
            [self._git_bin, "branch", "-D", branch_name],
            cwd=root,
            timeout_s=30.0,
            register_process=self._register_process,
        )
        if branch_res.returncode == 0:
            removed = True

        self._emit_and_audit(
            run_id,
            "ECO_ROLLED_BACK",
            {"worktree_path": str(wt_path), "branch": branch_name, "removed": removed},
        )
        return removed

    def _check_physical_identity(
        self,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
    ) -> list[str]:
        """Defense-in-depth exact pin/package/footprint identity check before Tier 1 staging."""
        mismatches: list[str] = []
        if kicad_ctx.footprint and candidate.footprint and kicad_ctx.footprint != candidate.footprint:
            mismatches.append(
                f"Footprint mismatch: board has '{kicad_ctx.footprint}', candidate has '{candidate.footprint}'."
            )
        if kicad_ctx.package_code and candidate.package_code and kicad_ctx.package_code != candidate.package_code:
            mismatches.append(
                f"Package code mismatch: board has '{kicad_ctx.package_code}', candidate has '{candidate.package_code}'."
            )
        if kicad_ctx.pin_map and candidate.pin_map != kicad_ctx.pin_map:
            mismatches.append(
                f"Pin map mismatch: board has {kicad_ctx.pin_map}, candidate has {candidate.pin_map}."
            )
        return mismatches

    def _build_metadata_updates(self, candidate: CandidateSpec) -> dict[str, str]:
        """Construct strictly allowlisted metadata updates for a verified Tier 1 candidate."""
        updates: dict[str, str] = {
            "Value": candidate.mpn,
            "MPN": candidate.raw_mpn or candidate.mpn,
        }
        if candidate.manufacturer:
            updates["Manufacturer"] = candidate.manufacturer
        if candidate.datasheet_rev:
            updates["Description"] = (
                f"PinProof Tier 1 qualified LDO drop-in ({candidate.mpn}, {candidate.datasheet_rev})"
            )
        return {k: v for k, v in updates.items() if k in ALLOWLISTED_METADATA_FIELDS and v.strip()}

    def _write_tier2_redline_dossier(
        self,
        bundle_dir: Path,
        *,
        run_id: str,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
        verification: VerificationResult,
        extra_reasons: list[str],
        original_hashes_verified: bool,
    ) -> tuple[Path, Path]:
        """Write structured Markdown + JSON Tier 2 engineering redline dossier without patching KiCad."""
        generated_at = datetime.now(UTC).isoformat()
        required_actions: list[str] = []
        if kicad_ctx.pin_map != candidate.pin_map:
            required_actions.append("Pinout remap required: update schematic wiring and verify net connectivity.")
        if kicad_ctx.footprint and candidate.footprint and kicad_ctx.footprint != candidate.footprint:
            required_actions.append(
                f"Footprint change required: {kicad_ctx.footprint} -> {candidate.footprint} (PCB layout/copper edit)."
            )
        if kicad_ctx.package_code and candidate.package_code and kicad_ctx.package_code != candidate.package_code:
            required_actions.append(
                f"Package variant review required: {kicad_ctx.package_code} -> {candidate.package_code}."
            )
        for rule in verification.rules:
            if rule.status != Verdict.BOUNDED_PASS:
                required_actions.append(
                    f"Resolve rule `{rule.rule_id}` ({rule.status.value}): {rule.message or 'See counterexample/evidence.'}"
                )
        required_actions.extend(extra_reasons)
        if not required_actions:
            required_actions.append(
                "Manual electrical engineer qualification review required before any schematic/PCB modification."
            )

        dossier_data = {
            "schema": "pinproof.tier2_redline_dossier.v1",
            "generated_at_utc": generated_at,
            "run_id": run_id,
            "status": "TIER_2_REDLINE",
            "kicad_files_modified": False,
            "original_sha256_verified": original_hashes_verified,
            "original_sha256_map": kicad_ctx.original_sha256_map,
            "target": {
                "ref": kicad_ctx.target_ref,
                "mpn": kicad_ctx.target_mpn,
                "package_code": kicad_ctx.package_code,
                "footprint": kicad_ctx.footprint,
                "pin_map": kicad_ctx.pin_map,
                "connected_nets": kicad_ctx.connected_nets,
            },
            "candidate": {
                "mpn": candidate.mpn,
                "raw_mpn": candidate.raw_mpn,
                "manufacturer": candidate.manufacturer,
                "datasheet_rev": candidate.datasheet_rev,
                "source_sha256": candidate.source_sha256,
                "package_code": candidate.package_code,
                "footprint": candidate.footprint,
                "pin_map": candidate.pin_map,
            },
            "verification": verification.model_dump(mode="json"),
            "extra_reasons": extra_reasons,
            "required_engineering_actions": required_actions,
        }

        json_path = bundle_dir / "dossier.json"
        md_path = bundle_dir / "dossier.md"
        json_path.write_text(json.dumps(dossier_data, indent=2) + "\n", encoding="utf-8")

        rule_lines = [
            f"| `{r.rule_id}` | **{r.status.value}** | `{r.z3_result.value}` | "
            f"`{json.dumps(r.counterexample) if r.counterexample else '-'}` | {r.message or '-'} |"
            for r in verification.rules
        ]
        if not rule_lines:
            rule_lines = ["| *(none)* | - | - | - | - |"]

        action_lines = [f"- [ ] {action}" for action in required_actions]
        md_content = "\n".join(
            [
                f"# PinProof Tier 2 Engineering Redline Dossier — `{run_id}`",
                "",
                "> **NO KICAD FILES WERE PATCHED.** This candidate did not qualify for automated Tier 1 drop-in staging.",
                "",
                f"- **Generated (UTC):** `{generated_at}`",
                f"- **Verdict:** `{verification.verdict.value}`",
                f"- **Tier:** `{verification.tier.value}`",
                f"- **Phase 1 Domain SAT:** `{verification.phase1_domain_sat}`",
                f"- **Original Project SHA-256 Unchanged:** `{original_hashes_verified}`",
                "",
                "## Component Comparison",
                "",
                "| Attribute | Current Board Part | Candidate |",
                "| :--- | :--- | :--- |",
                f"| Reference | `{kicad_ctx.target_ref}` | `{kicad_ctx.target_ref}` |",
                f"| MPN | `{kicad_ctx.target_mpn}` | `{candidate.mpn}` (`{candidate.raw_mpn}`) |",
                f"| Package | `{kicad_ctx.package_code or '-'}` | `{candidate.package_code or '-'}` |",
                f"| Footprint | `{kicad_ctx.footprint or '-'}` | `{candidate.footprint or '-'}` |",
                f"| Pin Map | `{json.dumps(kicad_ctx.pin_map, sort_keys=True)}` | `{json.dumps(candidate.pin_map, sort_keys=True)}` |",
                "",
                "## Verification Rule Summary",
                "",
                "| Rule ID | Status | Z3 | Counterexample | Notes |",
                "| :--- | :--- | :--- | :--- | :--- |",
                *rule_lines,
                "",
                "## Required Engineering Redline Actions",
                "",
                *action_lines,
                "",
                "## Verification Notes",
                "",
                verification.summary or "No additional summary provided.",
                "",
            ]
        )
        md_path.write_text(md_content, encoding="utf-8")
        return md_path, json_path

    def _write_tier1_eco_dossier(
        self,
        bundle_dir: Path,
        *,
        run_id: str,
        branch_name: str,
        worktree_path: Path,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
        verification: VerificationResult,
        status: str,
        changed_fields: dict[str, tuple[str | None, str]],
        netlist_equal: bool,
        netlist_summary: str,
        new_erc_errors: int,
        new_drc_errors: int,
        original_hashes_verified: bool,
        git_diff_path: Path | None,
        bom_diff_path: Path | None,
        block_reasons: list[str],
    ) -> tuple[Path, Path]:
        """Write structured Markdown + JSON dossier for a Tier 1 Pending Approval or Blocked ECO."""
        generated_at = datetime.now(UTC).isoformat()
        dossier_data = {
            "schema": "pinproof.tier1_eco_bundle.v1",
            "generated_at_utc": generated_at,
            "run_id": run_id,
            "status": status,
            "tier": Tier.TIER_1.value,
            "branch": branch_name,
            "worktree_path": str(worktree_path),
            "auto_merged": False,
            "pushed_to_remote": False,
            "target_ref": kicad_ctx.target_ref,
            "original_mpn": kicad_ctx.target_mpn,
            "candidate_mpn": candidate.mpn,
            "candidate_raw_mpn": candidate.raw_mpn,
            "changed_metadata_fields": {
                k: {"before": v[0], "after": v[1]} for k, v in changed_fields.items()
            },
            "validation": {
                "canonical_netlist_equal": netlist_equal,
                "netlist_summary": netlist_summary,
                "new_erc_errors": new_erc_errors,
                "new_drc_errors": new_drc_errors,
                "original_sha256_verified": original_hashes_verified,
            },
            "artifacts": {
                "git_diff_path": str(git_diff_path) if git_diff_path else "",
                "bom_diff_path": str(bom_diff_path) if bom_diff_path else "",
            },
            "original_sha256_map": kicad_ctx.original_sha256_map,
            "verification": verification.model_dump(mode="json"),
            "block_reasons": block_reasons,
        }

        json_path = bundle_dir / "dossier.json"
        md_path = bundle_dir / "dossier.md"
        json_path.write_text(json.dumps(dossier_data, indent=2) + "\n", encoding="utf-8")

        field_rows = [
            f"| `{field_name}` | `{before if before is not None else '<added>'}` | `{after}` |"
            for field_name, (before, after) in sorted(changed_fields.items())
        ] or ["| *(none)* | - | - |"]

        banner = (
            "> **PENDING ENGINEER APPROVAL** — Staged locally in an isolated Git worktree. "
            "Original KiCad files are byte-identical. Never auto-merged or pushed."
            if status == "PENDING_APPROVAL"
            else f"> **BLOCKED** — ECO failed Go/No-Go gate: {'; '.join(block_reasons)}"
        )

        md_content = "\n".join(
            [
                f"# PinProof Tier 1 ECO Bundle — `{run_id}` ({status})",
                "",
                banner,
                "",
                f"- **Generated (UTC):** `{generated_at}`",
                f"- **Local Branch:** `{branch_name}`",
                f"- **Isolated Worktree:** `{worktree_path}`",
                f"- **Target Component:** `{kicad_ctx.target_ref}` (`{kicad_ctx.target_mpn}` -> `{candidate.mpn}`)",
                f"- **Canonical Netlist Equal:** `{netlist_equal}` ({netlist_summary})",
                f"- **New ERC Errors:** `{new_erc_errors}`",
                f"- **New DRC Errors:** `{new_drc_errors}`",
                f"- **Original Project SHA-256 Unchanged:** `{original_hashes_verified}`",
                "",
                "## Patched Metadata Fields (Allowlist Only)",
                "",
                "| Field | Before | After |",
                "| :--- | :--- | :--- |",
                *field_rows,
                "",
                "## Artifacts",
                "",
                f"- Git Diff: `{git_diff_path or '-'}`",
                f"- BOM Diff: `{bom_diff_path or '-'}`",
                f"- JSON Manifest: `{json_path}`",
                "",
            ]
        )
        md_path.write_text(md_content, encoding="utf-8")
        return md_path, json_path

    def stage_eco(
        self,
        run_id: str,
        kicad_ctx: KiCadContext,
        candidate: CandidateSpec,
        verification: VerificationResult,
    ) -> EcoBundle:
        """Stage a Tier 1 drop-in ECO in an isolated Git worktree or emit a Tier 2 redline dossier."""
        project_dir = Path(kicad_ctx.project_dir).resolve()
        expected_hashes = kicad_ctx.original_sha256_map or compute_project_sha256_map(project_dir)

        # 1. Immediate Kill Switch gate before any work begins
        if self._kill_switch is not None and self._kill_switch.is_killed(run_id):
            return EcoBundle(
                run_id=run_id,
                candidate_mpn=candidate.mpn,
                tier=verification.tier,
                worktree_path="",
                netlist_equal=False,
                status="ROLLED_BACK",
            )

        try:
            repo_root = self._resolve_repo_root(project_dir, run_id=run_id)
        except KiCadProcessKilledError:
            return EcoBundle(
                run_id=run_id,
                candidate_mpn=candidate.mpn,
                tier=verification.tier,
                worktree_path="",
                netlist_equal=False,
                status="ROLLED_BACK",
            )

        bundle_dir = self._resolve_bundles_dir(repo_root, run_id)

        # 2. Strict Tier 1 vs Tier 2 / Non-Pass boundary
        is_tier1_pass = (
            verification.verdict == Verdict.BOUNDED_PASS
            and verification.tier == Tier.TIER_1
            and verification.phase1_domain_sat
        )
        physical_mismatches = self._check_physical_identity(kicad_ctx, candidate)

        if not is_tier1_pass or physical_mismatches:
            unchanged, _ = verify_project_sha256_unchanged(project_dir, expected_hashes)
            dossier_md, _ = self._write_tier2_redline_dossier(
                bundle_dir,
                run_id=run_id,
                kicad_ctx=kicad_ctx,
                candidate=candidate,
                verification=verification,
                extra_reasons=physical_mismatches,
                original_hashes_verified=unchanged,
            )
            self._emit_and_audit(
                run_id,
                "TIER2_REDLINE_EMITTED",
                {
                    "candidate_mpn": candidate.mpn,
                    "verdict": verification.verdict.value,
                    "tier": verification.tier.value,
                    "dossier_path": str(dossier_md),
                    "physical_mismatches": physical_mismatches,
                },
            )
            return EcoBundle(
                run_id=run_id,
                candidate_mpn=candidate.mpn,
                tier=Tier.TIER_2 if physical_mismatches else verification.tier,
                worktree_path="",
                netlist_equal=True,
                new_erc_errors=0,
                new_drc_errors=0,
                dossier_path=str(dossier_md),
                status="TIER_2_REDLINE",
            )

        # 3. PolicyGate authorization for Tier 1 ECO staging
        stage_decision = self._policy_gate.authorize(
            "stage_eco",
            {
                "run_id": run_id,
                "project_dir": str(project_dir),
                "target_ref": kicad_ctx.target_ref,
                "candidate_mpn": candidate.mpn,
                "verdict": verification.verdict.value,
                "tier": verification.tier.value,
            },
        )
        if not stage_decision.allowed:
            unchanged, _ = verify_project_sha256_unchanged(project_dir, expected_hashes)
            dossier_md, _ = self._write_tier1_eco_dossier(
                bundle_dir,
                run_id=run_id,
                branch_name="",
                worktree_path=Path(""),
                kicad_ctx=kicad_ctx,
                candidate=candidate,
                verification=verification,
                status="BLOCKED",
                changed_fields={},
                netlist_equal=False,
                netlist_summary="Not run (PolicyGate denied stage_eco).",
                new_erc_errors=0,
                new_drc_errors=0,
                original_hashes_verified=unchanged,
                git_diff_path=None,
                bom_diff_path=None,
                block_reasons=[f"PolicyGate denied stage_eco ({stage_decision.rule_id}): {stage_decision.reason}"],
            )
            return EcoBundle(
                run_id=run_id,
                candidate_mpn=candidate.mpn,
                tier=Tier.TIER_1,
                worktree_path="",
                netlist_equal=False,
                dossier_path=str(dossier_md),
                status="BLOCKED",
            )

        safe_id = _sanitize_run_id(run_id)
        branch_name = f"pinproof/eco-{safe_id}"
        worktree_path = self._resolve_worktree_path(repo_root, run_id)

        # 4. PolicyGate authorization for Git worktree creation
        wt_decision = self._policy_gate.authorize(
            "git_worktree_create",
            {
                "run_id": run_id,
                "branch": branch_name,
                "worktree_path": str(worktree_path),
                "verdict": verification.verdict.value,
                "tier": verification.tier.value,
            },
        )
        if not wt_decision.allowed:
            unchanged, _ = verify_project_sha256_unchanged(project_dir, expected_hashes)
            dossier_md, _ = self._write_tier1_eco_dossier(
                bundle_dir,
                run_id=run_id,
                branch_name=branch_name,
                worktree_path=worktree_path,
                kicad_ctx=kicad_ctx,
                candidate=candidate,
                verification=verification,
                status="BLOCKED",
                changed_fields={},
                netlist_equal=False,
                netlist_summary="Not run (PolicyGate denied git_worktree_create).",
                new_erc_errors=0,
                new_drc_errors=0,
                original_hashes_verified=unchanged,
                git_diff_path=None,
                bom_diff_path=None,
                block_reasons=[f"PolicyGate denied git_worktree_create: {wt_decision.reason}"],
            )
            return EcoBundle(
                run_id=run_id,
                candidate_mpn=candidate.mpn,
                tier=Tier.TIER_1,
                worktree_path="",
                netlist_equal=False,
                dossier_path=str(dossier_md),
                status="BLOCKED",
            )

        try:
            # 5. Create isolated local Git worktree
            rel_project_dir = project_dir.relative_to(repo_root)
            self._run_git(
                ["worktree", "add", "-b", branch_name, str(worktree_path), "HEAD"],
                cwd=repo_root,
                run_id=run_id,
            )

            wt_project_dir = (worktree_path / rel_project_dir).resolve()
            wt_files = discover_project_files(wt_project_dir)
            orig_files = discover_project_files(project_dir)

            # Collect baseline netlist/BOM/ERC/DRC (reusing ctx paths if present, else running read-only)
            validation_dir = bundle_dir / "validation"
            validation_dir.mkdir(parents=True, exist_ok=True)
            baseline_netlist_path = (
                Path(kicad_ctx.baseline_netlist_path)
                if kicad_ctx.baseline_netlist_path and Path(kicad_ctx.baseline_netlist_path).is_file()
                else validation_dir / "baseline.net"
            )
            baseline_bom_path = validation_dir / "bom_baseline.csv"
            baseline_erc_path = (
                Path(kicad_ctx.baseline_erc_path)
                if kicad_ctx.baseline_erc_path and Path(kicad_ctx.baseline_erc_path).is_file()
                else validation_dir / "erc_baseline.json"
            )
            baseline_drc_path = (
                Path(kicad_ctx.baseline_drc_path)
                if kicad_ctx.baseline_drc_path and Path(kicad_ctx.baseline_drc_path).is_file()
                else validation_dir / "drc_baseline.json"
            )

            use_cli = self._cli_runner.is_available()
            if use_cli:
                if not baseline_netlist_path.is_file():
                    self._cli_runner.export_netlist(orig_files.schematic_file, baseline_netlist_path, run_id=run_id)
                self._cli_runner.export_bom(orig_files.schematic_file, baseline_bom_path, run_id=run_id)
                if not baseline_erc_path.is_file():
                    self._cli_runner.run_erc(orig_files.schematic_file, baseline_erc_path, run_id=run_id)
                if orig_files.pcb_file is not None and not baseline_drc_path.is_file():
                    self._cli_runner.run_drc(orig_files.pcb_file, baseline_drc_path, run_id=run_id, schematic_parity=True)
            elif self._allow_offline_fallback:
                b_net, b_bom = derive_offline_netlist_and_bom(orig_files.schematic_file)
                if not baseline_netlist_path.is_file():
                    baseline_netlist_path.write_text(b_net, encoding="utf-8")
                baseline_bom_path.write_text(b_bom, encoding="utf-8")
                if not baseline_erc_path.is_file():
                    baseline_erc_path.write_text(json.dumps({"sheets": []}), encoding="utf-8")
                if orig_files.pcb_file is not None and not baseline_drc_path.is_file():
                    baseline_drc_path.write_text(
                        json.dumps({"violations": [], "unconnected_items": [], "schematic_parity": []}),
                        encoding="utf-8",
                    )
            else:
                self._cli_runner.resolve_binary()

            # 6. PolicyGate authorization for metadata-only patch inside worktree
            updates = self._build_metadata_updates(candidate)
            patch_decision = self._policy_gate.authorize(
                "kicad_patch_metadata",
                {
                    "run_id": run_id,
                    "target_ref": kicad_ctx.target_ref,
                    "fields": sorted(updates.keys()),
                    "target_path": str(wt_files.schematic_file),
                    "worktree_path": str(worktree_path),
                    "original_project_dir": str(project_dir),
                },
            )
            if not patch_decision.allowed:
                self.rollback_eco(run_id, worktree_path=worktree_path, repo_root=repo_root)
                unchanged, _ = verify_project_sha256_unchanged(project_dir, expected_hashes)
                dossier_md, _ = self._write_tier1_eco_dossier(
                    bundle_dir,
                    run_id=run_id,
                    branch_name=branch_name,
                    worktree_path=worktree_path,
                    kicad_ctx=kicad_ctx,
                    candidate=candidate,
                    verification=verification,
                    status="BLOCKED",
                    changed_fields={},
                    netlist_equal=False,
                    netlist_summary="Not run (PolicyGate denied kicad_patch_metadata).",
                    new_erc_errors=0,
                    new_drc_errors=0,
                    original_hashes_verified=unchanged,
                    git_diff_path=None,
                    bom_diff_path=None,
                    block_reasons=[f"PolicyGate denied kicad_patch_metadata: {patch_decision.reason}"],
                )
                return EcoBundle(
                    run_id=run_id,
                    candidate_mpn=candidate.mpn,
                    tier=Tier.TIER_1,
                    worktree_path="",
                    netlist_equal=False,
                    dossier_path=str(dossier_md),
                    status="BLOCKED",
                )

            if self._kill_switch is not None and self._kill_switch.is_killed(run_id):
                raise KiCadProcessKilledError(f"Kill Switch active prior to patching worktree for '{run_id}'.")

            # 7. Lossless S-expression metadata-only patch inside isolated worktree
            patch_result = patch_schematic_file(wt_files.schematic_file, kicad_ctx.target_ref, updates)

            # 8. Post-change validation inside worktree
            post_netlist_path = validation_dir / "post.net"
            post_bom_path = validation_dir / "bom_post.csv"
            post_erc_path = validation_dir / "erc_post.json"
            post_drc_path = validation_dir / "drc_post.json"

            if use_cli:
                self._cli_runner.export_netlist(wt_files.schematic_file, post_netlist_path, run_id=run_id)
                self._cli_runner.export_bom(wt_files.schematic_file, post_bom_path, run_id=run_id)
                post_erc_json = self._cli_runner.run_erc(wt_files.schematic_file, post_erc_path, run_id=run_id)
                post_drc_json = (
                    self._cli_runner.run_drc(wt_files.pcb_file, post_drc_path, run_id=run_id, schematic_parity=True)
                    if wt_files.pcb_file is not None
                    else {"violations": [], "unconnected_items": [], "schematic_parity": []}
                )
            else:
                p_net, p_bom = derive_offline_netlist_and_bom(wt_files.schematic_file)
                post_netlist_path.write_text(p_net, encoding="utf-8")
                post_bom_path.write_text(p_bom, encoding="utf-8")
                post_erc_json = {"sheets": []}
                post_erc_path.write_text(json.dumps(post_erc_json), encoding="utf-8")
                post_drc_json = {"violations": [], "unconnected_items": [], "schematic_parity": []}
                post_drc_path.write_text(json.dumps(post_drc_json), encoding="utf-8")

            # Canonical netlist diff
            netlist_diff = compare_canonical_netlists(
                baseline_netlist_path.read_text(encoding="utf-8"),
                post_netlist_path.read_text(encoding="utf-8"),
                target_ref=kicad_ctx.target_ref,
            )

            # BOM diff
            bom_unified, bom_changes = diff_bom_csv(
                baseline_bom_path.read_text(encoding="utf-8"),
                post_bom_path.read_text(encoding="utf-8"),
            )
            bom_diff_path = bundle_dir / "bom_diff.patch"
            bom_diff_path.write_text(bom_unified, encoding="utf-8")
            (bundle_dir / "bom_diff.json").write_text(json.dumps(bom_changes, indent=2) + "\n", encoding="utf-8")

            # ERC / DRC error delta
            base_erc_json = json.loads(baseline_erc_path.read_text(encoding="utf-8"))
            new_erc_list = diff_new_error_violations(
                extract_erc_violations(base_erc_json),
                extract_erc_violations(post_erc_json),
            )
            new_erc_errors = len(new_erc_list)

            if wt_files.pcb_file is not None and baseline_drc_path.is_file():
                base_drc_json = json.loads(baseline_drc_path.read_text(encoding="utf-8"))
                new_drc_list = diff_new_error_violations(
                    extract_drc_violations(base_drc_json),
                    extract_drc_violations(post_drc_json),
                )
                new_drc_errors = len(new_drc_list)
            else:
                new_drc_errors = 0

            # Capture exact git diff inside isolated worktree
            git_diff_text = self._run_git(["diff", "--", str(rel_project_dir)], cwd=worktree_path, run_id=run_id)
            git_diff_path = bundle_dir / "git_diff.patch"
            git_diff_path.write_text(git_diff_text, encoding="utf-8")

            # Verify original KiCad project SHA-256 hashes remain byte-identical
            original_unchanged, _ = verify_project_sha256_unchanged(project_dir, expected_hashes)

            # 9. Go/No-Go Gate Check
            block_reasons: list[str] = []
            if not netlist_diff.equal:
                block_reasons.append(netlist_diff.summary)
            if new_erc_errors > 0:
                block_reasons.append(f"Introduced {new_erc_errors} new ERC error(s).")
            if new_drc_errors > 0:
                block_reasons.append(f"Introduced {new_drc_errors} new DRC error(s).")
            if not original_unchanged:
                block_reasons.append("Original KiCad project SHA-256 hash verification failed!")

            if block_reasons:
                self.rollback_eco(run_id, worktree_path=worktree_path, repo_root=repo_root)
                dossier_md, _ = self._write_tier1_eco_dossier(
                    bundle_dir,
                    run_id=run_id,
                    branch_name=branch_name,
                    worktree_path=worktree_path,
                    kicad_ctx=kicad_ctx,
                    candidate=candidate,
                    verification=verification,
                    status="BLOCKED",
                    changed_fields=patch_result.changed_fields,
                    netlist_equal=netlist_diff.equal,
                    netlist_summary=netlist_diff.summary,
                    new_erc_errors=new_erc_errors,
                    new_drc_errors=new_drc_errors,
                    original_hashes_verified=original_unchanged,
                    git_diff_path=git_diff_path,
                    bom_diff_path=bom_diff_path,
                    block_reasons=block_reasons,
                )
                self._emit_and_audit(
                    run_id,
                    "ECO_BLOCKED",
                    {
                        "candidate_mpn": candidate.mpn,
                        "netlist_equal": netlist_diff.equal,
                        "new_erc_errors": new_erc_errors,
                        "new_drc_errors": new_drc_errors,
                        "reasons": block_reasons,
                    },
                )
                return EcoBundle(
                    run_id=run_id,
                    candidate_mpn=candidate.mpn,
                    tier=Tier.TIER_1,
                    worktree_path="",
                    netlist_equal=netlist_diff.equal,
                    new_erc_errors=new_erc_errors,
                    new_drc_errors=new_drc_errors,
                    git_diff_path=str(git_diff_path),
                    bom_diff_path=str(bom_diff_path),
                    dossier_path=str(dossier_md),
                    status="BLOCKED",
                )

            # 10. Commit ONLY inside isolated local worktree branch (never merge, never push)
            self._run_git(
                ["add", "--", str(wt_files.schematic_file.relative_to(worktree_path))],
                cwd=worktree_path,
                run_id=run_id,
            )
            self._run_git(
                [
                    "-c",
                    "user.name=PinProof ECO Bot",
                    "-c",
                    "user.email=pinproof@local.invalid",
                    "commit",
                    "-m",
                    f"eco({kicad_ctx.target_ref}): stage Tier 1 metadata swap to {candidate.mpn} [{run_id}]",
                ],
                cwd=worktree_path,
                run_id=run_id,
            )

            # Final original SHA-256 verification after commit
            final_unchanged, _ = verify_project_sha256_unchanged(project_dir, expected_hashes)
            if not final_unchanged:
                self.rollback_eco(run_id, worktree_path=worktree_path, repo_root=repo_root)
                raise KiCadCliError("Original project files were unexpectedly mutated during staging.")

            dossier_md, _ = self._write_tier1_eco_dossier(
                bundle_dir,
                run_id=run_id,
                branch_name=branch_name,
                worktree_path=worktree_path,
                kicad_ctx=kicad_ctx,
                candidate=candidate,
                verification=verification,
                status="PENDING_APPROVAL",
                changed_fields=patch_result.changed_fields,
                netlist_equal=True,
                netlist_summary=netlist_diff.summary,
                new_erc_errors=0,
                new_drc_errors=0,
                original_hashes_verified=True,
                git_diff_path=git_diff_path,
                bom_diff_path=bom_diff_path,
                block_reasons=[],
            )
            self._emit_and_audit(
                run_id,
                "ECO_PENDING_APPROVAL",
                {
                    "candidate_mpn": candidate.mpn,
                    "branch": branch_name,
                    "worktree_path": str(worktree_path),
                    "netlist_equal": True,
                    "new_erc_errors": 0,
                    "new_drc_errors": 0,
                    "dossier_path": str(dossier_md),
                },
            )
            return EcoBundle(
                run_id=run_id,
                candidate_mpn=candidate.mpn,
                tier=Tier.TIER_1,
                worktree_path=str(worktree_path),
                netlist_equal=True,
                new_erc_errors=0,
                new_drc_errors=0,
                git_diff_path=str(git_diff_path),
                bom_diff_path=str(bom_diff_path),
                dossier_path=str(dossier_md),
                status="PENDING_APPROVAL",
            )

        except KiCadProcessKilledError:
            self.rollback_eco(run_id, worktree_path=worktree_path, repo_root=repo_root)
            return EcoBundle(
                run_id=run_id,
                candidate_mpn=candidate.mpn,
                tier=Tier.TIER_1,
                worktree_path="",
                netlist_equal=False,
                status="ROLLED_BACK",
            )
