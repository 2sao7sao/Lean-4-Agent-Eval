"""Discover → review → validate → reconcile → emit an executable contract."""
from __future__ import annotations

import csv
import html
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from ..util import sha256_obj, write_json, write_text
from .checks import check, contract, controls, load, reconcile
from .discovery import discover
from .plan import Clarify, InvalidData, normalize, validate
from .reference import from_rows, from_sql, populate
from .sources import manifest, query, snapshot


def _cell(value):
    return html.escape(str(value)).replace("|", "&#124;").replace("\n", " ")


def _mapping_summary(out):
    if not (out / "field_mapping.json").is_file():
        return []
    fields = load(out / "field_mapping.json")
    joins = load(out / "join_rules.json")
    lines = ["## 多表关系", ""]
    if not joins:
        lines += ["当前证据不足以推荐关联，请指定主键和关联列。", ""]
    for join in joins[:20]:
        if join["status"] == "candidate":
            detail = (f"候选，匹配 {join['matching_distinct']} 个不同键，"
                      f"未匹配 {join['unmatched_distinct']} 个")
        else:
            policy = "按零处理" if join["missing"] == "zero" else "中止验收"
            detail = f"先按主键汇总再关联，缺少明细时{policy}，本次缺 {join['missing_groups']} 组"
        lines.append(f"- {_cell(join['child'])} → {_cell(join['parent'])}，{detail}。")
    lines += ["", "## 字段映射", "", "| 来源 | 统一列 | 换算倍数 | 依据 |", "| --- | --- | ---: | --- |"]
    for field in fields[:40]:
        if field["status"] == "candidate":
            evidence = "候选，待确认"
        else:
            evidence = "口径文件"
        lines.append(f"| {_cell(field['source'])} | {_cell(field['target'])} | {field.get('factor') or '—'} | {evidence} |")
    lines += ["", "完整字段和关系见 field_mapping.json 与 join_rules.json。", ""]
    return lines


def report(out, status, questions, diff, note, digest=None):
    write_json(out / "questions.json", questions)
    write_json(out / "diff.json", diff)
    lines = ["# 数据合同审查", "", f"**{status}**", "", note, ""]
    if questions:
        lines += ["## 待确认问题", ""] + [f"- {q['question']}" for q in questions] + [""]
    if "legacy_preview" in diff:
        preview = diff["legacy_preview"]
        lines += ["## 旧查询", "", f"读取 {', '.join(map(_cell, preview['reads']))}。",
                  f"返回 {preview['row_count']} 行，列为 {', '.join(map(_cell, preview['columns']))}。", ""]
    if "reference_totals" in diff:
        lines += ["## 逐项对账", "", f"统一单位为 {_cell(diff['unit'])}，差额按旧值减参考值计算。", "",
                  "| 指标 | 旧 SQL 合计 | 参考合计 | 差额 |", "| --- | ---: | ---: | ---: |"]
        for label, total in diff["reference_totals"].items():
            old = diff["legacy_totals"].get(label)
            delta = old - total if old is not None else "—"
            lines.append(f"| {_cell(label)} | {old if old is not None else '不可比'} | {total} | {delta} |")
        lines += ["", f"缺失对象 {len(diff['missing'])} 个，多余对象 {len(diff['extra'])} 个，"
                  f"字段差异 {len(diff['changes'])} 处。全部记录见 diff.json。", ""]
        for item in diff["changes"][:20]:
            lines.append(f"- {_cell(item['key'])} · {_cell(item.get('field', '整行'))} · {item['issue']} · "
                         f"旧值 {_cell(item.get('actual'))}，参考 {_cell(item.get('expected'))}")
        if diff["fanout_risks"]:
            lines += ["", "多个子表同时有多行，直接连接可能重复计算。以下为数据特征，需结合 SQL 核对原因。", ""]
            for item in diff["fanout_risks"][:10]:
                counts = "、".join(f"{_cell(n)} 有 {count} 行" for n, count in item["filtered_children"].items())
                lines.append(f"- {_cell(item['key'])} · {counts}")
        if "review" in diff:
            lines += ["", "**已记录的差异解释**", "", _cell(diff["review"]["reason"])]
    lines += ["", *_mapping_summary(out)]
    if digest:
        lines += ["## 可执行验收", "", "逐一核对对象集合、字段集合和每个整数指标。"
                  "完整条款见 evaluation_contract.json。", "", f"合同摘要 `{digest}`", ""]
    lines += ["", "仅覆盖本次快照和确认的规则。运行检查不能证明业务语义或真实 Agent 的执行过程。"]
    write_text(out / "report.md", "\n".join(lines) + "\n")
    summary = {"status": status, "out": str(out), "questions": len(questions), "diff": diff["status"],
               "note": note}
    if digest:
        summary["contract_hash"] = digest
    write_json(out / "status.json", summary)
    return summary


def build(source: Path, kind: str, legacy_sql: Path, out: Path, answers: Path | None = None,
          selected: list[str] | None = None, *, intake=None, lean=False):
    out.mkdir(parents=True, exist_ok=False)
    diff = {"status": "NOT_COMPUTED"}
    try:
        sql = legacy_sql.read_text(encoding="utf-8-sig")
        with snapshot(source, kind, selected) as (raw_db, tables):
            info = manifest(tables, kind, sql)
            sid = info["snapshot_id"]
            write_json(out / "manifest.json", info)
            profiles, fields, joins, questions, template = discover(tables, sid)
            write_json(out / "profiles.json", profiles)
            write_json(out / "field_mapping.json", fields)
            write_json(out / "join_rules.json", joins)
            write_json(out / "answers.template.json", template)
            if answers is None:
                # Legacy SQL might refer to the mapped columns. Do not guess its semantics.
                try:
                    old = query(raw_db, sql, tables)
                    for field in fields:
                        field["read_by_legacy_sql"] = field["source"] in old["reads"]
                    write_json(out / "field_mapping.json", fields)
                    diff["legacy_preview"] = {"reads": old["reads"], "columns": old["columns"],
                                              "row_count": len(old["rows"])}
                except (sqlite3.Error, ValueError) as exc:
                    questions.append({"id": "legacy_query", "question": f"旧 SQL 在原表上无法读取，请核对字段与查询。{exc}"})
                return report(out, "NEEDS_REVIEW", questions, diff,
                              "已生成候选关系。请核对 answers.template.json，补充业务口径后使用 --answers 重跑。")

            plan = load(answers)
            result_key, factors = validate(plan, tables, sid)
            write_json(out / "answers.json", plan)
            mapped, fields, joins, validation = normalize(tables, plan, factors)
            write_json(out / "field_mapping.json", fields)
            write_json(out / "join_rules.json", joins)
            ref = from_rows(tables, plan)
            with closing(sqlite3.connect(":memory:")) as normalized_db:
                populate(normalized_db, tables, mapped, plan)
                second, reference_sql, params = from_sql(normalized_db, plan, result_key)
                if ref != second:
                    raise InvalidData("原表复算与统一视图 SQL 不一致，停止生成合同")
                write_json(out / "reference.json", ref)
                write_text(out / "reference.sql", reference_sql + "\n")
                write_json(out / "reference_params.json", params)
                validation.update(status="PASS", reference_paths=["raw_fraction", "normalized_sqlite"],
                                  reconciled=list(plan["reconcile"]))
                write_json(out / "validation.json", validation)
                write_json(out / "data_contract.json", {
                    "schema": "data-contract.v1", "snapshot_id": sid, "scope": plan["scope"],
                    "reviewed_by": plan["reviewed_by"], "root": plan["root"], "result_key": result_key,
                    "tables": plan["tables"], "field_mapping": fields, "join_rules": joins,
                    "unit": plan["unit"], "measures": plan["measures"], "derived": plan["derived"],
                    "reconcile": plan["reconcile"], "legacy_input": plan["legacy_input"],
                })
                old = query(raw_db if plan["legacy_input"] == "raw" else normalized_db, sql, tables)
            diff, records = reconcile(ref, old, result_key, validation)
            diff.update(unit=plan["unit"], legacy_input=plan["legacy_input"], reads=old["reads"])
            write_json(out / "legacy_result.json", records)
            review = plan["difference_review"]
            if not diff["match"]:
                basis = {k: v for k, v in plan.items() if k != "difference_review"}
                binding = sha256_obj({"plan": basis, "diff": diff})
                diff["review_digest"] = binding
                if not (isinstance(review, dict) and set(review) == {"digest", "reason"}
                        and review["digest"] == binding and isinstance(review["reason"], str)
                        and review["reason"].strip()):
                    write_json(out / "answers.template.json", {
                        **plan, "difference_review": {"digest": binding, "reason": None}})
                    return report(out, "NEEDS_REVIEW", [
                        {"id": "difference_review", "question": "旧结果有差异。请解释差异并确认参考口径，或修正口径后重新计算。"}
                    ], diff, "请查看 diff.json 并填写 answers.template.json 中的 difference_review.reason。")
                diff["review"] = review
            elif review is not None:
                raise Clarify("结果已一致，请清除不再适用的 difference_review")
            write_json(out / "diff.json", diff)
            write_json(out / "ontology.json", {
                "objects": plan["tables"], "root": plan["root"], "relationships": joins,
                "measures": plan["measures"], "derived": plan["derived"], "unit": plan["unit"],
                "provenance": {"snapshot_id": sid, "decisions": "answers.json", "fields": "field_mapping.json"},
            })
            write_json(out / "controls.json", controls(ref))
            final = contract(out, plan, result_key, ref, sid, intake, lean=lean)
            summary = report(out, "READY", [], diff, "已生成可执行的逐对象结果合同，参考值和评分器控制均已核对。",
                             final["contract_hash"])
            write_json(out / "evaluation_contract.json", final)
            return summary
    except Clarify as exc:
        return report(out, "NEEDS_REVIEW", [{"id": "plan", "question": str(exc)}], diff, "业务口径待补充。")
    except InvalidData as exc:
        write_json(out / "validation.json", {"status": "FAIL", "reason": str(exc)})
        return report(out, "BLOCKED", [], diff, str(exc))
    except (ValueError, sqlite3.Error, csv.Error, OSError) as exc:
        return report(out, "ERROR", [], diff, str(exc))


def _source_args(build_cmd):
    source = build_cmd.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv-dir", type=Path, help="UTF-8 CSV 目录")
    source.add_argument("--sqlite", type=Path, help="只读 SQLite 文件")
    build_cmd.add_argument("--table", action="append", help="按表名选取，可重复，默认全部")
    build_cmd.add_argument("--legacy-sql", required=True, type=Path, help="只读 SQLite 查询文件")
    build_cmd.add_argument("--out", required=True, type=Path, help="新的证据目录")


def add_command(sub):
    parser = sub.add_parser("data-contract", help="多表字段映射、旧 SQL 对账与逐项验收")
    actions = parser.add_subparsers(dest="data_action", required=True)
    build_cmd = actions.add_parser("build", help="发现候选，提供已核对的口径后生成合同")
    _source_args(build_cmd)
    build_cmd.add_argument("--answers", type=Path, help="确认口径 JSON")
    build_cmd.add_argument("--lean", action="store_true", help="生成 v2 合同，构建和验收均要求 Lean")
    probe = actions.add_parser("probe", help="在 CSV 副本上寻找旧 SQL 碰巧答对的反例")
    probe.add_argument("--bundle", required=True, type=Path)
    probe.add_argument("--csv-dir", required=True, type=Path)
    probe.add_argument("--legacy-sql", required=True, type=Path)
    probe.add_argument("--out", required=True, type=Path, help="新建独立实验目录")
    probe.add_argument("--limit", type=int, default=12, help="最多尝试的变体数，1–100")
    probe.add_argument("--expect-hash", help="来自可信记录的合同摘要")
    deliver = actions.add_parser("deliver", help="对严格合同生成评估集、复测旧查询、构建并验收独立工具")
    deliver.add_argument("--bundle", required=True, type=Path, help="已确认的 --lean 合同目录")
    deliver.add_argument("--csv-dir", required=True, type=Path)
    deliver.add_argument("--legacy-sql", required=True, type=Path)
    deliver.add_argument("--out", required=True, type=Path, help="新目录，验收通过才写入 solution/")
    deliver.add_argument("--expect-hash", help="外部保留的合同摘要")
    chat = actions.add_parser("chat", help="由目标、数据和简短问答起草并核验合同")
    _source_args(chat)
    chat.add_argument("--lean", action="store_true", help="确认后使用 Lean 严格合同，恢复会话时自动沿用")
    chat.add_argument("--goal", required=True, help="本次希望验收的业务结果")
    chat.add_argument("--dictionary", type=Path, help="可选数据字典，原表.列名到中文说明的 JSON 对象")
    chat.add_argument("--reviewer", default="local-chat", help="确认来源标签，默认 local-chat")
    resume = actions.add_parser("resume", help="继续上次暂停的问答")
    resume.add_argument("--session", type=Path, required=True)
    for action in (chat, resume):
        action.add_argument("--model", help="显式调用 DeepSeek 模型，发送目标、字段画像、SQL、字典与澄清内容")
        action.add_argument("--api-key-file", type=Path, help="模型密钥文件，仅配合 --model")
    check_cmd = actions.add_parser("check", help="按已生成合同核验候选结果")
    check_cmd.add_argument("--bundle", required=True, type=Path)
    check_cmd.add_argument("--candidate", required=True, type=Path)
    check_cmd.add_argument("--expect-hash", help="来自可信记录的合同摘要")
    check_cmd.add_argument("--lean", action="store_true", help="为 v1 合同额外运行 Lean，v2 自动要求")


def command(args):
    try:
        if args.data_action in ("chat", "resume"):
            from .chat import run_chat
            return run_chat(args)
        if args.data_action == "deliver":
            from .delivery import deliver
            result = deliver(args.bundle, args.csv_dir, args.legacy_sql, args.out, args.expect_hash)
            code = {"DELIVERED": 0, "BLOCKED": 2, "ERROR": 1}[result["status"]]
        elif args.data_action == "probe":
            from .probe import probe
            result = probe(args.bundle, args.csv_dir, args.legacy_sql, args.out, args.limit, args.expect_hash)
            code = {"NO_COUNTEREXAMPLE": 0, "BASELINE_DIFFERS": 2, "COUNTEREXAMPLE": 2,
                    "INCONCLUSIVE": 3}[result["status"]]
        elif args.data_action == "build":
            result = build(args.csv_dir or args.sqlite, "csv" if args.csv_dir else "sqlite",
                           args.legacy_sql, args.out, args.answers, args.table, lean=args.lean)
            code = {"READY": 0, "NEEDS_REVIEW": 2, "BLOCKED": 2, "ERROR": 1}[result["status"]]
        else:
            result = check(args.bundle, args.candidate, args.expect_hash, lean=args.lean)
            code = 0 if result["verdict"] == "PASS" else 2
    except (OSError, ValueError, csv.Error, sqlite3.Error, OverflowError) as exc:
        result, code = {"status": "ERROR", "reason": str(exc)}, 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code
