"""Evidence pipeline package: isolated Docling parsing, zero-tool mapping, and validation."""

from pinproof.evidence.extractor import DoclingEvidenceExtractor, SchemaMapper
from pinproof.evidence.parser import (
    DoclingSubprocessParser,
    ParsedTextBlock,
    PdfParseResult,
    compute_sha256,
)
from pinproof.evidence.validator import (
    EvidenceValidator,
    load_board_constraints,
    load_gold_parameters,
    load_manifest,
)

__all__ = [
    "DoclingEvidenceExtractor",
    "DoclingSubprocessParser",
    "EvidenceValidator",
    "ParsedTextBlock",
    "PdfParseResult",
    "SchemaMapper",
    "compute_sha256",
    "load_board_constraints",
    "load_gold_parameters",
    "load_manifest",
]
