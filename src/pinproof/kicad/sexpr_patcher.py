"""Lossless, span-preserving KiCad 10 S-expression metadata-only patcher.

Guarantees:
1. Only allowlisted metadata properties (`Value`, `MPN`, `Manufacturer`, `Datasheet`, `Description`)
   may be modified on the exact target top-level symbol instance.
2. Uses exact character-offset splicing so all formatting, whitespace, coordinates, UUIDs, wires,
   junctions, labels, other symbols, and `(lib_symbols ...)` definitions remain byte-for-byte
   identical.
3. Re-parses both original and patched documents to structurally verify zero unintended mutations
   before returning a `PatchResult`.
"""

from __future__ import annotations

import difflib
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ALLOWLISTED_METADATA_FIELDS: frozenset[str] = frozenset(
    {"Value", "MPN", "Manufacturer", "Datasheet", "Description"}
)

_PRESERVED_ROOT_TAGS: frozenset[str] = frozenset(
    {
        "version",
        "generator",
        "generator_version",
        "uuid",
        "paper",
        "title_block",
        "lib_symbols",
        "wire",
        "bus",
        "bus_entry",
        "junction",
        "no_connect",
        "label",
        "global_label",
        "hierarchical_label",
        "sheet",
        "sheet_instances",
        "text",
        "polyline",
    }
)

_PRESERVED_SYMBOL_CHILD_TAGS: frozenset[str] = frozenset(
    {
        "lib_id",
        "at",
        "unit",
        "exclude_from_sim",
        "in_bom",
        "on_board",
        "dnp",
        "uuid",
        "pin",
        "instances",
        "mirror",
    }
)


class SExprPatchError(ValueError):
    """Base error for lossless S-expression parsing or patching failures."""


class DisallowedFieldPatchError(SExprPatchError):
    """Raised when an attempt is made to patch a field outside the strict metadata allowlist."""


class SymbolNotFoundError(SExprPatchError):
    """Raised when the target symbol Reference cannot be located in the schematic."""


@dataclass(frozen=True)
class SExprNode:
    """Span-annotated S-expression AST node preserving exact offsets in the source text."""

    kind: Literal["list", "atom", "string"]
    start: int
    end: int
    value: str
    children: tuple[SExprNode, ...] = ()

    @property
    def tag(self) -> str:
        """Return the head atom/string of a list node, or empty string for non-lists."""
        if self.kind == "list" and self.children and self.children[0].kind in {"atom", "string"}:
            return self.children[0].value
        return ""

    def child_lists(self, tag: str | None = None) -> list[SExprNode]:
        """Return direct child list nodes, optionally filtered by head tag."""
        if self.kind != "list":
            return []
        result = [child for child in self.children if child.kind == "list"]
        if tag is not None:
            return [child for child in result if child.tag == tag]
        return result

    def first_child(self, tag: str) -> SExprNode | None:
        """Return the first direct child list matching `tag`, or None."""
        matches = self.child_lists(tag)
        return matches[0] if matches else None

    def raw_slice(self, source: str) -> str:
        """Return the exact raw substring of this node from `source`."""
        return source[self.start : self.end]


@dataclass(frozen=True)
class PatchResult:
    """Result of a verified lossless metadata-only patch."""

    target_ref: str
    original_text: str
    patched_text: str
    original_sha256: str
    patched_sha256: str
    changed_fields: dict[str, tuple[str | None, str]]
    unified_diff: str
    lines_changed: int


def escape_sexpr_string(value: str) -> str:
    """Validate and format a Python string as a KiCad S-expression double-quoted literal."""
    if not isinstance(value, str):
        raise SExprPatchError(f"Metadata value must be a string, got {type(value).__name__}")
    if any(ch in value for ch in ("\x00", "\r", "\n")):
        raise SExprPatchError(f"Control characters or newlines are forbidden in S-expr value: {value!r}")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def parse_sexpr(text: str) -> list[SExprNode]:
    """Parse KiCad S-expression text into span-annotated `SExprNode` trees."""
    n = len(text)
    pos = 0
    stack: list[tuple[int, list[SExprNode]]] = []
    roots: list[SExprNode] = []

    def _emit(node: SExprNode) -> None:
        if stack:
            stack[-1][1].append(node)
        else:
            roots.append(node)

    while pos < n:
        ch = text[pos]
        if ch.isspace():
            pos += 1
            continue
        if ch == "#" and not stack:
            # Skip line comments if present outside lists
            nl = text.find("\n", pos)
            pos = n if nl == -1 else nl + 1
            continue
        if ch == "(":
            stack.append((pos, []))
            pos += 1
            continue
        if ch == ")":
            if not stack:
                raise SExprPatchError(f"Unexpected closing parenthesis at offset {pos}")
            start_pos, children = stack.pop()
            node = SExprNode(
                kind="list",
                start=start_pos,
                end=pos + 1,
                value="",
                children=tuple(children),
            )
            _emit(node)
            pos += 1
            continue
        if ch == '"':
            start_pos = pos
            pos += 1
            chars: list[str] = []
            closed = False
            while pos < n:
                c = text[pos]
                if c == "\\":
                    if pos + 1 >= n:
                        raise SExprPatchError(f"Unterminated escape sequence at offset {pos}")
                    nxt = text[pos + 1]
                    if nxt == "n":
                        chars.append("\n")
                    elif nxt == "t":
                        chars.append("\t")
                    elif nxt == "r":
                        chars.append("\r")
                    else:
                        chars.append(nxt)
                    pos += 2
                    continue
                if c == '"':
                    pos += 1
                    closed = True
                    break
                chars.append(c)
                pos += 1
            if not closed:
                raise SExprPatchError(f"Unterminated string literal starting at offset {start_pos}")
            _emit(
                SExprNode(
                    kind="string",
                    start=start_pos,
                    end=pos,
                    value="".join(chars),
                )
            )
            continue

        # Unquoted atom
        start_pos = pos
        while pos < n and not text[pos].isspace() and text[pos] not in '()"':
            pos += 1
        atom_val = text[start_pos:pos]
        _emit(SExprNode(kind="atom", start=start_pos, end=pos, value=atom_val))

    if stack:
        open_pos = stack[-1][0]
        raise SExprPatchError(f"Unclosed parenthesis starting at offset {open_pos}")

    return roots


def _get_kicad_sch_root(text: str) -> SExprNode:
    nodes = parse_sexpr(text)
    if len(nodes) != 1 or nodes[0].kind != "list" or nodes[0].tag != "kicad_sch":
        raise SExprPatchError("Input document is not a valid KiCad schematic `(kicad_sch ...)`")
    return nodes[0]


def find_placed_symbols(root: SExprNode) -> list[SExprNode]:
    """Return top-level placed `(symbol ...)` instances, excluding `(lib_symbols ...)`."""
    return root.child_lists("symbol")


def get_symbol_property_nodes(symbol_node: SExprNode) -> dict[str, SExprNode]:
    """Return mapping of property name -> `(property ...)` SExprNode on a symbol."""
    props: dict[str, SExprNode] = {}
    for prop in symbol_node.child_lists("property"):
        if len(prop.children) >= 3 and prop.children[1].kind in {"string", "atom"}:
            prop_name = prop.children[1].value
            props[prop_name] = prop
    return props


def get_symbol_properties(symbol_node: SExprNode) -> dict[str, str]:
    """Return mapping of property name -> value string on a symbol."""
    props: dict[str, str] = {}
    for prop_name, prop_node in get_symbol_property_nodes(symbol_node).items():
        props[prop_name] = prop_node.children[2].value
    return props


def _find_target_symbol(root: SExprNode, target_ref: str) -> SExprNode:
    matches: list[SExprNode] = []
    for sym in find_placed_symbols(root):
        props = get_symbol_properties(sym)
        if props.get("Reference") == target_ref:
            matches.append(sym)
    if not matches:
        raise SymbolNotFoundError(f"Target symbol Reference '{target_ref}' not found in schematic.")
    if len(matches) > 1:
        raise SExprPatchError(
            f"Ambiguous schematic: found {len(matches)} top-level symbols for Reference '{target_ref}'."
        )
    return matches[0]


def _infer_line_indent(text: str, offset: int) -> str:
    line_start = text.rfind("\n", 0, offset)
    if line_start == -1:
        line_start = 0
    else:
        line_start += 1
    prefix = text[line_start:offset]
    indent_chars: list[str] = []
    for ch in prefix:
        if ch in (" ", "\t"):
            indent_chars.append(ch)
        else:
            break
    return "".join(indent_chars)


def _format_new_property_block(
    field_name: str,
    new_value: str,
    symbol_node: SExprNode,
    indent: str,
) -> str:
    """Format a hidden KiCad 10 `(property ...)` block when an allowlisted field is newly added."""
    at_node = symbol_node.first_child("at")
    if at_node is not None and len(at_node.children) >= 3:
        x_val = at_node.children[1].value
        y_val = at_node.children[2].value
    else:
        x_val, y_val = "0", "0"

    unit_indent = "\t" if "\t" in indent else "  "
    i1 = indent + unit_indent
    i2 = i1 + unit_indent
    i3 = i2 + unit_indent
    escaped_name = escape_sexpr_string(field_name)
    escaped_val = escape_sexpr_string(new_value)
    return (
        f"\n{indent}(property {escaped_name} {escaped_val}\n"
        f"{i1}(at {x_val} {y_val} 0)\n"
        f"{i1}(effects\n"
        f"{i2}(font\n"
        f"{i3}(size 1.27 1.27)\n"
        f"{i2})\n"
        f"{i2}(hide yes)\n"
        f"{i1})\n"
        f"{indent})"
    )


def verify_lossless_patch(
    original_text: str,
    patched_text: str,
    target_ref: str,
    requested_updates: Mapping[str, str],
) -> None:
    """Structurally verify that ONLY allowlisted metadata on `target_ref` changed."""
    orig_root = _get_kicad_sch_root(original_text)
    new_root = _get_kicad_sch_root(patched_text)

    if len(orig_root.children) != len(new_root.children):
        raise SExprPatchError("Lossless invariant violated: top-level schematic element count changed.")

    for orig_child, new_child in zip(orig_root.children, new_root.children, strict=True):
        if orig_child.kind != new_child.kind or orig_child.tag != new_child.tag:
            raise SExprPatchError(
                f"Lossless invariant violated: structural element changed ({orig_child.tag} -> {new_child.tag})."
            )

        if orig_child.kind != "list":
            if orig_child.raw_slice(original_text) != new_child.raw_slice(patched_text):
                raise SExprPatchError("Lossless invariant violated: top-level atom modified.")
            continue

        if orig_child.tag in _PRESERVED_ROOT_TAGS:
            if orig_child.raw_slice(original_text) != new_child.raw_slice(patched_text):
                raise SExprPatchError(
                    f"Lossless invariant violated: preserved schematic section '({orig_child.tag} ...)' was modified."
                )
            continue

        if orig_child.tag == "symbol":
            orig_props = get_symbol_properties(orig_child)
            ref = orig_props.get("Reference", "")
            if ref != target_ref:
                if orig_child.raw_slice(original_text) != new_child.raw_slice(patched_text):
                    raise SExprPatchError(
                        f"Lossless invariant violated: non-target symbol '{ref}' was modified."
                    )
                continue

            # Target symbol checks: non-property children must be byte-for-byte identical
            orig_non_props = [c for c in orig_child.children if not (c.kind == "list" and c.tag == "property")]
            new_non_props = [c for c in new_child.children if not (c.kind == "list" and c.tag == "property")]
            if len(orig_non_props) != len(new_non_props):
                raise SExprPatchError("Lossless invariant violated: target symbol structure changed.")
            for oc, nc in zip(orig_non_props, new_non_props, strict=True):
                if oc.raw_slice(original_text) != nc.raw_slice(patched_text):
                    raise SExprPatchError(
                        f"Lossless invariant violated: target symbol child '{oc.tag}' was modified."
                    )

            # Property checks: non-updated properties must be byte-for-byte identical
            orig_prop_nodes = get_symbol_property_nodes(orig_child)
            new_prop_nodes = get_symbol_property_nodes(new_child)

            for prop_name, new_prop_node in new_prop_nodes.items():
                if prop_name in requested_updates:
                    if prop_name not in ALLOWLISTED_METADATA_FIELDS:
                        raise DisallowedFieldPatchError(f"Field '{prop_name}' is not allowlisted.")
                    actual_val = new_prop_node.children[2].value
                    if actual_val != requested_updates[prop_name]:
                        raise SExprPatchError(
                            f"Patched property '{prop_name}' mismatch: expected "
                            f"{requested_updates[prop_name]!r}, got {actual_val!r}."
                        )
                    # If property existed before, verify its formatting/coords/effects are untouched
                    if prop_name in orig_prop_nodes:
                        orig_prop = orig_prop_nodes[prop_name]
                        if len(orig_prop.children) != len(new_prop_node.children):
                            raise SExprPatchError(
                                f"Property '{prop_name}' sub-elements changed unexpectedly."
                            )
                        for idx, (op_child, np_child) in enumerate(
                            zip(orig_prop.children, new_prop_node.children, strict=True)
                        ):
                            if idx == 2:
                                continue
                            if op_child.raw_slice(original_text) != np_child.raw_slice(patched_text):
                                raise SExprPatchError(
                                    f"Property '{prop_name}' metadata layout/effects altered."
                                )
                else:
                    if prop_name not in orig_prop_nodes:
                        raise SExprPatchError(
                            f"Lossless invariant violated: unexpected property '{prop_name}' added."
                        )
                    if orig_prop_nodes[prop_name].raw_slice(original_text) != new_prop_node.raw_slice(
                        patched_text
                    ):
                        raise SExprPatchError(
                            f"Lossless invariant violated: non-requested property '{prop_name}' modified."
                        )


def patch_schematic_metadata(
    schematic_text: str,
    target_ref: str,
    updates: Mapping[str, str],
    *,
    filename: str = "schematic.kicad_sch",
) -> PatchResult:
    """Apply a lossless, metadata-only patch to `target_ref` in a KiCad 10 `.kicad_sch` string."""
    if not updates:
        raise SExprPatchError("At least one allowlisted metadata field update must be specified.")

    disallowed = sorted(set(updates.keys()) - ALLOWLISTED_METADATA_FIELDS)
    if disallowed:
        raise DisallowedFieldPatchError(
            f"Refusing to patch non-allowlisted fields: {disallowed}. "
            f"Allowed fields: {sorted(ALLOWLISTED_METADATA_FIELDS)}."
        )

    for field_name, val in updates.items():
        if not isinstance(val, str) or not val.strip():
            raise SExprPatchError(f"Metadata field '{field_name}' must be a non-empty string.")
        # Validate string escapability upfront
        escape_sexpr_string(val)

    root = _get_kicad_sch_root(schematic_text)
    target_symbol = _find_target_symbol(root, target_ref)
    prop_nodes = get_symbol_property_nodes(target_symbol)

    # Collect surgical (start, end, replacement) span edits
    edits: list[tuple[int, int, str]] = []
    changed_fields: dict[str, tuple[str | None, str]] = {}
    insert_blocks: list[str] = []

    all_prop_list = target_symbol.child_lists("property")
    if not all_prop_list:
        raise SExprPatchError(f"Target symbol '{target_ref}' has no `(property ...)` entries.")
    last_prop = all_prop_list[-1]
    prop_indent = _infer_line_indent(schematic_text, last_prop.start)

    for field_name, new_val in updates.items():
        if field_name in prop_nodes:
            prop_node = prop_nodes[field_name]
            val_node = prop_node.children[2]
            old_val = val_node.value
            if old_val != new_val:
                edits.append((val_node.start, val_node.end, escape_sexpr_string(new_val)))
                changed_fields[field_name] = (old_val, new_val)
        else:
            insert_blocks.append(_format_new_property_block(field_name, new_val, target_symbol, prop_indent))
            changed_fields[field_name] = (None, new_val)

    if insert_blocks:
        edits.append((last_prop.end, last_prop.end, "".join(insert_blocks)))

    # Apply edits in descending offset order so character spans stay exact
    patched_text = schematic_text
    for start, end, replacement in sorted(edits, key=lambda item: (item[0], item[1]), reverse=True):
        patched_text = patched_text[:start] + replacement + patched_text[end:]

    verify_lossless_patch(schematic_text, patched_text, target_ref, updates)

    diff_lines = list(
        difflib.unified_diff(
            schematic_text.splitlines(keepends=True),
            patched_text.splitlines(keepends=True),
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
        )
    )
    unified_diff = "".join(diff_lines)
    lines_changed = sum(
        1
        for line in diff_lines
        if (line.startswith("+") and not line.startswith("+++"))
        or (line.startswith("-") and not line.startswith("---"))
    )

    return PatchResult(
        target_ref=target_ref,
        original_text=schematic_text,
        patched_text=patched_text,
        original_sha256=hashlib.sha256(schematic_text.encode("utf-8")).hexdigest(),
        patched_sha256=hashlib.sha256(patched_text.encode("utf-8")).hexdigest(),
        changed_fields=changed_fields,
        unified_diff=unified_diff,
        lines_changed=lines_changed,
    )


def patch_schematic_file(
    schematic_path: Path,
    target_ref: str,
    updates: Mapping[str, str],
) -> PatchResult:
    """Losslessly patch allowlisted metadata fields on `target_ref` in `schematic_path`."""
    original_text = schematic_path.read_text(encoding="utf-8")
    result = patch_schematic_metadata(
        original_text,
        target_ref,
        updates,
        filename=schematic_path.name,
    )
    schematic_path.write_text(result.patched_text, encoding="utf-8")
    return result
