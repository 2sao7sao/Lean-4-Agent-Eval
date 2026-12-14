"""Rebuild the public calibration panel locally. Runs pinned third-party code."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from contextlib import contextmanager
import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def prepare(manifest, cache, root, fetch):
    """Only copy hash-matched files into a fresh directory, before any imports."""
    for suite, spec in manifest.items():
        for name, sha in spec["sha256"].items():
            local = cache / suite / name
            if not local.exists() and fetch:
                print("Fetching", suite, name, flush=True)
                with urlopen(spec["base"] + "/" + name, timeout=60) as response:
                    data = response.read()
                if digest(data) != sha:
                    raise ValueError(f"Unexpected download: {suite}/{name}")
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_bytes(data)
            data = local.read_bytes()
            if digest(data) != sha:
                raise ValueError(f"Cache mismatch: {suite}/{name}")
            target = root / suite / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def load(path):
    module = ModuleType(path.stem)
    module.__file__ = str(path)
    exec(compile(path.read_bytes(), str(path), "exec"), vars(module))
    return module


def delivery(root, *, extra_probe=False):
    evaluator = load(root / "tests/evaluator.py")
    filename = evaluator.PLAN_FILE
    with (root / "tests/best_solution" / filename).open(encoding="utf-8-sig") as f:
        header, *rows = csv.reader(f)
    variants = {
        "reference": rows, "reordered": rows[::-1], "missing": rows[:-1],
        "duplicate": rows + rows[:1], "blank_group": [[rows[0][0], ""]] + rows[1:],
    }
    if extra_probe:
        new_id = max(row[0] for row in rows) + "_extra"
        variants["extra_id"] = rows + [[new_id, rows[0][1]]]
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, candidate in variants.items():
            with (Path(tmp) / filename).open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows([header, *candidate])
            r = evaluator.evaluate(tmp, str(root / "data"))
            if "exception" in r["error_info"] or r["validity_score"] not in (0, 1):
                raise RuntimeError(f"FDE-Bench evaluator failed on {name}")
            score = {"valid": int(r["validity_score"]), "quality": r["quality_score"]}
            if name == "extra_id":
                print("Separate probe, outside the frozen panel:", name, score, file=sys.stderr)
            else:
                results[name] = score
    return results


@contextmanager
def campus_grader(root):
    # The pinned grader imports gen from its own directory and llm at module
    # load. judge() needs no model. An accidental model call must fail.
    with patch.object(sys, "path", sys.path[:]), patch.dict(sys.modules, llm=ModuleType("llm")):
        yield load(root / "grader.py")


def booking(root):
    with campus_grader(root) as grader:
        data = grader.gen.seed("prod")
        rooms = {r["room_id"]: r for r in data["rooms"]}
        bookings = [dict(r, src="seed", room_type=rooms[r["room_id"]]["type"])
                    for r in data["room_bookings"]]
        orders = [dict(r, src="seed", status="confirmed")
                  for r in data["orders"] if r.get("scenario") is not None]
        cards = {r["xgh"]: r for r in data["cards"]}
        results = [grader.judge(s, bookings, orders, cards) for s in grader.gen.scenarios()]
        score = sum(r[0] for r in results)
        if not results or score != grader.KPI_BASELINE:
            raise ValueError("Seed-state KPI differs from the published baseline")
        return {"unchanged_kpi": score, "outcomes": dict(Counter(r[2] for r in results)),
                "ordered_labels_sha256": digest(json.dumps(results, sort_keys=True).encode())}


def knowledge(root):
    # The pinned validate method only reads chat and two configuration fields.
    # No ServiceNow connection, browser imports, navigation or cheat() calls.
    path = root / "tasks/knowledge.py"
    tree = ast.parse(path.read_bytes())
    klass, = [c for c in tree.body if isinstance(c, ast.ClassDef)
              and c.name == "KnowledgeBaseSearchTask"]
    method, = [m for m in klass.body if isinstance(m, ast.FunctionDef) and m.name == "validate"]
    ns = {"Page": object}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), ns)
    configs = json.loads((root / "data_files/task_configs/knowledge_base_configs.json").read_bytes())
    counts = Counter()
    exact = Counter()
    for cfg in configs:
        task = SimpleNamespace(answer=cfg["value"], alternative_answers=cfg["alternative_answers"])
        accepted = {s.strip().casefold() for s in [task.answer, *task.alternative_answers] if s.strip()}
        for kind, role, text in [
            ("canonical", "assistant", task.answer), ("empty", "assistant", ""),
            ("user_only", "user", task.answer),
            ("sentence", "assistant", f"The answer is {task.answer}."),
            ("negated", "assistant", f"The answer is not {task.answer}."),
        ]:
            reward, done, *_ = ns["validate"](task, None, [{"role": role, "message": text}])
            if (reward, done) not in ((1, True), (0, False)):
                raise ValueError("Unexpected WorkArena return value")
            counts[kind] += int(reward)
            exact[kind] += int(role == "assistant" and text.strip().casefold() in accepted)
    return {"configs": len(configs), "reward_one": dict(counts), "exact": dict(exact)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fetch", action="store_true", help="download missing inputs into the cache")
    p.add_argument("--extra-probe", action="store_true", help="also test an additional file ID outside the frozen panel")
    p.add_argument("--cache", type=Path, default=HERE.parent / "reports/benchmark-cache")
    p.add_argument("--out", type=Path, help="new panel for review, otherwise check the committed panel")
    args = p.parse_args()
    manifest = (HERE / "sources.json").read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "verified"
        prepare(json.loads(manifest), args.cache, root, args.fetch)
        panel = {"sources_sha256": digest(manifest),
                 "fde-bench": delivery(root / "fde-bench", extra_probe=args.extra_probe),
                 "fde-gym": booking(root / "fde-gym"),
                 "workarena": knowledge(root / "workarena")}
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(panel, f, indent=2, sort_keys=True, allow_nan=False)
            f.write("\n")
    elif panel != json.loads((HERE / "panel.json").read_bytes()):
        raise SystemExit("Native panel drifted. Write a separate --out for review.")
    print(json.dumps(panel, sort_keys=True))


if __name__ == "__main__":
    main()
