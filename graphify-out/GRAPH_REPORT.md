# PinProof Code Knowledge Graph Report

Nodes: 16 | Edges: 10

## Modules
- **src/pinproof/__init__.py**: 0 top-level symbols
- **src/pinproof/app.py**: 9 top-level symbols
- **src/pinproof/cli.py**: 2 top-level symbols
- **src/pinproof/contracts/__init__.py**: 0 top-level symbols
- **src/pinproof/contracts/interfaces.py**: 8 top-level symbols
- **src/pinproof/contracts/models.py**: 23 top-level symbols
- **src/pinproof/evidence/__init__.py**: 0 top-level symbols
- **src/pinproof/kicad/__init__.py**: 0 top-level symbols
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
- `src.pinproof.cli` -> `pinproof.app` (imports)
- `src.pinproof.contracts.__init__` -> `pinproof.contracts.interfaces` (imports)
- `src.pinproof.contracts.__init__` -> `pinproof.contracts.models` (imports)
- `src.pinproof.contracts.interfaces` -> `pinproof.contracts.models` (imports)
- `src.pinproof.orchestrator.graph` -> `pinproof.contracts` (imports)
- `src.pinproof.verifier.z3_kernel` -> `pinproof.contracts` (imports)
- `src.pinproof.verifier.z3_kernel` -> `pinproof.verifier.units` (imports)
