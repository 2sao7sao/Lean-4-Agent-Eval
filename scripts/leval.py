#!/usr/bin/env python3
"""leval：Lean-4-Agent-Eval × AI FDE 保证平面统一入口（MVP）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lean_eval.fde.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
