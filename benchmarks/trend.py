"""Track matched verdicts across releases, keeping held-out tasks separate."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re

from lean_eval.fde import verdict

from . import replay
from .replay import changes, digest, read, validate

SCHEMA = "paired-trials-v1"


def protocol(path):
    data = read(path)
    if data["track"] not in ("evaluator", "agent"):
        raise ValueError("Choose one varying component")
    fixed = "agent_outputs" if data["track"] == "evaluator" else "grader"
    for key in ("tasks", "environment", "budget", "rubric", fixed):
        if not re.fullmatch("[0-9a-f]{64}", data["pins"][key]):
            raise ValueError(f"Missing or invalid pin {key}")
    attempts = data["attempts"]
    groups = defaultdict(dict)
    splits, seen = {}, set()
    if not attempts:
        raise ValueError("Empty protocol")
    for key, row in attempts.items():
        source, split, stage = row["source"], row["split"], row["stage"]
        if source not in ("fde-bench", "fde-gym", "workarena") or split not in ("dev", "holdout"):
            raise ValueError(f"Unknown suite or split for {key}")
        if stage not in ("clarification", "trace", "delivery", "outcome"):
            raise ValueError(f"Unknown stage for {key}")
        if (not key or not isinstance(row["task"], str) or not row["task"].strip()
                or type(row["seed"]) is not int or row["expected"] not in verdict.VERDICTS):
            raise ValueError(f"Invalid task, seed or label for {key}")
        task = (source, row["task"])
        if splits.setdefault(task, split) != split:
            raise ValueError("A task cannot be both dev and holdout")
        identity = (task, row["seed"], stage)
        if identity in seen:
            raise ValueError("Duplicate task, seed and stage")
        seen.add(identity)
        groups[f"{source}/{split}/{stage}"][key] = row
    return digest(path.read_bytes()), attempts, groups


def timeline(path, runs):
    if path is None:
        fingerprint, checks = replay.plan()
        groups = defaultdict(dict)
        for key, check in checks.items():
            groups[check["source"] + "/calibration"][key] = check
        schema = replay.SCHEMA
    else:
        fingerprint, checks, groups = protocol(path)
        schema = SCHEMA
    if (len(runs) < 2 or any(not isinstance(r["version"], str) or not r["version"].strip() for r in runs)
            or len({r["version"] for r in runs}) != len(runs)):
        raise ValueError("Supply at least two distinct versions in chronological order")
    for r in runs:
        validate(r, fingerprint, checks, schema)
    output = {}
    for name, subset in groups.items():
        previous, repaired, steps = None, set(), []
        for run in runs:
            counts = Counter(run["rows"][k]["actual"] for k in subset)
            step = {"version": run["version"], "attempts": len(subset), "verdicts": dict(counts),
                    "matched": sum(run["rows"][k]["actual"] == v["expected"] for k, v in subset.items())}
            if previous is not None:
                delta = changes(subset, previous, run)
                step.update({k: delta[k] for k in ("status", "fixed", "regressed", "unresolved", "transitions")})
                step["reopened"] = sorted(repaired.intersection(delta["regressed"]))
                repaired.difference_update(delta["regressed"])
                repaired.update(delta["fixed"])
            steps.append(step)
            previous = run
        output[name] = steps
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, help="external run plan, omit for calibration snapshots")
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    runs = [read(p) for p in args.runs]
    if args.protocol is None:
        for path, run in zip(args.runs, runs):
            run["version"] = str(path)
    result = timeline(args.protocol, runs)
    print(json.dumps(result, indent=2))
    return int(any(steps[-1]["regressed"] for steps in result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
