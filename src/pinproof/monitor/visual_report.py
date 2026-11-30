"""Pure-Python self-contained HTML/SVG visual I/O dossier generator for PinProof."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def _render_widget(widget: dict[str, Any]) -> str:
    wtype = widget.get("type", "")
    title = _esc(widget.get("title", ""))

    if wtype == "integrity_seal":
        hashes = widget.get("hashes", {})
        chips = "".join(
            f'<div class="seal-chip"><span class="mono">{_esc(k)}</span>'
            f'<span class="mono ok">{_esc(str(v)[:18])}...</span></div>'
            for k, v in list(hashes.items())[:4]
        )
        return f'<div class="widget"><div class="w-title">{title}</div>{chips}</div>'

    if wtype == "margin_bar":
        limit = float(widget.get("limit", 5.5))
        actual = float(widget.get("actual", 6.0))
        unit = _esc(widget.get("unit", "V"))
        violation = bool(widget.get("violation", actual > limit))
        max_v = max(limit, actual, 0.01) * 1.1
        w_lim = min(100.0, (limit / max_v) * 100.0)
        w_act = min(100.0, (actual / max_v) * 100.0)
        cls = "bar-bad" if violation else "bar-ok"
        return (
            f'<div class="widget"><div class="w-title">{title}</div>'
            f'<div class="bar-row"><span>Candidate Limit: {limit}{unit}</span>'
            f'<div class="bar-track"><div class="bar-fill bar-ok" style="width:{w_lim:.1f}%"></div></div></div>'
            f'<div class="bar-row"><span>Board Envelope: {actual}{unit}</span>'
            f'<div class="bar-track"><div class="bar-fill {cls}" style="width:{w_act:.1f}%"></div></div></div>'
            f'<div class="w-note">{_esc(widget.get("detail", ""))}</div></div>'
        )

    if wtype == "spec_table":
        rows = "".join(
            f'<tr><td class="mono">{_esc(r.get("field", ""))}</td>'
            f'<td class="mono {"ok" if r.get("ok") else "warn"}">{_esc(r.get("status", ""))}</td></tr>'
            for r in widget.get("rows", [])
        )
        return f'<div class="widget"><div class="w-title">{title}</div><table class="mini-tbl">{rows}</table></div>'

    if wtype == "rule_matrix":
        cells = "".join(
            f'<div class="rule-cell {"ok-cell" if r.get("ok") else "bad-cell"}">'
            f'<span class="mono">{_esc(r.get("rule", ""))}</span>'
            f'<span class="mono">{_esc(r.get("z3", ""))}</span></div>'
            for r in widget.get("rules", [])
        )
        return f'<div class="widget"><div class="w-title">{title}</div><div class="rule-grid">{cells}</div></div>'

    if wtype == "git_diff":
        lines = []
        for ln in str(widget.get("diff", "")).splitlines():
            cls = "diff-del" if ln.startswith("-") else "diff-add" if ln.startswith("+") else ""
            lines.append(f'<div class="mono {cls}">{_esc(ln)}</div>')
        badge = "Netlist IDENTICAL" if widget.get("netlist_equal", True) else "Netlist CHANGED"
        return (
            f'<div class="widget"><div class="w-title">{title} · <span class="ok">{badge}</span></div>'
            f'<div class="diff-box">{"".join(lines)}</div></div>'
        )

    return ""


def generate_visual_report(
    *,
    run_id: str,
    status: str,
    selected_mpn: str | None,
    steps: list[dict[str, Any]],
    output_path: Path,
) -> Path:
    """Write a standalone HTML/SVG visual I/O + Raw JSON toggle report."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cards_html = []

    for st in steps:
        st_status = str(st.get("status") or st.get("verdict_or_status") or "PASS")
        tone = "bad" if st_status in {"REJECT", "KILLED"} else "warn" if st_status in {"INCOMPLETE", "HALTED"} else "ok"
        feats = "".join(
            f'<span class="feat-pill">{_esc(fid)}: {_esc(fn)}</span>'
            for fid, fn in zip(st.get("feature_ids", []), st.get("feature_names", []))
        )
        widgets_html = "".join(_render_widget(w) for w in st.get("visual_widgets", []))
        in_json = _esc(json.dumps(st.get("input_payload", {}), indent=2, default=str))
        out_json = _esc(json.dumps(st.get("output_payload", {}), indent=2, default=str))
        sid = int(st.get("step_number", 0))

        cards_html.append(
            f"""
            <section class="step-card">
              <div class="step-head">
                <div>
                  <span class="step-num">STEP {sid}</span>
                  <strong>{_esc(st.get("step_name", ""))}</strong>
                  <span class="mod mono">{_esc(st.get("module_path", ""))}</span>
                </div>
                <div class="head-right">
                  <span class="status-pill {tone}">{_esc(st.get("verdict_or_status", st_status))}</span>
                  <button class="toggle-btn" onclick="toggleJson({sid})">Toggle Raw JSON</button>
                </div>
              </div>
              <div class="feat-row">{feats}</div>
              {widgets_html}
              <div id="json-{sid}" class="json-grid">
                <div class="json-box"><div class="j-lbl">▶ INPUT PAYLOAD</div><pre>{in_json}</pre></div>
                <div class="json-box"><div class="j-lbl">▶ OUTPUT PAYLOAD</div><pre>{out_json}</pre></div>
              </div>
            </section>
            """
        )

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>PinProof Visual I/O Dossier — {_esc(run_id)}</title>
  <style>
    body {{ margin:0; font-family:Inter,system-ui,sans-serif; background:#050A08; color:#F8FAFC; padding:24px; }}
    .wrap {{ max-width:1160px; margin:0 auto; }}
    .hero {{ background:#0C1310; border:1px solid #1B2A23; border-radius:12px; padding:20px 24px; margin-bottom:20px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }}
    .hero h1 {{ margin:0 0 6px; font-size:20px; }}
    .sub {{ color:#94A3B8; font-size:13px; }}
    .mono {{ font-family:"JetBrains Mono",ui-monospace,monospace; }}
    .step-card {{ background:#0C1310; border:1px solid #1B2A23; border-radius:12px; padding:18px; margin-bottom:16px; }}
    .step-head {{ display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; margin-bottom:10px; }}
    .step-num {{ background:#10B98122; border:1px solid #10B98155; color:#34D399; font-size:11px; font-weight:700; padding:3px 8px; border-radius:6px; margin-right:8px; }}
    .mod {{ color:#64748B; font-size:11.5px; margin-left:8px; }}
    .head-right {{ display:flex; align-items:center; gap:8px; }}
    .status-pill {{ font-size:11px; font-weight:700; padding:4px 10px; border-radius:999px; border:1px solid; }}
    .ok {{ color:#34D399; border-color:#10B98155; background:#10B98118; }}
    .bad {{ color:#F87171; border-color:#EF444455; background:#EF444418; }}
    .warn {{ color:#FBBF24; border-color:#F59E0B55; background:#F59E0B18; }}
    .toggle-btn {{ background:#050A08; border:1px solid #2C473B; color:#CBD5E1; font-size:11.5px; padding:5px 10px; border-radius:6px; cursor:pointer; }}
    .feat-row {{ display:flex; flex-wrap:wrap; gap:6px; margin-bottom:12px; }}
    .feat-pill {{ font-size:11px; background:#050A08; border:1px solid #1B2A23; color:#6EE7B7; padding:2px 8px; border-radius:5px; }}
    .widget {{ background:#050A08; border:1px solid #1B2A23; border-radius:8px; padding:12px; margin-bottom:12px; }}
    .w-title {{ font-size:12px; font-weight:700; color:#CBD5E1; margin-bottom:8px; }}
    .seal-chip {{ display:flex; justify-content:space-between; font-size:11.5px; padding:4px 0; border-bottom:1px solid #131F1A; }}
    .bar-row {{ margin-bottom:6px; font-size:11.5px; color:#94A3B8; }}
    .bar-track {{ height:8px; background:#131F1A; border-radius:999px; overflow:hidden; margin-top:3px; }}
    .bar-fill {{ height:100%; }}
    .bar-ok {{ background:#10B981; }}
    .bar-bad {{ background:#EF4444; }}
    .w-note {{ font-size:11px; color:#FCA5A5; margin-top:4px; }}
    .mini-tbl {{ width:100%; border-collapse:collapse; font-size:12px; }}
    .mini-tbl td {{ padding:5px 8px; border-bottom:1px solid #131F1A; }}
    .rule-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:8px; }}
    .rule-cell {{ display:flex; justify-content:space-between; padding:6px 10px; border-radius:6px; font-size:11px; border:1px solid; }}
    .ok-cell {{ background:#10B98114; border-color:#10B98144; color:#6EE7B7; }}
    .bad-cell {{ background:#EF444414; border-color:#EF444444; color:#FCA5A5; }}
    .diff-box {{ font-size:11.5px; background:#030705; padding:8px; border-radius:6px; }}
    .diff-del {{ color:#F87171; }}
    .diff-add {{ color:#34D399; }}
    .json-grid {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }}
    .json-box {{ background:#050A08; border:1px solid #1B2A23; border-radius:8px; padding:10px; overflow-x:auto; }}
    .j-lbl {{ font-size:10.5px; font-weight:700; color:#94A3B8; margin-bottom:6px; }}
    pre {{ margin:0; font-size:11px; line-height:1.45; color:#E2E8F0; white-space:pre-wrap; }}
    @media (max-width:820px) {{ .json-grid {{ grid-template-columns:1fr; }} }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="hero">
      <div>
        <h1>PinProof Visual &amp; JSON Qualification Dossier</h1>
        <div class="sub">Run: <span class="mono">{_esc(run_id)}</span> · Selected MPN: <span class="mono">{_esc(selected_mpn or "NONE")}</span> · BOUNDED_PASS applies only to declared board_constraints.yaml</div>
      </div>
      <span class="status-pill ok">{_esc(status)}</span>
    </div>
    {"".join(cards_html)}
  </div>
  <script>
    function toggleJson(id) {{
      var el = document.getElementById('json-' + id);
      if (el) el.style.display = (el.style.display === 'none') ? 'grid' : 'none';
    }}
  </script>
</body>
</html>"""

    output_path.write_text(doc, encoding="utf-8")
    return output_path
