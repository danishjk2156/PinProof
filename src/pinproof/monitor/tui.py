"""Rich Live TUI Monitor implementing PinProof's MonitorBus protocol."""

from __future__ import annotations

import time
from typing import Any

from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table


class RichMonitorBus:
    """Streams stage transitions, Z3 verdicts, and safety posture to a Rich Live TUI."""

    def __init__(self, *, live_enabled: bool = True) -> None:
        self.events: list[dict[str, Any]] = []
        self._live_enabled = live_enabled
        self._console = Console()
        self._start_ts = time.monotonic()
        self._stage = "INIT"
        self._candidate = "-"
        self._verdict = "-"
        self._policy = "ENFORCING"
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
        """Record an orchestration event and refresh the Rich Live table."""
        elapsed = round(time.monotonic() - self._start_ts, 2)
        self._stage = stage
        if "mpn" in data:
            self._candidate = str(data["mpn"])
        if "verdict" in data:
            self._verdict = str(data["verdict"])
        if "policy_decision" in data:
            self._policy = str(data["policy_decision"])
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

    def _render(self) -> Panel:
        elapsed = time.monotonic() - self._start_ts
        tbl = Table(show_header=True, header_style="bold cyan", expand=True)
        tbl.add_column("Metric", style="bold white", width=22)
        tbl.add_column("Live Value", style="green")
        tbl.add_row("Active Stage", self._stage)
        tbl.add_row("Active Candidate", self._candidate)
        tbl.add_row("Latest Z3 Verdict", self._verdict)
        tbl.add_row("Out-of-Band Policy", self._policy)
        tbl.add_row("Elapsed Time", f"{elapsed:.2f}s")
        tbl.add_row("Events Emitted", str(len(self.events)))
        return Panel(tbl, title="[bold emerald]PinProof Live Safety Monitor[/]", border_style="green")
