# PinProof Code Knowledge Graph Report

Nodes: 24 | Edges: 32

## Modules
- **src/pinproof/__init__.py**: 0 top-level symbols
- **src/pinproof/app.py**: 9 top-level symbols
- **src/pinproof/cli.py**: 2 top-level symbols
- **src/pinproof/contracts/__init__.py**: 0 top-level symbols
- **src/pinproof/contracts/interfaces.py**: 8 top-level symbols
- **src/pinproof/contracts/models.py**: 23 top-level symbols
- **src/pinproof/evidence/__init__.py**: 0 top-level symbols
- **src/pinproof/evidence/docling_worker.py**: 3 top-level symbols
- **src/pinproof/evidence/extractor.py**: 2 top-level symbols
- **src/pinproof/evidence/parser.py**: 5 top-level symbols
- **src/pinproof/evidence/validator.py**: 6 top-level symbols
- **src/pinproof/kicad/__init__.py**: 0 top-level symbols
- **src/pinproof/kicad/cli.py**: 16 top-level symbols
- **src/pinproof/kicad/context.py**: 15 top-level symbols
- **src/pinproof/kicad/eco_stager.py**: 3 top-level symbols
- **src/pinproof/kicad/sexpr_patcher.py**: 17 top-level symbols
- **src/pinproof/monitor/__init__.py**: 0 top-level symbols
- **src/pinproof/orchestrator/__init__.py**: 0 top-level symbols
- **src/pinproof/orchestrator/graph.py**: 3 top-level symbols
- **src/pinproof/safety/__init__.py**: 0 top-level symbols
- **src/pinproof/trigger/__init__.py**: 0 top-level symbols
- **src/pinproof/verifier/__init__.py**: 0 top-level symbols
- **src/pinproof/verifier/units.py**: 5 top-level symbols
- **src/pinproof/verifier/z3_kernel.py**: 4 top-level symbols

## Import Edges
- `src.pinproof.app` -> `pinproof.contracts` (imports)
- `src.pinproof.app` -> `pinproof.orchestrator.graph` (imports)
- `src.pinproof.app` -> `pinproof.verifier.z3_kernel` (imports)
- `src.pinproof.app` -> `pinproof.evidence` (imports)
- `src.pinproof.app` -> `pinproof.kicad` (imports)
- `src.pinproof.cli` -> `pinproof.app` (imports)
- `src.pinproof.cli` -> `pinproof.contracts` (imports)
- `src.pinproof.contracts.__init__` -> `pinproof.contracts.interfaces` (imports)
- `src.pinproof.contracts.__init__` -> `pinproof.contracts.models` (imports)
- `src.pinproof.contracts.interfaces` -> `pinproof.contracts.models` (imports)
- `src.pinproof.evidence.__init__` -> `pinproof.evidence.extractor` (imports)
- `src.pinproof.evidence.__init__` -> `pinproof.evidence.parser` (imports)
- `src.pinproof.evidence.__init__` -> `pinproof.evidence.validator` (imports)
- `src.pinproof.evidence.extractor` -> `pinproof.contracts` (imports)
- `src.pinproof.evidence.extractor` -> `pinproof.evidence.parser` (imports)
- `src.pinproof.evidence.extractor` -> `pinproof.evidence.validator` (imports)
- `src.pinproof.evidence.validator` -> `pinproof.contracts` (imports)
- `src.pinproof.kicad.__init__` -> `pinproof.kicad.cli` (imports)
- `src.pinproof.kicad.__init__` -> `pinproof.kicad.context` (imports)
- `src.pinproof.kicad.__init__` -> `pinproof.kicad.eco_stager` (imports)
- `src.pinproof.kicad.__init__` -> `pinproof.kicad.sexpr_patcher` (imports)
- `src.pinproof.kicad.cli` -> `pinproof.contracts` (imports)
- `src.pinproof.kicad.context` -> `pinproof.contracts` (imports)
- `src.pinproof.kicad.context` -> `pinproof.kicad.cli` (imports)
- `src.pinproof.kicad.context` -> `pinproof.kicad.sexpr_patcher` (imports)
- `src.pinproof.kicad.eco_stager` -> `pinproof.contracts` (imports)
- `src.pinproof.kicad.eco_stager` -> `pinproof.kicad.cli` (imports)
- `src.pinproof.kicad.eco_stager` -> `pinproof.kicad.context` (imports)
- `src.pinproof.kicad.eco_stager` -> `pinproof.kicad.sexpr_patcher` (imports)
- `src.pinproof.orchestrator.graph` -> `pinproof.contracts` (imports)
- `src.pinproof.verifier.z3_kernel` -> `pinproof.contracts` (imports)
- `src.pinproof.verifier.z3_kernel` -> `pinproof.verifier.units` (imports)
