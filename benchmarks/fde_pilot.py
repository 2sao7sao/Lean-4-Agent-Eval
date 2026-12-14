"""Reproduce the offline FDE exercise with synthetic clients and a real Lean toolchain."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from lean_eval.data_contract.chat import dialogue
from lean_eval.data_contract.checks import compare, load
from lean_eval.data_contract.delivery import deliver
from lean_eval.data_contract.lean_check import verify
from lean_eval.util import sha256_file, write_json, write_text

SOURCE = Path(__file__).resolve().parents[1] / "examples/data_grounding"


def _client(src, session, goal, replies):
    # These decisions apply only to the checked-in synthetic examples.
    config = {"goal": goal, "source": str(src), "sql": str(src / "legacy.sql"), "kind": "csv",
              "selected": None, "dictionary": None, "model": None, "lean": True,
              "reviewer": "simulated customer / public fixtures"}
    answers = iter(replies)
    dialogue(session, config=config, read=lambda _: next(answers, "暂停"), emit=lambda _: None)
    return load(session / "session.json")["state"]


def _require(value, message):
    if not value:
        raise ValueError(message)


def _fresh_run(script, src):
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "result.json"
        subprocess.run([sys.executable, "-I", "-S", str(script.resolve()), "--csv-dir", str(src),
                        "--out", str(output)], check=True, timeout=20, cwd=tmp)
        return load(output)


def _published_transfer(out):
    """The initial challenge is now public. Replay it as a separate regression."""
    fixture = SOURCE.parent / "fde_benchmark/retail-transfer"
    manifest = load(fixture / "manifest.json")
    record = load(fixture / "execution.json")
    _require(sha256_file(fixture / "manifest.json") == record["manifest_sha256"], "封存记录不符")
    for name, digest in manifest["files"].items():
        _require(sha256_file(fixture / name) == digest, f"{name} 已改变")
    _require(sha256_file(fixture / "output.json") == record["output_hash"], "历史产物不符")
    tool = out / "retail/run/solution/solve.py"
    candidate = _fresh_run(tool, fixture / "batch")
    expected = load(fixture / "expected.json")
    _require(compare(expected, candidate)["match"], "新增批次逐行核对失败")
    rules = load(out / "retail/intake/bundle/answers.json")["derived"]
    lean = verify(expected, candidate, rules)
    _require(lean["accepted"], "新增批次未通过 Lean 核验")
    return {"candidate_sha256": sha256_file(tool), "first_candidate_sha256": manifest["candidate_sha256"],
            "rows": len(candidate), "total_fen": sum(r["net_minor"] for r in candidate.values()),
            "lean": lean, "split": "public_regression"}


def pilot(out):
    out.mkdir(parents=True, exist_ok=False)
    retail, stock = SOURCE / "retail", SOURCE / "inventory"
    sales = "按订单核验销售净额"
    inventory = "核对每个商品的期末库存"
    unknown = _client(retail, out / "unanswered", sales, [])
    dated = _client(retail, out / "no-date", "核对昨天的销售净额", [])
    _require(unknown["stage"] == "CLARIFY" and dated["stage"] == "UNSUPPORTED",
             "无退款口径或缺日期时必须先停止")
    for name in ("unanswered", "no-date"):
        _require(not (out / name / "bundle").exists(), "未确认时生成了合同")

    work = [
        ("retail", retail, sales, ["退款按原订单归属", "确认口径",
         "确认差异 0001 商品与退款各两行，旧查询把同一笔钱重复加总。已按单手算复核。"]),
        ("stock12", stock, inventory, ["每箱12件", "确认口径"]),
        ("stock24", stock, inventory, ["每箱24件", "确认口径",
         "确认差异 本次模拟客户确认每箱24件，旧公式仍用12件。"]),
    ]
    results = {}
    for name, src, goal, replies in work:
        session, run = out / name / "intake", out / name / "run"
        state = _client(src, session, goal, replies)
        _require(state["stage"] == "READY", f"{name} 没有完成澄清与复核")
        bundle = session / "bundle"
        digest = load(bundle / "evaluation_contract.json")["contract_hash"]
        report = deliver(bundle, src, src / "legacy.sql", run, digest)
        _require(report["status"] == "DELIVERED", f"{name} 未交付，查看 {run}")
        answer = _fresh_run(run / "solution/solve.py", src)
        if name != "stock24":
            _require(answer == load(src / "expected.json"), "与独立手算明细不符")
        else:
            # Three posted boxes for A001, only pending receipts for B008.
            _require(answer == {
                "A001": {"opening_qty": 15, "received_qty": 72, "closing_qty": 87},
                "B008": {"opening_qty": 6, "received_qty": 0, "closing_qty": 6},
                "C010": {"opening_qty": 0, "received_qty": 0, "closing_qty": 0},
            }, "24 件口径未真正影响交付")
        field = "net_minor" if name == "retail" else "closing_qty"
        total = sum(row[field] for row in answer.values())
        _require(total == {"retail": 16000, "stock12": 57, "stock24": 93}[name], "合计不符")
        _require((report["action"] == "retain_legacy_sql") == (name == "stock12"),
                 "保留或重建方案的选择与开发集不符")
        results[name] = {"observed_total": total, "field": field, **report}
    _require(results["stock12"]["candidate_sha256"] != results["stock24"]["candidate_sha256"],
             "两种口径的候选不应相同")
    extra = _published_transfer(out)
    write_json(out / "pilot.json", {"unanswered": unknown["stage"], "no_date": dated["stage"],
                                     "public_regression": extra,
                                     "deliveries": results, "scope": "synthetic_replay"})
    lines = ["# 交给店主前，先换一批数据", "", "模拟业务确认，程序实际执行。所有变体均为合成数据。",
             "退款归属未确认时暂停，缺少日期时拒绝回答昨天的净额。",
             "", "| 任务 | 旧查询正确批次 | 交付程序正确批次 | 含异常的全部检查 | 重新执行合计 |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for name, label in (("retail", "销售净额"), ("stock12", "库存，每箱 12 件"), ("stock24", "库存，每箱 24 件")):
        r = results[name]
        n = r["planned_valid_batches"]
        total = f"{r['observed_total'] / 100:g} 元" if name == "retail" else f"{r['observed_total']} 件"
        lines.append(f"| [{label}]({name}/run/report.md) | {r['legacy_correct']}/{n} | "
                     f"{r['candidate_correct']}/{n} | {r['passed']}/{r['planned']} | {total} |")
    lines += ["", "每个 run/solution 都能单独使用。异常批次要求明确拒绝，未计入金额正确批次。",
              f"另测一批已公开的新订单，逐笔通过 {extra['rows']} 笔，净额 {extra['total_fen']/100:.2f} 元。",
              "这里没有真实客户、持续盲测或生产收益观测。"]
    write_text(out / "report.md", "\n".join(lines) + "\n")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(pilot(parser.parse_args().out), indent=2, ensure_ascii=False))
