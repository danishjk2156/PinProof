"""PinProof CLI entrypoint (wired in Step 4 after branch merges)."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pinproof",
        description="PinProof: Evidence-backed LDO substitution qualification agent for KiCad 10.",
    )
    parser.add_argument("--version", action="version", version="pinproof 0.1.0")
    parser.parse_args(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
