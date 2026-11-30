"""Rich Live TUI Monitor & Step-by-Step CLI renderer for PinProof StepTrace streams."""

from __future__ import annotations

import json
import time
from typing import Any

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table


def print_step_by_step(steps: list[dict[str, Any]], pause_s: float = 0.0) -> None:
    """Render every StepTrace sequentially with Feature header, Input JSON, and Output JSON."""
    console = Console()
    for st in steps:
        feats = " | ".join(
            f"{fid}: {fname}"
            for fid, fname in zip(st.get("feature_ids", []), st.get("feature_names", []))
        )
        header = (
            f"[bold cyan]Step {st['step_number']}: {st['step_name']}[/]  "
            f"[dim]({feats})[/]  "
            f"[bold green]{st.get('verdict_or_status', '')}[/]"
        )
        console.print(Panel(header, border_style="cyan"))
        console.print("[bold yellow]▶ INPUT:[/]")
        console.print(
            Syntax(json.dumps(st.get("input_payload", {}), indent=2, default=str), "json", theme="monokai")
        )
        console.print("[bold green]▶ OUTPUT:[/]")
        console.print(
            Syntax(json.dumps(st.get("output_payload", {}), indent=2, default=str), "json", theme="monokai")
        )
        console.print()
        if pause_s > 0:
            time.sleep(pause_s)


class RichMonitorBus:
    """Streams StepTrace events, Z3 verdicts, and safety posture to a Rich Live TUI."""

    def __init__(self, *, live_enabled: bool = True) -> None:
        self.events: list[dict[str, Any]] = []
        self.steps: list[dict[str, Any]] = []
        self._live_enabled = live_enabled
        self._console = Console()
        self._start_ts = time.monotonic()
        self._run_id = "run-001"
        self._stage = "INIT"
        self._epoch = 1
        self._candidate = "-"
        self._verdict = "-"
        self._policy = "ENFORCING"
        self._active_step: dict[str, Any] | None = None
        self._live: Live | None = None

    def __enter__(self) -> "RichMonitorBus":
        if self._live_enabled:
            self._live = Live(self._render(), console=self._console, refresh_per_second=6)
            self._live.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._live is not None:
            self._live.update(self._render())
            self._live.__exit__(exc_type, exc, tb)
            self._live = None

    def emit(self, run_id: str, stage: str, data: dict[str, Any]) -> None:
        """Record an orchestration or STEP_TRACE event and refresh the Rich Live TUI."""
        elapsed = round(time.monotonic() - self._start_ts, 2)
        self._run_id = run_id
        self._stage = stage
        if "epoch_id" in data:
            self._epoch = int(data["epoch_id"])
        if "mpn" in data or "candidate_mpn" in data:
            self._candidate = str(data.get("mpn") or data.get("candidate_mpn"))
        if "verdict" in data:
            self._verdict = str(data["verdict"])
        if "policy_decision" in data:
            self._policy = str(data["policy_decision"])
        if stage == "STEP_TRACE":
            self._active_step = data
            self.steps.append(data)
            self._verdict = str(data.get("verdict_or_status", self._verdict))

        self.events.append(
            {
                "run_id": run_id,
                "stage": stage,
                "elapsed_s": elapsed,
                "data": data,
            }
        )
        if self._live is not None:
            self._live.update(self._render())

    def _render(self) -> Layout:
        elapsed = time.monotonic() - self._start_ts
        root = Layout()
        root.split_column(
            Layout(name="header", size=3),
            Layout(name="body"),
        )
        header_txt = (
            f"[bold white]PINPROOF v1.0[/] | Run: [cyan]{self._run_id}[/] | "
            f"Epoch: [green]{self._epoch}[/] | Policy: [green]{self._policy}[/] | "
            f"Elapsed: [yellow]{elapsed:.1f}s[/] | Events: {len(self.events)}"
        )
        root["header"].update(Panel(header_txt, border_style="green"))

        root["body"].split_row(
            Layout(name="sidebar", ratio=2),
            Layout(name="inspector", ratio=3),
        )

        # Left: Features & Workflow Steps
        wf = Table(show_header=False, box=None, expand=True)
        wf.add_column("Step", style="white")
        if self.steps:
            for idx, st in enumerate(self.steps):
                is_last = idx == len(self.steps) - 1
                icon = "[bold yellow]▶[/]" if is_last else "[bold green]✓[/]"
                feats = ", ".join(st.get("feature_ids", []))
                wf.add_row(f"{icon} Step {st['step_number']}: {st['step_name']} [dim]({feats})[/]")
        else:
            wf.add_row(f"[yellow]▶[/] Stage: {self._stage} ({self._candidate})")
        root["sidebar"].update(Panel(wf, title="[bold]PRODUCT FEATURES & WORKFLOW[/]", border_style="cyan"))

        # Right: Active Step Inspector (Input -> Output + History)
        if self._active_step:
            st = self._active_step
            feats = " + ".join(
                f"{fid}: {fn}" for fid, fn in zip(st.get("feature_ids", []), st.get("feature_names", []))
            )
            in_json = json.dumps(st.get("input_payload", {}), indent=2, default=str)[:450]
            out_json = json.dumps(st.get("output_payload", {}), indent=2, default=str)[:450]
            body = (
                f"[bold cyan]{feats}[/]\n\n"
                f"[bold yellow]▶ INPUT:[/]\n{in_json}\n\n"
                f"[bold green]▶ OUTPUT ({st.get('verdict_or_status', '')}):[/]\n{out_json}"
            )
            title = f"STEP {st['step_number']} INSPECTOR — {st['step_name']}"
        else:
            body = f"Active Stage: {self._stage}\nCandidate: {self._candidate}\nVerdict: {self._verdict}"
            title = "STEP INSPECTOR"

        root["inspector"].update(Panel(body, title=f"[bold]{title}[/]", border_style="green"))
        return root
