"""Read-only KiCad 10 hardware context extractor, netlist parser, and canonical netlist comparator."""

from __future__ import annotations

import csv
import difflib
import io
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pinproof.contracts import AdjacentComponent, KiCadContext
from pinproof.kicad.cli import (
    KiCadCliError,
    KiCadCliRunner,
    compute_project_sha256_map,
    verify_project_sha256_unchanged,
)
from pinproof.kicad.sexpr_patcher import (
    SExprNode,
    find_placed_symbols,
    get_symbol_properties,
    parse_sexpr,
)

_GROUND_NET_NAMES: frozenset[str] = frozenset({"GND", "AGND", "DGND", "PGND", "VSS", "0"})


@dataclass(frozen=True)
class KiCadProjectFiles:
    """Resolved KiCad 10 project files inside a project directory."""

    project_dir: Path
    project_file: Path | None
    schematic_file: Path
    pcb_file: Path | None


@dataclass(frozen=True)
class ParsedNetlist:
    """Structured representation of a KiCad S-expression netlist (`.net`)."""

    components: dict[str, dict[str, Any]]
    libparts: dict[tuple[str, str], dict[str, dict[str, str]]]
    nets: dict[str, list[dict[str, str]]]


@dataclass(frozen=True)
class NetlistDiffResult:
    """Result of comparing two canonical KiCad netlists."""

    equal: bool
    added_components: tuple[str, ...] = ()
    removed_components: tuple[str, ...] = ()
    footprint_changes: dict[str, tuple[str, str]] = field(default_factory=dict)
    net_changes: dict[str, dict[str, list[tuple[str, str]]]] = field(default_factory=dict)
    non_target_changes: dict[str, dict[str, tuple[Any, Any]]] = field(default_factory=dict)
    summary: str = ""


def discover_project_files(project_dir: Path) -> KiCadProjectFiles:
    """Locate the primary `.kicad_pro`, `.kicad_sch`, and optional `.kicad_pcb` files."""
    root = project_dir.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"KiCad project directory not found: {project_dir}")

    pro_files = sorted(root.glob("*.kicad_pro"))
    sch_files = sorted(root.glob("*.kicad_sch"))
    pcb_files = sorted(root.glob("*.kicad_pcb"))

    if not sch_files:
        raise FileNotFoundError(f"No `.kicad_sch` schematic found in {root}")

    project_file = pro_files[0] if pro_files else None
    if project_file is not None:
        stem = project_file.stem
        matching_sch = root / f"{stem}.kicad_sch"
        matching_pcb = root / f"{stem}.kicad_pcb"
        schematic_file = matching_sch if matching_sch.is_file() else sch_files[0]
        pcb_file = matching_pcb if matching_pcb.is_file() else (pcb_files[0] if pcb_files else None)
    else:
        schematic_file = sch_files[0]
        pcb_file = pcb_files[0] if pcb_files else None

    return KiCadProjectFiles(
        project_dir=root,
        project_file=project_file,
        schematic_file=schematic_file,
        pcb_file=pcb_file,
    )


def _child_scalar(node: SExprNode, tag: str, default: str = "") -> str:
    child = node.first_child(tag)
    if child is not None and len(child.children) >= 2:
        return child.children[1].value
    return default


def _attr_value(node: SExprNode, attr_name: str, default: str = "") -> str:
    child = node.first_child(attr_name)
    if child is not None and len(child.children) >= 2:
        return child.children[1].value
    return default


def parse_kicad_sexpr_netlist(netlist_text: str) -> ParsedNetlist:
    """Parse a KiCad S-expression netlist (`(export ...)` from `kicad-cli sch export netlist`)."""
    roots = parse_sexpr(netlist_text)
    if len(roots) != 1 or roots[0].tag != "export":
        raise ValueError("Invalid KiCad S-expression netlist: expected root `(export ...)`.")
    root = roots[0]

    components: dict[str, dict[str, Any]] = {}
    comps_node = root.first_child("components")
    if comps_node is not None:
        for comp in comps_node.child_lists("comp"):
            ref = _attr_value(comp, "ref")
            if not ref:
                continue
            fields: dict[str, str] = {}
            fields_node = comp.first_child("fields")
            if fields_node is not None:
                for fld in fields_node.child_lists("field"):
                    name_node = fld.first_child("name")
                    if name_node is not None and len(name_node.children) >= 2:
                        fname = name_node.children[1].value
                        # Value is either trailing string/atom in `(field (name "MPN") "TLV70033DDCR")`
                        fval = ""
                        for sub in fld.children[1:]:
                            if sub.kind in {"string", "atom"}:
                                fval = sub.value
                                break
                        fields[fname] = fval
            # Also support `(property (name "MPN") (value "..."))` emitted by newer KiCad 9/10 netlists
            for prop in comp.child_lists("property"):
                pname = _attr_value(prop, "name")
                pval = _attr_value(prop, "value")
                if pname:
                    fields[pname] = pval

            libsource = ""
            libsrc_node = comp.first_child("libsource")
            if libsrc_node is not None:
                lib = _attr_value(libsrc_node, "lib")
                part = _attr_value(libsrc_node, "part")
                libsource = f"{lib}:{part}" if lib or part else ""

            components[ref] = {
                "ref": ref,
                "value": _child_scalar(comp, "value"),
                "footprint": _child_scalar(comp, "footprint"),
                "datasheet": _child_scalar(comp, "datasheet"),
                "description": _child_scalar(comp, "description") or fields.get("Description", ""),
                "libsource": libsource,
                "fields": fields,
            }

    libparts: dict[tuple[str, str], dict[str, dict[str, str]]] = {}
    libparts_node = root.first_child("libparts")
    if libparts_node is not None:
        for lp in libparts_node.child_lists("libpart"):
            lib = _attr_value(lp, "lib")
            part = _attr_value(lp, "part")
            pins: dict[str, dict[str, str]] = {}
            pins_node = lp.first_child("pins")
            if pins_node is not None:
                for pin in pins_node.child_lists("pin"):
                    pnum = _attr_value(pin, "num")
                    if pnum:
                        pins[pnum] = {
                            "name": _attr_value(pin, "name"),
                            "type": _attr_value(pin, "type"),
                        }
            libparts[(lib, part)] = pins

    nets: dict[str, list[dict[str, str]]] = {}
    nets_node = root.first_child("nets")
    if nets_node is not None:
        for net in nets_node.child_lists("net"):
            net_name = _attr_value(net, "name")
            nodes: list[dict[str, str]] = []
            for nd in net.child_lists("node"):
                nodes.append(
                    {
                        "ref": _attr_value(nd, "ref"),
                        "pin": _attr_value(nd, "pin"),
                        "pinfunction": _attr_value(nd, "pinfunction"),
                        "pintype": _attr_value(nd, "pintype"),
                    }
                )
            nets[net_name] = nodes

    return ParsedNetlist(components=components, libparts=libparts, nets=nets)


def canonicalize_netlist(netlist_text: str) -> dict[str, Any]:
    """Produce a deterministic canonical connectivity representation from a KiCad netlist."""
    parsed = parse_kicad_sexpr_netlist(netlist_text)
    canonical_components = {
        ref: {
            "footprint": comp["footprint"],
            "libsource": comp["libsource"],
        }
        for ref, comp in sorted(parsed.components.items())
    }
    canonical_nets = {
        net_name: sorted((node["ref"], node["pin"]) for node in nodes)
        for net_name, nodes in sorted(parsed.nets.items())
    }
    return {
        "components": canonical_components,
        "nets": canonical_nets,
    }


def compare_canonical_netlists(
    baseline_netlist_text: str,
    post_netlist_text: str,
    *,
    target_ref: str | None = None,
) -> NetlistDiffResult:
    """Compare baseline and post-change canonical netlists with 100% connectivity & footprint strictness."""
    base_parsed = parse_kicad_sexpr_netlist(baseline_netlist_text)
    post_parsed = parse_kicad_sexpr_netlist(post_netlist_text)

    base_refs = set(base_parsed.components.keys())
    post_refs = set(post_parsed.components.keys())
    added_components = tuple(sorted(post_refs - base_refs))
    removed_components = tuple(sorted(base_refs - post_refs))

    footprint_changes: dict[str, tuple[str, str]] = {}
    non_target_changes: dict[str, dict[str, tuple[Any, Any]]] = {}

    for ref in sorted(base_refs & post_refs):
        b_comp = base_parsed.components[ref]
        p_comp = post_parsed.components[ref]
        if b_comp["footprint"] != p_comp["footprint"]:
            footprint_changes[ref] = (b_comp["footprint"], p_comp["footprint"])
        if target_ref is not None and ref != target_ref:
            diffs: dict[str, tuple[Any, Any]] = {}
            for key in ("value", "footprint", "datasheet", "libsource", "fields"):
                if b_comp[key] != p_comp[key]:
                    diffs[key] = (b_comp[key], p_comp[key])
            if diffs:
                non_target_changes[ref] = diffs

    base_canon = canonicalize_netlist(baseline_netlist_text)
    post_canon = canonicalize_netlist(post_netlist_text)
    net_changes: dict[str, dict[str, list[tuple[str, str]]]] = {}

    all_nets = sorted(set(base_canon["nets"].keys()) | set(post_canon["nets"].keys()))
    for net_name in all_nets:
        b_nodes = set(base_canon["nets"].get(net_name, []))
        p_nodes = set(post_canon["nets"].get(net_name, []))
        if b_nodes != p_nodes:
            net_changes[net_name] = {
                "added": sorted(p_nodes - b_nodes),
                "removed": sorted(b_nodes - p_nodes),
            }

    equal = not (
        added_components
        or removed_components
        or footprint_changes
        or net_changes
        or non_target_changes
    )
    if equal:
        summary = "Canonical netlists are 100% electrically and physically identical."
    else:
        reasons: list[str] = []
        if added_components:
            reasons.append(f"added components={list(added_components)}")
        if removed_components:
            reasons.append(f"removed components={list(removed_components)}")
        if footprint_changes:
            reasons.append(f"footprint changes={footprint_changes}")
        if net_changes:
            reasons.append(f"net connectivity changes={list(net_changes.keys())}")
        if non_target_changes:
            reasons.append(f"non-target component changes={list(non_target_changes.keys())}")
        summary = "Canonical netlist mismatch: " + "; ".join(reasons)

    return NetlistDiffResult(
        equal=equal,
        added_components=added_components,
        removed_components=removed_components,
        footprint_changes=footprint_changes,
        net_changes=net_changes,
        non_target_changes=non_target_changes,
        summary=summary,
    )


def parse_bom_csv(bom_text: str) -> dict[str, dict[str, str]]:
    """Parse a KiCad BOM CSV export into a mapping keyed by Reference designator."""
    reader = csv.DictReader(io.StringIO(bom_text))
    by_ref: dict[str, dict[str, str]] = {}
    for row in reader:
        normalized = {str(k).strip(): str(v).strip() for k, v in row.items() if k is not None}
        raw_refs = normalized.get("Reference") or normalized.get("Refs") or normalized.get("Designator") or ""
        for ref in [part.strip() for part in raw_refs.split(",") if part.strip()]:
            by_ref[ref] = normalized
    return by_ref


def diff_bom_csv(baseline_bom_text: str, post_bom_text: str) -> tuple[str, list[dict[str, Any]]]:
    """Produce a unified BOM diff and structured per-reference field changes."""
    unified = "".join(
        difflib.unified_diff(
            baseline_bom_text.splitlines(keepends=True),
            post_bom_text.splitlines(keepends=True),
            fromfile="a/bom_baseline.csv",
            tofile="b/bom_post.csv",
        )
    )
    base_rows = parse_bom_csv(baseline_bom_text)
    post_rows = parse_bom_csv(post_bom_text)
    changes: list[dict[str, Any]] = []
    for ref in sorted(set(base_rows.keys()) | set(post_rows.keys())):
        b_row = base_rows.get(ref, {})
        p_row = post_rows.get(ref, {})
        if b_row != p_row:
            field_diffs = {
                k: {"before": b_row.get(k, ""), "after": p_row.get(k, "")}
                for k in sorted(set(b_row.keys()) | set(p_row.keys()))
                if b_row.get(k, "") != p_row.get(k, "")
            }
            changes.append({"ref": ref, "changes": field_diffs})
    return unified, changes


def _read_schematic_symbol_metadata(schematic_path: Path) -> dict[str, dict[str, str]]:
    """Read-only lookup of top-level symbol properties directly from `.kicad_sch`."""
    roots = parse_sexpr(schematic_path.read_text(encoding="utf-8"))
    if not roots or roots[0].tag != "kicad_sch":
        return {}
    by_ref: dict[str, dict[str, str]] = {}
    for sym in find_placed_symbols(roots[0]):
        props = get_symbol_properties(sym)
        ref = props.get("Reference", "")
        if ref:
            by_ref[ref] = props
    return by_ref


def _extract_lib_symbol_pins(root: SExprNode) -> dict[str, dict[str, dict[str, Any]]]:
    """Extract pin definitions (number, name, type, local xy) from `(lib_symbols ...)`."""
    lib_pins: dict[str, dict[str, dict[str, Any]]] = {}
    lib_symbols = root.first_child("lib_symbols")
    if lib_symbols is None:
        return lib_pins
    for sym in lib_symbols.child_lists("symbol"):
        if len(sym.children) < 2:
            continue
        lib_id = sym.children[1].value
        pins: dict[str, dict[str, Any]] = {}
        for sub_sym in sym.child_lists("symbol"):
            for pin in sub_sym.child_lists("pin"):
                ptype = pin.children[1].value if len(pin.children) > 1 else "passive"
                at_node = pin.first_child("at")
                px = float(at_node.children[1].value) if at_node and len(at_node.children) >= 3 else 0.0
                py = float(at_node.children[2].value) if at_node and len(at_node.children) >= 3 else 0.0
                name_node = pin.first_child("name")
                num_node = pin.first_child("number")
                pname = name_node.children[1].value if name_node and len(name_node.children) >= 2 else ""
                pnum = num_node.children[1].value if num_node and len(num_node.children) >= 2 else ""
                if pnum:
                    pins[pnum] = {"name": pname, "type": ptype, "x": px, "y": py}
        lib_pins[lib_id] = pins
    return lib_pins


def derive_offline_netlist_and_bom(schematic_path: Path) -> tuple[str, str]:
    """Derive a KiCad-compatible S-expression netlist and BOM CSV directly from `.kicad_sch`.

    Used ONLY when offline fallback is explicitly enabled and `kicad-cli` is unavailable.
    Resolves wire connectivity and net labels from exact schematic coordinates.
    """
    roots = parse_sexpr(schematic_path.read_text(encoding="utf-8"))
    if len(roots) != 1 or roots[0].tag != "kicad_sch":
        raise ValueError(f"Invalid KiCad schematic: {schematic_path}")
    root = roots[0]
    lib_pins = _extract_lib_symbol_pins(root)

    def _pt(x: float, y: float) -> tuple[int, int]:
        return (round(x * 1000), round(y * 1000))

    # Union-Find over geometric points connected by wires
    parent: dict[tuple[int, int], tuple[int, int]] = {}

    def _find(p: tuple[int, int]) -> tuple[int, int]:
        parent.setdefault(p, p)
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    def _union(a: tuple[int, int], b: tuple[int, int]) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    # Collect wire segments and connect endpoints + colinear points on segments
    wire_segments: list[tuple[tuple[int, int], tuple[int, int]]] = []
    for wire in root.child_lists("wire"):
        pts = wire.first_child("pts")
        if pts is None:
            continue
        xys = pts.child_lists("xy")
        if len(xys) >= 2:
            p1 = _pt(float(xys[0].children[1].value), float(xys[0].children[2].value))
            p2 = _pt(float(xys[1].children[1].value), float(xys[1].children[2].value))
            _union(p1, p2)
            wire_segments.append((p1, p2))

    def _point_on_segment(p: tuple[int, int], a: tuple[int, int], b: tuple[int, int]) -> bool:
        if a[0] == b[0] == p[0] and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]):
            return True
        return a[1] == b[1] == p[1] and min(a[0], b[0]) <= p[0] <= max(a[0], b[0])

    def _attach_point(p: tuple[int, int]) -> None:
        _find(p)
        for a, b in wire_segments:
            if _point_on_segment(p, a, b):
                _union(p, a)

    # Labels
    label_points: list[tuple[str, tuple[int, int]]] = []
    for tag in ("label", "global_label", "hierarchical_label"):
        for lbl in root.child_lists(tag):
            if len(lbl.children) < 2:
                continue
            lname = lbl.children[1].value
            at_node = lbl.first_child("at")
            if at_node is not None and len(at_node.children) >= 3:
                pt = _pt(float(at_node.children[1].value), float(at_node.children[2].value))
                _attach_point(pt)
                label_points.append((lname, pt))

    # Placed symbols and their pins
    placed_comps: list[dict[str, Any]] = []
    pin_attachments: list[tuple[tuple[int, int], dict[str, str]]] = []
    for sym in find_placed_symbols(root):
        props = get_symbol_properties(sym)
        ref = props.get("Reference", "")
        if not ref or ref.startswith("#"):
            continue
        lib_id_node = sym.first_child("lib_id")
        lib_id = lib_id_node.children[1].value if lib_id_node and len(lib_id_node.children) >= 2 else ""
        at_node = sym.first_child("at")
        sx = float(at_node.children[1].value) if at_node and len(at_node.children) >= 3 else 0.0
        sy = float(at_node.children[2].value) if at_node and len(at_node.children) >= 3 else 0.0
        placed_comps.append({"ref": ref, "lib_id": lib_id, "props": props})
        for pnum, pinfo in sorted(lib_pins.get(lib_id, {}).items()):
            # KiCad transforms library Y-up to schematic Y-down for angle=0
            pin_pt = _pt(sx + pinfo["x"], sy - pinfo["y"])
            _attach_point(pin_pt)
            pin_attachments.append(
                (
                    pin_pt,
                    {
                        "ref": ref,
                        "pin": pnum,
                        "pinfunction": pinfo["name"],
                        "pintype": pinfo["type"],
                    },
                )
            )

    root_to_name: dict[tuple[int, int], str] = {}
    for lname, pt in label_points:
        root_to_name[_find(pt)] = lname

    nets_by_name: dict[str, list[dict[str, str]]] = {}
    for pt, node_info in pin_attachments:
        if node_info["pintype"] == "no_connect":
            continue
        r = _find(pt)
        net_name = root_to_name.get(r)
        if net_name:
            nets_by_name.setdefault(net_name, []).append(node_info)

    # Render KiCad S-expression netlist
    lines = ['(export (version "E")', "  (components"]
    for comp in sorted(placed_comps, key=lambda c: c["ref"]):
        props = comp["props"]
        lib, _, part = comp["lib_id"].partition(":")
        lines.append(f'    (comp (ref "{comp["ref"]}")')
        lines.append(f'      (value "{props.get("Value", "")}")')
        lines.append(f'      (footprint "{props.get("Footprint", "")}")')
        lines.append(f'      (datasheet "{props.get("Datasheet", "")}")')
        lines.append(f'      (description "{props.get("Description", "")}")')
        lines.append("      (fields")
        for fname in ("MPN", "Manufacturer", "Package", "Description"):
            if fname in props:
                lines.append(f'        (field (name "{fname}") "{props[fname]}")')
        lines.append("      )")
        lines.append(f'      (libsource (lib "{lib}") (part "{part}"))')
        lines.append("    )")
    lines.append("  )")

    lines.append("  (libparts")
    for lib_id, pins in sorted(lib_pins.items()):
        lib, _, part = lib_id.partition(":")
        lines.append(f'    (libpart (lib "{lib}") (part "{part}")')
        lines.append("      (pins")
        for pnum, pinfo in sorted(pins.items()):
            lines.append(
                f'        (pin (num "{pnum}") (name "{pinfo["name"]}") (type "{pinfo["type"]}"))'
            )
        lines.append("      )")
        lines.append("    )")
    lines.append("  )")

    lines.append("  (nets")
    for idx, (net_name, nodes) in enumerate(sorted(nets_by_name.items()), start=1):
        lines.append(f'    (net (code "{idx}") (name "{net_name}")')
        for nd in sorted(nodes, key=lambda n: (n["ref"], n["pin"])):
            lines.append(
                f'      (node (ref "{nd["ref"]}") (pin "{nd["pin"]}") '
                f'(pinfunction "{nd["pinfunction"]}") (pintype "{nd["pintype"]}"))'
            )
        lines.append("    )")
    lines.append("  )")
    lines.append(")")
    netlist_text = "\n".join(lines) + "\n"

    # Render BOM CSV
    buf = io.StringIO()
    fieldnames = ["Reference", "Value", "Footprint", "MPN", "Manufacturer", "Package", "Datasheet", "Description", "Qty"]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for comp in sorted(placed_comps, key=lambda c: c["ref"]):
        props = comp["props"]
        writer.writerow(
            {
                "Reference": comp["ref"],
                "Value": props.get("Value", ""),
                "Footprint": props.get("Footprint", ""),
                "MPN": props.get("MPN", ""),
                "Manufacturer": props.get("Manufacturer", ""),
                "Package": props.get("Package", ""),
                "Datasheet": props.get("Datasheet", ""),
                "Description": props.get("Description", ""),
                "Qty": "1",
            }
        )
    return netlist_text, buf.getvalue()


class KiCadContextExtractor:
    """Read-only context extractor populating `KiCadContext` via KiCad 10 CLI."""

    def __init__(
        self,
        cli_runner: KiCadCliRunner | None = None,
        *,
        allow_offline_fallback: bool = False,
    ) -> None:
        self.cli_runner = cli_runner or KiCadCliRunner()
        self.allow_offline_fallback = allow_offline_fallback

    def extract(
        self,
        project_dir: Path,
        target_ref: str,
        *,
        output_dir: Path | None = None,
        run_id: str | None = None,
    ) -> KiCadContext:
        """Extract `KiCadContext` without modifying a single byte in `project_dir`."""
        files = discover_project_files(project_dir)
        original_hashes = compute_project_sha256_map(files.project_dir)

        work_out = (
            output_dir.resolve()
            if output_dir is not None
            else Path(tempfile.mkdtemp(prefix="pinproof_kicad_ctx_"))
        )
        work_out.mkdir(parents=True, exist_ok=True)

        netlist_path = work_out / f"{files.schematic_file.stem}.net"
        bom_path = work_out / f"{files.schematic_file.stem}_bom.csv"
        erc_path = work_out / "erc_baseline.json"
        drc_path = work_out / "drc_baseline.json"

        use_cli = self.cli_runner.is_available()
        if use_cli:
            self.cli_runner.export_netlist(files.schematic_file, netlist_path, run_id=run_id)
            self.cli_runner.export_bom(files.schematic_file, bom_path, run_id=run_id)
            self.cli_runner.run_erc(files.schematic_file, erc_path, run_id=run_id)
            if files.pcb_file is not None:
                self.cli_runner.run_drc(files.pcb_file, drc_path, run_id=run_id, schematic_parity=True)
        elif self.allow_offline_fallback:
            net_text, bom_text = derive_offline_netlist_and_bom(files.schematic_file)
            netlist_path.write_text(net_text, encoding="utf-8")
            bom_path.write_text(bom_text, encoding="utf-8")
            erc_path.write_text(
                json.dumps({"source": files.schematic_file.name, "mode": "offline_fallback", "sheets": []}),
                encoding="utf-8",
            )
            if files.pcb_file is not None:
                drc_path.write_text(
                    json.dumps(
                        {
                            "source": files.pcb_file.name,
                            "mode": "offline_fallback",
                            "violations": [],
                            "unconnected_items": [],
                            "schematic_parity": [],
                        }
                    ),
                    encoding="utf-8",
                )
        else:
            # Trigger clear KiCadCliNotFoundError
            self.cli_runner.resolve_binary()

        parsed_netlist = parse_kicad_sexpr_netlist(netlist_path.read_text(encoding="utf-8"))
        bom_by_ref = parse_bom_csv(bom_path.read_text(encoding="utf-8"))
        sch_props_by_ref = _read_schematic_symbol_metadata(files.schematic_file)

        if target_ref not in parsed_netlist.components:
            raise KiCadCliError(
                f"Target reference '{target_ref}' not found in exported netlist for {files.schematic_file}."
            )

        target_comp = parsed_netlist.components[target_ref]
        target_bom = bom_by_ref.get(target_ref, {})
        target_sch = sch_props_by_ref.get(target_ref, {})

        target_mpn = (
            target_comp["fields"].get("MPN")
            or target_bom.get("MPN")
            or target_sch.get("MPN")
            or target_comp["value"]
            or target_bom.get("Value", "")
        )
        footprint = (
            target_comp["footprint"]
            or target_bom.get("Footprint")
            or target_sch.get("Footprint", "")
        )
        package_code = (
            target_comp["fields"].get("Package")
            or target_bom.get("Package")
            or target_sch.get("Package", "")
        )

        # Build pin_map from libparts first (ensuring NC / unconnected pins are included)
        pin_map: dict[str, str] = {}
        lib_name, _, part_name = target_comp["libsource"].partition(":")
        if (lib_name, part_name) in parsed_netlist.libparts:
            for pnum, pinfo in parsed_netlist.libparts[(lib_name, part_name)].items():
                pin_map[pnum] = pinfo["name"]

        # Map connected nets from netlist nodes
        connected_nets: dict[str, str] = {}
        target_signal_nets: set[str] = set()
        for net_name, nodes in parsed_netlist.nets.items():
            for nd in nodes:
                if nd["ref"] == target_ref:
                    pnum = nd["pin"]
                    connected_nets[pnum] = net_name
                    if nd["pinfunction"]:
                        pin_map[pnum] = nd["pinfunction"]
                    if net_name and net_name.upper() not in _GROUND_NET_NAMES:
                        target_signal_nets.add(net_name)

        # Mark unconnected / NC pins cleanly
        for pnum, pfunc in pin_map.items():
            if pnum not in connected_nets:
                connected_nets[pnum] = "NC" if pfunc.upper() == "NC" else "UNCONNECTED"

        # Sort pin maps deterministically by numeric pin order when numeric
        def _pin_sort_key(item: tuple[str, str]) -> tuple[int, str]:
            return (0, f"{int(item[0]):06d}") if item[0].isdigit() else (1, item[0])

        sorted_pin_map = dict(sorted(pin_map.items(), key=_pin_sort_key))
        sorted_connected_nets = dict(sorted(connected_nets.items(), key=_pin_sort_key))

        # Discover adjacent capacitors connected to any non-GND net shared with target_ref
        adjacent_caps: list[AdjacentComponent] = []
        seen_cap_net: set[tuple[str, str]] = set()
        for net_name in sorted(target_signal_nets):
            for nd in parsed_netlist.nets.get(net_name, []):
                ref = nd["ref"]
                if ref == target_ref or not ref.upper().startswith("C"):
                    continue
                if (ref, net_name) in seen_cap_net:
                    continue
                seen_cap_net.add((ref, net_name))
                comp = parsed_netlist.components.get(ref, {})
                bom_row = bom_by_ref.get(ref, {})
                sch_row = sch_props_by_ref.get(ref, {})
                cap_value = comp.get("value") or bom_row.get("Value") or sch_row.get("Value", "")
                cap_mpn = (
                    comp.get("fields", {}).get("MPN")
                    or bom_row.get("MPN")
                    or sch_row.get("MPN", "")
                )
                adjacent_caps.append(
                    AdjacentComponent(
                        ref=ref,
                        value=cap_value,
                        mpn=cap_mpn,
                        net=net_name,
                    )
                )

        # Verify read-only invariant: original KiCad files must be byte-identical
        unchanged, _ = verify_project_sha256_unchanged(files.project_dir, original_hashes)
        if not unchanged:
            raise KiCadCliError(
                f"Read-only invariant violated: original project files changed during context extraction in {files.project_dir}"
            )

        return KiCadContext(
            project_dir=str(files.project_dir),
            target_ref=target_ref,
            target_mpn=target_mpn,
            package_code=package_code,
            footprint=footprint,
            pin_map=sorted_pin_map,
            connected_nets=sorted_connected_nets,
            adjacent_caps=adjacent_caps,
            baseline_erc_path=str(erc_path),
            baseline_drc_path=str(drc_path) if files.pcb_file is not None else "",
            baseline_netlist_path=str(netlist_path),
            original_sha256_map=original_hashes,
        )
