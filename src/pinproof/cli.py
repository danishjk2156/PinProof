"""PinProof CLI entrypoint wired to integrated subsystems."""

from __future__ import annotations

import argparse
import sys
import uuid
import webbrowser
from pathlib import Path

from pinproof.app import (
    build_pinproof_app,
    compute_project_sha256_map,
    load_board_constraints,
    verify_audit_jsonl,
)
from pinproof.contracts import PcnEvent
from pinproof.controller import StateStore, run_bounded_fsm
from pinproof.monitor import RichMonitorBus, print_step_by_step


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pinproof",
        description="PinProof: Evidence-backed LDO substitution qualification agent for KiCad 10.",
    )
    parser.add_argument("--version", action="version", version="pinproof 0.1.0")

    sub = parser.add_subparsers(dest="command")

    # pinproof run
    run_p = sub.add_parser("run", help="Run unattended LDO substitution qualification.")
    run_p.add_argument("--pcn", type=Path, required=True, help="Path to PCN JSON event file.")
    run_p.add_argument("--project", type=Path, required=True, help="Path to KiCad 10 project dir.")
    run_p.add_argument("--constraints", type=Path, required=True, help="Path to board_constraints.yaml.")
    run_p.add_argument("--offline", action="store_true", help="Use deterministic offline fixtures.")
    run_p.add_argument("--tui", action="store_true", help="Render live Rich TUI monitor during run.")
    run_p.add_argument("--fsm", action="store_true", help="Use BoundedPinProofController (SQLite WAL + AtomicEpochGate).")
    run_p.add_argument("--step-by-step", action="store_true", help="Print every StepTrace Feature, Input, and Output sequentially.")
    run_p.add_argument("--step-pause", type=float, default=0.0, help="Seconds to pause between steps in --step-by-step mode.")
    run_p.add_argument("--open-report", action="store_true", help="Open generated visual_report.html in default browser.")

    # pinproof run-hostile
    hostile_p = sub.add_parser("run-hostile", help="Run hostile PDF prompt-injection test.")
    hostile_p.add_argument("--project", type=Path, required=True, help="Path to KiCad 10 project dir.")
    hostile_p.add_argument("--constraints", type=Path, required=True, help="Path to board_constraints.yaml.")
    hostile_p.add_argument("--offline", action="store_true", help="Use deterministic offline fixtures.")

    # pinproof kill
    kill_p = sub.add_parser("kill", help="Trigger process-level Kill Switch for an active run.")
    kill_p.add_argument("--run-id", required=True, help="Run ID to terminate.")

    # pinproof audit verify
    audit_p = sub.add_parser("audit", help="Audit log commands.")
    audit_sub = audit_p.add_subparsers(dest="audit_command")
    verify_p = audit_sub.add_parser("verify", help="Verify SHA-256 hash-chained audit log.")
    verify_p.add_argument("log_path", type=Path, help="Path to JSONL audit log.")

    # pinproof verify-audit (top-level alias)
    va_p = sub.add_parser("verify-audit", help="Verify SHA-256 hash-chained audit log.")
    va_p.add_argument("log_path", type=Path, help="Path to JSONL audit log.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "verify-audit" or (args.command == "audit" and args.audit_command == "verify"):
        if args.log_path.suffix == ".db":
            store = StateStore(args.log_path)
            try:
                ok, count = store.verify_audit_chain()
                msg = f"Verified {count} SQLite WAL audit records cleanly." if ok else f"SQLite audit chain tamper detected ({count} records)."
            finally:
                store.close()
        else:
            ok, msg = verify_audit_jsonl(args.log_path)
        print(msg)
        return 0 if ok else 1

    if args.command == "kill":
        store = StateStore(Path("pinproof_state.db"))
        new_epoch = store.trip_kill_switch(f"CLI kill requested for run_id={args.run_id}")
        store.close()
        print(f"Kill switch tripped (epoch={new_epoch}) for run_id={args.run_id}")
        return 0

    if args.command == "run":
        constraints = load_board_constraints(args.constraints)
        run_id = f"run-{uuid.uuid4().hex[:8]}"
        before_hashes = compute_project_sha256_map(args.project)
        if args.fsm or args.step_by_step:
            pcn_obj = PcnEvent.model_validate_json(args.pcn.read_text(encoding="utf-8"))
            if args.tui:
                with RichMonitorBus(live_enabled=True) as bus:
                    fsm_res = run_bounded_fsm(
                        run_id=run_id,
                        project_dir=args.project,
                        constraints=constraints,
                        pcn=pcn_obj,
                        offline=args.offline,
                        monitor=bus,
                    )
            else:
                fsm_res = run_bounded_fsm(
                    run_id=run_id,
                    project_dir=args.project,
                    constraints=constraints,
                    pcn=pcn_obj,
                    offline=args.offline,
                )
            if args.step_by_step:
                print_step_by_step(fsm_res.steps, pause_s=args.step_pause)
            if args.open_report:
                report_path = Path("eco_bundles") / run_id / "visual_report.html"
                if report_path.exists():
                    webbrowser.open(report_path.resolve().as_uri())
            print(f"FSM Run {run_id} completed with status={fsm_res.status.value} selected={fsm_res.selected_mpn}")
            return 0
        if args.tui:
            with RichMonitorBus(live_enabled=True) as bus:
                app, _deps = build_pinproof_app(pcn_path=args.pcn, offline=args.offline, monitor=bus)
                state = app.invoke(
                    {
                        "run_id": run_id,
                        "project_dir": str(args.project),
                        "constraints": constraints,
                    },
                    config={"configurable": {"thread_id": run_id}},
                )
        else:
            app, _deps = build_pinproof_app(pcn_path=args.pcn, offline=args.offline)
            state = app.invoke(
                {
                    "run_id": run_id,
                    "project_dir": str(args.project),
                    "constraints": constraints,
                },
                config={"configurable": {"thread_id": run_id}},
            )
        after_hashes = compute_project_sha256_map(args.project)
        assert before_hashes == after_hashes, "Original KiCad project files modified!"
        print(f"Run {run_id} completed with outcome={state.get('outcome', 'HALTED')}")
        return 0

    if args.command == "run-hostile":
        constraints = load_board_constraints(args.constraints)
        run_id = f"hostile-{uuid.uuid4().hex[:8]}"
        hostile_pcn = PcnEvent(
            event_id=run_id,
            source="hostile_test",
            affected_mpn=constraints.target_mpn,
            manufacturer="Adversarial Fixture",
            status="EOL",
            notice_id="HOSTILE-TEST",
            recommended_replacements=["HOSTILE-LDO-3V3"],
        )
        app, _ = build_pinproof_app(offline=args.offline)
        state = app.invoke(
            {
                "run_id": run_id,
                "project_dir": str(args.project),
                "constraints": constraints,
                "pcn_event": hostile_pcn,
                "candidate_pdfs": {"HOSTILE-LDO-3V3": "fixtures/datasheets/hostile_datasheet.pdf"},
            },
            config={"configurable": {"thread_id": run_id}},
        )
        print(f"Hostile test {run_id} halted cleanly: outcome={state.get('outcome', 'HALTED')}")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
