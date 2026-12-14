"""Compare verdict engines on exactly the same public calibration controls."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import ModuleType

from lean_eval.fde import verdict

HERE = Path(__file__).resolve().parent
OLD = "bb562c81b90ccce14ab838ed7bdcb8d4efa4ab50"
OLD_SHA = "b27f00c11dffbf0b2fbf529d00c599277deca4dd5099521310089091d4519fd0"
SCHEMA = "offline-verdict-v1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key {key}")
        result[key] = value
    return result


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def load_engine(historical):
    if not historical:
        return verdict, digest(Path(verdict.__file__).read_bytes())
    src = subprocess.check_output(["git", "show", OLD + ":lean_eval/fde/verdict.py"], cwd=HERE)
    if digest(src) != OLD_SHA:
        raise ValueError("Unexpected historical verdict engine")
    engine = ModuleType("_historical_verdict")
    sys.modules[engine.__name__] = engine
    exec(compile(src, OLD, "exec"), vars(engine))
    return engine, OLD_SHA


def observation(suite, data, name):
    """One representative per homogeneous group. Preserve nonterminal outcomes."""
    if suite == "fde-bench":
        return {"valid": data[name]["valid"]}
    if suite == "fde-gym":
        if data["outcomes"][name] <= 0:
            raise ValueError("Absent booking outcome")
        return {"outcome": name}
    if suite != "workarena":
        raise ValueError(f"Unknown suite {suite}")
    n = data["configs"]
    reward, exact = data["reward_one"][name], data["exact"][name]
    if n <= 0 or reward not in (0, n) or exact not in (0, n):
        raise ValueError("Mixed WorkArena group. Split it before comparing.")
    return {"reward": reward == n, "exact": exact == n}


def plan():
    panel, controls = read(HERE / "panel.json"), read(HERE / "controls.json")
    if panel["sources_sha256"] != digest((HERE / "sources.json").read_bytes()):
        raise ValueError("Source pins changed. Rebuild the panel.")
    checks = {}
    for suite, cases in controls.items():
        for key, expected in cases.items():
            name, _, mode = key.partition("@")
            checks[f"{suite}/{key}"] = {
                "source": suite, "mode": mode, "expected": expected,
                "observation": observation(suite, panel[suite], name),
            }
    identity = json.dumps([SCHEMA, panel, checks], sort_keys=True, allow_nan=False).encode()
    return digest(identity), checks


def adapt(suite, obs, policy):
    """Local decisions concern file validity, final state, or answer evidence only."""
    if suite == "fde-bench":
        return {1: "pass", 0: "fail"}[obs["valid"]]
    if suite == "fde-gym":
        return {"goal": "pass", "not_reached": "fail", "withheld": "fail"}[obs["outcome"]]
    if suite == "workarena":
        if not obs["reward"] or (policy == "exact" and not obs["exact"]):
            return "unknown"
        return "pass"
    raise ValueError(suite)


def decide(engine, check, policy, contract, evidence_id):
    mode = check["mode"]
    if mode not in ("", "stale", "wrong_check", "missing_trace", "weak", "error"):
        raise ValueError(f"Unsupported control {mode}")
    result = adapt(check["source"], check["observation"], policy)
    requirements = [{"id": "outcome", "min_tier": "T2"}]
    if mode == "missing_trace":
        requirements.append({"id": "trace", "min_tier": "T2"})
    receipt = engine.Receipt(
        "unrelated" if mode == "wrong_check" else "outcome",
        "error" if mode == "error" else result,
        "T1" if mode == "weak" else "T2",
        "old" if mode == "stale" else contract,
        [evidence_id],
    )
    return engine.evaluate_v2(contract, requirements, {"outcome": receipt})["overall"]


def run(historical=False, policy="exact"):
    fingerprint, checks = plan()
    engine, sha = load_engine(historical)
    rows = {}
    for key, check in checks.items():
        contract = digest(f"{fingerprint}/{key}".encode())
        actual = decide(engine, check, policy, contract, key)
        rows[key] = {"expected": check["expected"], "actual": actual}
    return {"schema": SCHEMA, "panel": fingerprint, "verdict_sha256": sha,
            "harness_sha256": digest(Path(__file__).read_bytes()), "policy": policy, "rows": rows}


def validate(report, fingerprint, checks, schema=SCHEMA):
    if report["schema"] != schema or report["panel"] != fingerprint:
        raise ValueError("Incomparable panel or schema")
    if not checks or report["rows"].keys() != checks.keys():
        raise ValueError("Missing or unexpected controls")
    for key, row in report["rows"].items():
        if (row["expected"] != checks[key]["expected"] or row["expected"] not in verdict.VERDICTS
                or row["actual"] not in verdict.VERDICTS):
            raise ValueError(f"Invalid verdict or target for {key}")


def changes(checks, before, after):
    """A gain elsewhere cannot offset a regression. Never drop missing attempts."""
    gains, losses, unresolved, moves = [], [], [], {}
    by_source = {}
    for key, check in checks.items():
        prev = before["rows"][key]["actual"]
        now = after["rows"][key]["actual"]
        target = check["expected"]
        if prev != now:
            moves[key] = {"before": prev, "after": now, "expected": target}
        counts = by_source.setdefault(check["source"], {"before": 0, "after": 0, "total": 0})
        counts["before"] += int(prev == target)
        counts["after"] += int(now == target)
        counts["total"] += 1
        if prev != target and now == target:
            gains.append(key)
        if now != target:
            unresolved.append(key)
            if prev == target or (now == "pass" and prev != "pass"):
                losses.append(key)
    status = "regression" if losses else "improved" if gains else "changed" if moves else "unchanged"
    return {"status": status, "by_source": by_source, "fixed": gains, "regressed": losses,
            "unresolved": unresolved, "transitions": moves}


def compare(before, after):
    fingerprint, checks = plan()
    for report in (before, after):
        validate(report, fingerprint, checks)
    return changes(checks, before, after)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--historical", action="store_true", help="load the pinned old verdict core from Git")
    p.add_argument("--policy", choices=("exact", "reward"), default="exact")
    p.add_argument("--baseline", help="report path, or 'historical' for the pinned old core")
    p.add_argument("--out", type=Path, help="write a new snapshot without replacing an existing one")
    args = p.parse_args()
    current = run(args.historical, args.policy)
    baseline = (run(True, args.policy) if args.baseline == "historical"
                else read(Path(args.baseline) if args.baseline else HERE / "current.json"))
    result = compare(baseline, current)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(current, f, sort_keys=True, indent=2)
            f.write("\n")
    print(json.dumps(result, indent=2))
    return int(bool(result["regressed"]))


if __name__ == "__main__":
    raise SystemExit(main())
