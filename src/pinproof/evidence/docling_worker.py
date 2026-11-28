"""Standalone resource-limited Docling worker executed in an isolated subprocess."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _apply_posix_limits(max_memory_mb: int, max_cpu_seconds: int) -> None:
    """Apply soft/hard CPU and address-space limits on POSIX platforms."""
    if sys.platform == "win32":
        return
    try:
        import resource

        mem_bytes = max_memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
        resource.setrlimit(resource.RLIMIT_CPU, (max_cpu_seconds, max_cpu_seconds))
    except Exception:
        # Best-effort OS resource limits; parent subprocess timeout still enforces wall-clock.
        pass


def parse_pdf_with_docling(pdf_path: Path) -> dict[str, Any]:
    """Parse a PDF using Docling and return provenance-rich blocks and tables."""
    from docling.document_converter import DocumentConverter

    converter = DocumentConverter()
    result = converter.convert(str(pdf_path))
    doc = result.document

    blocks: list[dict[str, Any]] = []
    for item, _level in doc.iterate_items():
        text = getattr(item, "text", None)
        if not text:
            continue
        prov_list = getattr(item, "prov", None) or []
        page_no = 1
        bbox: list[float] | None = None
        if prov_list:
            prov = prov_list[0]
            page_no = int(getattr(prov, "page_no", 1) or 1)
            raw_bbox = getattr(prov, "bbox", None)
            if raw_bbox is not None:
                bbox = [
                    float(getattr(raw_bbox, "l", 0.0)),
                    float(getattr(raw_bbox, "t", 0.0)),
                    float(getattr(raw_bbox, "r", 0.0)),
                    float(getattr(raw_bbox, "b", 0.0)),
                ]
        blocks.append(
            {
                "text": str(text).strip(),
                "page": page_no,
                "bbox": bbox,
                "label": str(getattr(item, "label", "text")),
            }
        )

    tables: list[dict[str, Any]] = []
    for table in getattr(doc, "tables", []) or []:
        prov_list = getattr(table, "prov", None) or []
        page_no = int(getattr(prov_list[0], "page_no", 1) or 1) if prov_list else 1
        try:
            markdown = table.export_to_markdown(doc=doc)
        except Exception:
            markdown = ""
        tables.append({"page": page_no, "markdown": markdown})

    return {
        "parser": "docling",
        "pdf_path": str(pdf_path),
        "page_count": len(getattr(doc, "pages", {}) or {}),
        "blocks": blocks,
        "tables": tables,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: python -m pinproof.evidence.docling_worker <pdf> <out_json>."""
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 2:
        print("Usage: docling_worker.py <pdf_path> <output_json_path> [max_mem_mb] [max_cpu_s]", file=sys.stderr)
        return 2

    pdf_path = Path(args[0])
    out_path = Path(args[1])
    max_mem_mb = int(args[2]) if len(args) > 2 else 2048
    max_cpu_s = int(args[3]) if len(args) > 3 else 120

    _apply_posix_limits(max_mem_mb, max_cpu_s)
    payload = parse_pdf_with_docling(pdf_path)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
