"""Interactive business review on top of the same snapshot-bound v1 builder."""
from __future__ import annotations

import csv
import sqlite3
from decimal import Decimal
from pathlib import Path

from ..fde.agent import DeepSeekClient, LLMError, load_api_key
from ..util import sha256_obj, write_json, write_text
from .advisor import local_proposal, model_proposal
from .checks import load
from .discovery import discover
from .pipeline import build
from .plan import Clarify, validate
from .sources import manifest, query, snapshot


def inspect_inputs(config):
    sql = Path(config["sql"]).read_text(encoding="utf-8-sig")
    dictionary = load(Path(config["dictionary"])) if config["dictionary"] else {}
    with snapshot(Path(config["source"]), config["kind"], config["selected"]) as (conn, tables):
        sid = manifest(tables, config["kind"], sql)["snapshot_id"]
        fields = {f"{name}.{col}" for name, table in tables.items() for col in table.columns}
        if (not isinstance(dictionary, dict) or not dictionary.keys() <= fields
                or not all(isinstance(v, str) and v.strip() for v in dictionary.values())):
            raise ValueError("数据字典应将原表.列名映射到非空文本，不能包含未知字段")
        profiles, _, joins, _, template = discover(tables, sid)
        try:
            preview = query(conn, sql, tables)
            reads, columns = preview["reads"], preview["columns"]
        except (sqlite3.Error, ValueError):
            # A query over normalized names is checked after the mapping is approved.
            reads, columns = [], []
    return {"goal": config["goal"], "profiles": profiles, "joins": joins, "dictionary": dictionary,
            "sql": sql, "legacy_columns": columns, "legacy_reads": reads, "template": template}, tables


def _summary(plan):
    lines = [plan["goal"], plan["scope"], f"输出单位为 {plan['unit']}。",
             "旧 SQL 使用" + ("原表。" if plan["legacy_input"] == "raw" else "统一字段和单位后的表。")]
    for name, rule in plan["tables"].items():
        line = f"{name} 每行以 {rule['key']} 唯一标识"
        if name == plan["root"]:
            line += "，作为验收对象"
        else:
            missing = "按零处理" if rule["missing"] == "zero" else "中止验收"
            line += f"，按 {rule['link']} 汇总后关联主表，缺少记录时{missing}"
        for col, values in rule["where"].items():
            line += f"，只计 {col} 为 {'、'.join(values)} 的行"
        for col, values in rule["require"].items():
            line += f"，{col} 仅允许 {'、'.join(values)}"
        if rule["rename"]:
            line += "，改名 " + "、".join(f"{a} → {b}" for a, b in rule["rename"].items())
        lines.append(line + "。")
    for kind in ("measures", "reconcile"):
        for label, measure in plan[kind].items():
            op = "按对象汇总" if kind == "measures" else "须与主表对账"
            sign = "允许负值" if measure["allow_negative"] else "拒绝负值"
            lines.append(f"{label} {op}，来源 {measure['source']} × {measure['factor']}，{sign}。")
    for label, formula in plan["derived"].items():
        lines.append(f"{label} = {' '.join(formula)}")
    return "\n".join(lines)


def _business_summary(plan, evidence):
    source = evidence[-1]["source"]
    if source == "local_template:inventory":
        return (f"{plan['scope']}\n期末件数等于期初件数加已过账的入库件数。"
                "期初单位必须是件，数量不能为负。")
    if source == "local_template:retail":
        return (f"{plan['scope']}\n净额等于商品明细合计减成功退款，明细合计须与订单金额一致。"
                "金额按人民币分核对，原始金额不能为负。")
    return _summary(plan)


def _propose(state, context, tables, client):
    if client is not None:
        plan, questions, evidence = model_proposal(context, state["history"], client)
    else:
        plan, questions, evidence = local_proposal(context, state["history"])
    state.update(plan=plan, evidence=evidence)
    if questions:
        state.update(stage="CLARIFY", prompt="\n".join(questions))
        return
    validate({**plan, "reviewed_by": "draft"}, tables, context["template"]["snapshot_id"])
    state.update(stage="REVIEW_PLAN", prompt=_business_summary(plan, evidence) + "\n完整字段和计算规则见 proposal.md。输入“确认口径”继续，或说明需要改动的地方。")


def _save(session, state):
    write_json(session / "session.json", {"state": state, "digest": sha256_obj(state)})
    if state["stage"] == "REVIEW_PLAN":
        write_text(session / "proposal.md", "# 待审查的业务口径\n\n" +
                   _summary(state["plan"]).replace("\n", "\n\n") + "\n")
    elif state["stage"] in {"CLARIFY", "UNSUPPORTED"} and (session / "proposal.md").exists():
        write_text(session / "proposal.md", "# 上一版草案已失效\n\n" + state["prompt"] + "\n")
    lines = ["# 需求与验收口径", "", state["config"]["goal"], "",
             f"提案方式为 {state['config']['model'] or '离线领域规则'}。", ""]
    for item in state["history"]:
        lines += ["## 待核对内容", "", item["prompt"], "", "**回答**", "", item["text"], ""]
    lines += [f"## {state['stage']}", "", state["prompt"]]
    write_text(session / "conversation.md", "\n".join(lines) + "\n")


def _diff_question(diff, path):
    def display(value):
        if value is None:
            return "不可比"
        if diff["unit"] == "CNY_fen":
            return f"{Decimal(value) / 100:.2f} 元"
        return f"{value} {'件' if diff['unit'] == 'piece' else diff['unit']}"

    labels = {"gross_minor": "商品金额", "refund_minor": "退款金额", "net_minor": "净额",
              "opening_qty": "期初", "received_qty": "入库", "closing_qty": "期末"}
    lines = ["旧 SQL 与复算结果有差异。"]
    for field, expected in diff["reference_totals"].items():
        old = diff["legacy_totals"].get(field)
        if old != expected:
            lines.append(f"{labels.get(field, field)}从旧查询的 {display(old)} 变为 {display(expected)}。")
    changed = sorted({issue["key"] for issue in diff["changes"]})
    if changed:
        lines.append(f"涉及 {len(changed)} 个对象，包括 {'、'.join(changed[:4])}。")
    for risk in diff["fanout_risks"][:3]:
        rows = "、".join(f"{t} 有 {n} 行" for t, n in risk["filtered_children"].items())
        lines.append(f"对象 {risk['key']} 的 {rows}，请核对是否重复计算。")
    lines += [f"缺少 {len(diff['missing'])} 个对象，多出 {len(diff['extra'])} 个。完整差异见 {path}。",
              "采纳复算口径时，请在“确认差异”后空一格并说明原因。需要调整时，请在“修改”后补充口径。"]
    return "\n".join(lines)


def _build(session, state):
    config = state["config"]
    attempt = session / f"review-{len(state['history'])}"
    answer_path = write_json(session / f"answers-{len(state['history'])}.json", state["plan"])
    intake = {"schema": "chat.v1", "goal": config["goal"], "model": config["model"],
              "dictionary": state["dictionary"], "history": state["history"], "evidence": state["evidence"],
              "input_digest": state["input_digest"], "plan_hash": sha256_obj(state["plan"])}
    result = build(Path(config["source"]), config["kind"], Path(config["sql"]), attempt,
                   answer_path, config["selected"], intake=intake, lean=config.get("lean", False))
    diff = load(attempt / "diff.json")
    if result["status"] == "NEEDS_REVIEW" and "review_digest" in diff:
        state["plan"] = load(attempt / "answers.template.json")
        state.update(stage="REVIEW_DIFF", prompt=_diff_question(diff, attempt / "report.md"))
    elif result["status"] == "READY":
        bundle = session / "bundle"
        result["out"] = str(bundle)
        write_json(attempt / "status.json", result)
        attempt.rename(bundle)
        state.update(stage="READY", prompt=f"合同已生成，见 {bundle / 'evaluation_contract.json'}。"
                     f"\n验证分工见 {bundle / 'verification_plan.json'}。\n合同摘要 {result['contract_hash']}")
    else:
        problems = " ".join(q["question"] for q in load(attempt / "questions.json"))
        state.update(stage="ERROR" if result["status"] == "ERROR" else "BLOCKED",
                     prompt=f"{result['note']} {problems} 请检查 {attempt / 'report.md'}。")


def _turn(session, state, reply, context, tables, client):
    stage = state["stage"]
    history = state["history"]
    event = {"prompt": state["prompt"], "text": reply, "kind": "clarification"}
    if stage == "REVIEW_PLAN" and reply == "确认口径":
        event.update(kind="confirm_plan", digest=sha256_obj(state["plan"]))
        history.append(event)
        state["plan"]["reviewed_by"] = state["config"]["reviewer"]
        _build(session, state)
    elif stage == "REVIEW_DIFF" and reply.startswith("确认差异 "):
        reason = reply[len("确认差异 "):].strip()
        if not reason or reason in {"确认", "通过", "是", "ok", "OK"} or any(
                s in reason for s in ("具体原因", "不知道", "不确定", "不清楚", "不确认")):
            return "请说明这次差异的实际原因。"
        review = state["plan"]["difference_review"]
        event.update(kind="confirm_difference", digest=review["digest"])
        history.append(event)
        review["reason"] = reason
        _build(session, state)
    elif stage == "REVIEW_DIFF" and not reply.startswith("修改 "):
        return "口径确认不能代替差异解释。"
    elif reply.startswith("确认差异") or reply == "确认口径":
        return "还有待澄清的业务规则，当前不能确认。"
    else:
        history.append(event)
        _propose(state, context, tables, client)
    return None


def dialogue(session, config=None, client=None, read=input, emit=print):
    """Persist the pending prompt at each step. A fresh run never inherits approval."""
    if config is None:
        saved = load(session / "session.json")
        if not isinstance(saved, dict) or not isinstance(saved.get("state"), dict):
            raise ValueError("无法识别会话记录")
        state = saved["state"]
        if saved.get("digest") != sha256_obj(state):
            raise ValueError("会话记录已变更，无法恢复")
        config = state["config"]
        if state["stage"] not in {"CLARIFY", "REVIEW_PLAN", "REVIEW_DIFF"}:
            raise ValueError("该会话已经结束，请查看报告或另建会话")
    else:
        if not config["goal"].strip() or not config["reviewer"].strip():
            raise ValueError("业务目标与确认来源不能为空")
        state = None
    if config["model"] != getattr(client, "model", None):
        raise ValueError("恢复会话需显式选择相同的提案方式与模型")
    context, tables = inspect_inputs(config)
    binding = sha256_obj({"snapshot": context["template"]["snapshot_id"], "dictionary": context["dictionary"]})
    if state is None:
        session.mkdir(parents=True, exist_ok=False)
        state = {"config": config, "stage": "CLARIFY", "history": [], "input_digest": binding,
                 "dictionary": context["dictionary"], "prompt": ""}
        write_json(session / "discovery.json", {k: v for k, v in context.items() if k != "sql"})
        try:
            _propose(state, context, tables, client)
        except Clarify as exc:
            state.update(stage="UNSUPPORTED", prompt=str(exc))
    elif state["input_digest"] != binding:
        raise ValueError("源表、SQL 或数据字典已改变，请重新开始审查")
    while True:
        _save(session, state)
        emit(f"\n[{state['stage']}]\n{state['prompt']}")
        if state["stage"] not in {"CLARIFY", "REVIEW_PLAN", "REVIEW_DIFF"}:
            return {"READY": 0, "ERROR": 1}.get(state["stage"], 2)
        try:
            reply = read("> ").strip()
        except EOFError:
            reply = "暂停"
        if reply in {"暂停", "退出"}:
            emit(f"已保存问答，可用 data-contract resume --session {session} 继续。")
            return 2
        if not reply:
            continue
        # Recheck files even when the user has kept the terminal open across edits.
        if state["stage"] in ("REVIEW_PLAN", "REVIEW_DIFF") and reply.startswith("确认"):
            current, _ = inspect_inputs(config)
            if binding != sha256_obj({"snapshot": current["template"]["snapshot_id"],
                                     "dictionary": current["dictionary"]}):
                raise ValueError("源表、SQL 或数据字典已改变，请重新开始审查")
        try:
            hint = _turn(session, state, reply, context, tables, client)
            if hint:
                emit(hint)
        except Clarify as exc:
            state.update(stage="UNSUPPORTED", prompt=str(exc))


def run_chat(args):
    try:
        client = None
        if args.model:
            client = DeepSeekClient(load_api_key(args.api_key_file), model=args.model)
        elif args.api_key_file:
            raise ValueError("--api-key-file 需要同时指定 --model")
        if args.data_action == "resume":
            return dialogue(args.session, client=client)
        config = {"goal": args.goal, "reviewer": args.reviewer, "model": args.model,
                  "lean": args.lean,
                  "source": str((args.csv_dir or args.sqlite).resolve()),
                  "kind": "csv" if args.csv_dir else "sqlite", "selected": args.table,
                  "sql": str(args.legacy_sql.resolve()),
                  "dictionary": str(args.dictionary.resolve()) if args.dictionary else None}
        return dialogue(args.out, config, client)
    except (LLMError, sqlite3.Error, csv.Error, TimeoutError) as exc:
        raise ValueError(f"问答未完成，{exc}") from exc
