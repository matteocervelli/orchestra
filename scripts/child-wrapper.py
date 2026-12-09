#!/usr/bin/env python3
"""Inert entrypoint for the launch/worker handshake."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from orchestra.child_lifecycle import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
