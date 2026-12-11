"""DRT：Python ↔ SQL 随机差分（M3 最小实现）。

Lean ↔ Python 的固定用例差分在 Fidelity G8；本模块做大批量随机 Python/SQL 差分，
用于发现聚合实现分歧。真正的 Lean 编译检查器常驻服务/1e5 全量 DRT 仍属后续。
"""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from .compiler import import_module


def run_drt(bundle_dir: str | Path, n: int = 10000, seed: int = 20261211) -> dict[str, Any]:
    bdir = Path(bundle_dir)
    py = import_module(bdir / "SalesModel.py", "fde_drt_py")
    sql = import_module(bdir / "SalesSQL.py", "fde_drt_sql")
    rng = random.Random(seed)
    mismatches = []
    periods = ["2026-01", "2026-02", "2026-03"]
    regions = ["east", "west", "north", "south"]
    products = ["A", "B", "C"]
    for i in range(n):
        size = rng.randint(0, 10)
        rows = [{"period": rng.choice(periods), "region": rng.choice(regions),
                 "product": rng.choice(products), "amount": rng.choice([0, 100, 2500, 10000, 123456])}
                for _ in range(size)]
        cur, prev = rng.choice(periods), rng.choice(periods)
        dim = rng.choice(["region", "product"])
        a = py.evaluate(rows, cur, prev, dim)
        b = sql.evaluate(rows, cur, prev, dim)
        if a != b:
            mismatches.append({"i": i, "cur": cur, "prev": prev, "dim": dim,
                               "python": a, "sql": b})
            if len(mismatches) >= 10:
                break
    return {"n": n, "seed": seed, "mismatches": mismatches,
            "ok": not mismatches, "checked": n if not mismatches else None}
