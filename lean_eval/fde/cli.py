"""leval CLI：FDE 保证平面 MVP 的统一入口。

覆盖 Spec `6.7 的骨架命令：
  ontology propose / validate
  formalize
  fidelity run / confirm
  contract freeze / diff
  proposal review
  verify
（cases build / run / iterate 在 MVP 中由 examples + 现有 run 命令承担，后续接入 M3/M4。）
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from ..config import load_config
from ..lean_runner import find_lean
from .agent import DEFAULT_MODEL, DeepSeekClient, DeepSeekFdeAgent, FdeRequest, load_api_key
from .contract import ContractError, contract_diff, freeze_contract, review_proposal
from .compiler import compile_bundle
from .drt import run_drt
from .dsl import load_dsl, typecheck
from .fidelity import confirm_report, load_json, run_fidelity
from .ir import diff_ir, load_json as load_json_ir, profile_from_csv, propose_ir, validate_ir, write_json
from .proof import attach_proof, check_domain_proof
from .runner import run_agent
from .verify_run import verify_run
from .verdict import evaluate_v2, judge, receipt_from_dict

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_BLOCKED = 2

DATA_DEFAULT = "examples/fde/sales/data/sales.csv"
REQUEST_DEFAULT = "examples/fde/sales/request.confirmed.json"
SPEC_DEFAULT = "examples/fde/sales/spec.dsl"
CASES_DEFAULT = "examples/fde/sales/cases.json"
AMBIGUITIES_DEFAULT = "examples/fde/sales/ambiguities.json"
CLARIFICATIONS_DEFAULT = "examples/fde/sales/clarifications.json"
BUILD_DEFAULT = "formalized/fde_sales"


def _load_csv_rows(path: str | Path) -> list[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        if "amount" in row:
            row["amount"] = int(row["amount"])
    return rows


def _print_issues(issues: list[dict[str, Any]]) -> None:
    for issue in issues:
        print("  [" + str(issue.get("severity")) + "] " + str(issue.get("code")) + ": "
              + str(issue.get("message")), file=sys.stderr)


def cmd_ontology_propose(args: Any) -> int:
    request = load_json_ir(args.request)
    profile = profile_from_csv(args.data, key_fields=request.get("key") or ["period", "region", "product"])
    ir = propose_ir(request, profile)
    issues = validate_ir(ir, profile, request)
    out = Path(args.out)
    write_json(out / "ir.json", ir)
    write_json(out / "data_profile.json", profile)
    write_json(out / "issues.json", issues)
    print("IR: " + str(out / "ir.json"))
    print("content_hash: " + str(ir.get("content_hash"))[:16]
          + " · objects " + str(len(ir.get("object_types") or []))
          + " · requirements " + str(len(ir.get("requirements") or [])))
    errors = [i for i in issues if i.get("severity") == "error"]
    if errors:
        print("IR 校验失败（" + str(len(errors)) + " errors）:", file=sys.stderr)
        _print_issues(errors)
        return EXIT_BLOCKED
    print("IR 校验: PASS（provenance / data profile / units）")
    return EXIT_OK


def cmd_ontology_validate(args: Any) -> int:
    ir = load_json_ir(args.ir)
    profile = load_json(args.data_profile) if args.data_profile else None
    request = load_json_ir(args.request) if args.request else None
    issues = validate_ir(ir, profile, request)
    for issue in issues:
        print("[" + str(issue.get("severity")) + "] " + str(issue.get("code")) + ": "
              + str(issue.get("message")), file=sys.stderr)
    errors = [i for i in issues if i.get("severity") == "error"]
    print("IR 校验: " + ("PASS" if not errors else "FAIL") + "（" + str(len(errors)) + " errors）")
    return EXIT_OK if not errors else EXIT_BLOCKED


def cmd_formalize(args: Any) -> int:
    ir = load_json_ir(args.ontology)
    request = load_json_ir(args.request)
    module, _ = load_dsl(args.spec)
    issues = typecheck(module)
    for issue in issues:
        print("  [" + str(issue.get("severity")) + "] " + str(issue.get("code")) + ": "
              + str(issue.get("message")), file=sys.stderr)
    if any(i.get("severity") == "error" for i in issues):
        return EXIT_BLOCKED
    rows = _load_csv_rows(args.data)
    cases = (load_json(args.cases, {"cases": []}) or {}).get("cases") or []
    bundle = compile_bundle(module, ir, request, rows, cases, args.out)
    print("FormalBundle: " + str(bundle["dir"]))
    print("spec_hash: " + str(bundle["spec_hash"])[:16]
          + " · bundle_hash: " + str(bundle["bundle_hash"])[:16]
          + " · cases " + str(len(cases)))
    print("生成: SalesModel.lean / SalesModel.py / SalesSQL.py / sales.sql / bundle_manifest.json")
    return EXIT_OK


def _gate_summary(report: dict[str, Any]) -> None:
    for gate in report.get("gates") or []:
        print("  " + gate["id"] + " " + str(gate["verdict"]) + " · " + str(gate["detail"])[:100])
    print("freeze_ready: " + str(report.get("freeze_ready"))
          + " · blocked: " + (", ".join(report.get("blocked_gates") or []) or "无"))


def cmd_fidelity_run(args: Any) -> int:
    report = run_fidelity(args.bundle, args.request, args.cases,
                          ambiguities_path=args.ambiguities,
                          clarifications_path=args.clarifications,
                          confirmation_path=args.confirmation,
                          out_dir=args.out)
    _gate_summary(report)
    print("tier: " + str(report.get("tier")) + " · contract_digest: " + str(report.get("contract_digest")))
    if args.out:
        print("report: " + str(Path(args.out) / "fidelity_report.json"))
    return EXIT_OK if report.get("freeze_ready") else EXIT_BLOCKED


def cmd_fidelity_confirm(args: Any) -> int:
    conf = confirm_report(args.report, args.reviewer, args.out)
    print("human confirmation: " + str(args.out))
    print("reviewer: " + str(conf.get("reviewer")) + " · contract_digest: " + str(conf.get("contract_digest")))
    return EXIT_OK


def cmd_contract_freeze(args: Any) -> int:
    try:
        contract = freeze_contract(args.report, args.confirmation, args.out)
    except ContractError as exc:
        print("冻结失败: " + str(exc), file=sys.stderr)
        return EXIT_BLOCKED
    print("contract frozen: " + str(args.out))
    print("contract_hash: " + str(contract.get("contract_hash"))
          + " · evidence_tier: " + str(contract.get("evidence_tier")))
    return EXIT_OK


def cmd_contract_diff(args: Any) -> int:
    diff = contract_diff(args.old, args.new, old_is_contract=args.old_contract)
    print(json.dumps(diff, ensure_ascii=False, indent=2))
    return EXIT_OK if diff.get("class") in {"equivalent", "strengthen"} else EXIT_BLOCKED


def cmd_proposal_review(args: Any) -> int:
    decision = review_proposal(args.proposal)
    print(json.dumps(decision, ensure_ascii=False, indent=2))
    return EXIT_OK if decision.get("decision") == "allowed" else EXIT_BLOCKED


def cmd_verify(args: Any) -> int:
    contract = load_json(args.contract)
    receipts_data = load_json(args.receipts)
    rows = receipts_data.get("receipts") if isinstance(receipts_data, dict) else receipts_data
    receipts = {}
    for row in rows or []:
        rec = receipt_from_dict(row)
        receipts[rec.check_id] = rec
    result = evaluate_v2(str(contract.get("contract_hash")), contract.get("requirements") or [], receipts)
    print("overall: " + str(result.get("overall")))
    for row in result.get("requirements") or []:
        print("  " + str(row.get("requirement_id")) + ": " + str(row.get("verdict"))
              + "（min " + str(row.get("min_tier")) + "）")
    if args.out:
        write_json(args.out, result)
    return EXIT_OK if result.get("overall") == "pass" else EXIT_BLOCKED


def cmd_run_agent(args: Any) -> int:
    run = run_agent(args.input, args.agent, args.out, timeout_sec=args.timeout,
                    agent_python=args.agent_python, contract_path=args.contract)
    print("run: " + str(Path(args.out) / "run.json"))
    print("exit_code: " + str(run.get("exit_code")) + " · trace complete: " + str(run.get("trace", {}).get("complete"))
          + " · events " + str(run.get("trace", {}).get("events")))
    for name, meta in (run.get("artifacts") or {}).items():
        print("  artifact " + name + " · " + str(meta.get("sha256"))[:16])
    if run.get("stderr"):
        print(run["stderr"][-1200:], file=sys.stderr)
    return EXIT_OK if run.get("exit_code") == 0 and run.get("trace", {}).get("complete") else EXIT_BLOCKED


def cmd_verify_run(args: Any) -> int:
    report = verify_run(args.contract, args.run, args.bundle, out_dir=args.out, repo_root=Path("."))
    print("verification: " + str(report.get("verdict", {}).get("overall")))
    for row in report.get("verdict", {}).get("requirements") or []:
        print("  " + str(row.get("requirement_id")) + ": " + str(row.get("verdict")))
    model = report.get("model_evidence") or {}
    print("runtime tier: " + report["tier_summary"]["runtime"] + " · model evidence tier: " + str(model.get("tier"))
          + " · T3 theorems: " + ", ".join(model.get("theorems") or []))
    print("trace complete: " + str((report.get("trace") or {}).get("complete")))
    if report["evidence_issues"]:
        print("evidence issues: " + ", ".join(report["evidence_issues"]))
    print("report: " + str(Path(args.out) / "verify_report.json") if args.out else "report: (not written)")
    return EXIT_OK if report.get("verdict", {}).get("overall") == "pass" else EXIT_BLOCKED


def cmd_proof_check(args: Any) -> int:
    proof = check_domain_proof(args.domain, args.out)
    print("domain proof: " + str(proof.get("status")) + " · tier " + str(proof.get("tier"))
          + " · compile " + str((proof.get("compile") or {}).get("ok")))
    print("theorems: " + ", ".join(proof.get("theorems") or []))
    audit = proof["axiom_audit"]
    print("axiom audit: " + ("pass" if audit["ok"] else json.dumps(audit, ensure_ascii=False)))
    if proof.get("forbidden_hits"):
        print("forbidden: " + ", ".join(proof["forbidden_hits"]), file=sys.stderr)
    return EXIT_OK if proof.get("status") == "proved" else EXIT_BLOCKED


def cmd_contract_attach(args: Any) -> int:
    try:
        contract = attach_proof(args.contract, args.proof, args.out)
    except ValueError as exc:
        print("挂载失败: " + str(exc), file=sys.stderr)
        return EXIT_BLOCKED
    print("contract (T3 model evidence): " + str(args.out))
    print("contract_hash: " + str(contract.get("contract_hash"))
          + " · model_evidence_tier: " + str(contract.get("model_evidence_tier")))
    return EXIT_OK


def cmd_drt(args: Any) -> int:
    result = run_drt(args.bundle, n=args.n)
    print("DRT: n=" + str(result.get("n")) + " · ok=" + str(result.get("ok"))
          + " · mismatches=" + str(len(result.get("mismatches") or [])))
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("report: " + str(args.out))
    return EXIT_OK if result.get("ok") else EXIT_BLOCKED


def cmd_llm_propose(args: Any) -> int:
    schema = load_json(args.schema, {}) if args.schema else {}
    profile = load_json(args.data_profile, {}) if args.data_profile else {}
    failure = load_json(args.failure_context, {}) if args.failure_context else {}
    requirements = load_json(args.requirements, []) if args.requirements else []
    request = FdeRequest(
        task_id=args.task_id,
        data_profile=profile,
        proposition=args.proposition,
        schema_version=args.schema_version,
        schema=schema,
        failure_context=failure,
        requirements=requirements,
    )
    try:
        key = load_api_key(args.api_key_file)
        client = DeepSeekClient(key, model=args.model, endpoint=args.endpoint, timeout=args.timeout)
        agent = DeepSeekFdeAgent(client, max_tokens=args.max_tokens)
        proposal = agent.propose(request)
    except Exception as exc:
        print("LLM FDE 调用失败: " + str(exc), file=sys.stderr)
        return EXIT_ERROR
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"request": {"task_id": args.task_id,
                                           "proposition": args.proposition,
                                           "schema_version": args.schema_version},
                               "proposal": proposal.to_dict()}, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    rec = proposal.call_record
    usage = rec.get("usage") or {}
    print("LLM FDE proposal: " + str(out))
    print("provider=deepseek · model=" + str(rec.get("model"))
          + " · latency=" + str(rec.get("latency_ms")) + "ms"
          + " · tokens=" + str(usage.get("total_tokens") or usage.get("completion_tokens") or "-"))
    print("schema_patches " + str(len(proposal.schema_patches))
          + " · propositions " + str(len(proposal.propositions))
          + " · assumptions " + str(len(proposal.assumptions)))
    for patch in proposal.schema_patches[:5]:
        print("  patch: " + patch)
    return EXIT_OK


def cmd_doctor(args: Any) -> int:
    cfg = load_config()
    lean = find_lean(cfg)
    print("lean: " + (str(lean) if lean else "未找到"))
    print("python: " + sys.version.split()[0])
    return EXIT_OK if lean else EXIT_BLOCKED


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="leval", description="Lean-4-Agent-Eval × AI FDE 保证平面 MVP")
    sub = parser.add_subparsers(dest="command", required=True)

    ontology = sub.add_parser("ontology", help="Ontology IR")
    onto_sub = ontology.add_subparsers(dest="ontology_action", required=True)
    propose = onto_sub.add_parser("propose", help="已确认请求 + 数据画像 -> IR")
    propose.add_argument("--request", default=REQUEST_DEFAULT)
    propose.add_argument("--data", default=DATA_DEFAULT)
    propose.add_argument("--out", default=BUILD_DEFAULT + "/ontology")
    propose.set_defaults(func=cmd_ontology_propose)
    validate = onto_sub.add_parser("validate", help="校验 IR")
    validate.add_argument("--ir", required=True)
    validate.add_argument("--data-profile", default=None)
    validate.add_argument("--request", default=None)
    validate.set_defaults(func=cmd_ontology_validate)

    formalize = sub.add_parser("formalize", help="IR + Spec-DSL -> Lean/Python/SQL bundle")
    formalize.add_argument("--ontology", default=BUILD_DEFAULT + "/ontology/ir.json")
    formalize.add_argument("--spec", default=SPEC_DEFAULT)
    formalize.add_argument("--request", default=REQUEST_DEFAULT)
    formalize.add_argument("--data", default=DATA_DEFAULT)
    formalize.add_argument("--cases", default=CASES_DEFAULT)
    formalize.add_argument("--out", default=BUILD_DEFAULT + "/bundle")
    formalize.set_defaults(func=cmd_formalize)

    fidelity = sub.add_parser("fidelity", help="保真度门禁 G1–G9")
    fid_sub = fidelity.add_subparsers(dest="fidelity_action", required=True)
    frun = fid_sub.add_parser("run", help="运行门禁，输出 FidelityReport")
    frun.add_argument("--bundle", default=BUILD_DEFAULT + "/bundle")
    frun.add_argument("--request", default=REQUEST_DEFAULT)
    frun.add_argument("--cases", default=CASES_DEFAULT)
    frun.add_argument("--ambiguities", default=AMBIGUITIES_DEFAULT)
    frun.add_argument("--clarifications", default=CLARIFICATIONS_DEFAULT)
    frun.add_argument("--confirmation", default=None)
    frun.add_argument("--out", default=BUILD_DEFAULT + "/fidelity")
    frun.set_defaults(func=cmd_fidelity_run)
    fconfirm = fid_sub.add_parser("confirm", help="人工审阅后签署确认文件（演示）")
    fconfirm.add_argument("--report", default=BUILD_DEFAULT + "/fidelity/fidelity_report.json")
    fconfirm.add_argument("--reviewer", default="demo-business-owner")
    fconfirm.add_argument("--out", default=BUILD_DEFAULT + "/confirmation.json")
    fconfirm.set_defaults(func=cmd_fidelity_confirm)

    contract = sub.add_parser("contract", help="冻结合同 / 强弱比较")
    con_sub = contract.add_subparsers(dest="contract_action", required=True)
    freeze = con_sub.add_parser("freeze", help="冻结合同")
    freeze.add_argument("--report", default=BUILD_DEFAULT + "/fidelity_final/fidelity_report.json")
    freeze.add_argument("--confirmation", default=BUILD_DEFAULT + "/confirmation.json")
    freeze.add_argument("--out", default=BUILD_DEFAULT + "/contract.frozen.json")
    freeze.set_defaults(func=cmd_contract_freeze)
    diff = con_sub.add_parser("diff", help="合同强弱分类")
    diff.add_argument("--old", required=True)
    diff.add_argument("--new", required=True)
    diff.add_argument("--old-contract", action="store_true", help="old 是冻结合同 JSON（默认是 spec.dsl）")
    diff.set_defaults(func=cmd_contract_diff)
    attach = con_sub.add_parser("attach-proof", help="把 T3 domain proof 挂到合同（新版本）")
    attach.add_argument("--contract", default=BUILD_DEFAULT + "/contract.frozen.json")
    attach.add_argument("--proof", default=BUILD_DEFAULT + "-m3/proof_report.json")
    attach.add_argument("--out", default=BUILD_DEFAULT + "/contract.t3.json")
    attach.set_defaults(func=cmd_contract_attach)

    proposal = sub.add_parser("proposal", help="FDE 提案门禁")
    prop_sub = proposal.add_subparsers(dest="proposal_action", required=True)
    review = prop_sub.add_parser("review", help="审阅合同/本体提案")
    review.add_argument("--proposal", required=True)
    review.set_defaults(func=cmd_proposal_review)

    run_agent_cmd = sub.add_parser("run", help="M3：运行真实 agent（沙箱 + trace 采集）")
    run_agent_cmd.add_argument("--contract", default=BUILD_DEFAULT + "/contract.t3.json")
    run_agent_cmd.add_argument("--agent", default="examples/fde/sales/agent/sales_agent.py")
    run_agent_cmd.add_argument("--input", default="examples/fde/sales/agent/input")
    run_agent_cmd.add_argument("--out", default=BUILD_DEFAULT + "-m3/run")
    run_agent_cmd.add_argument("--timeout", type=int, default=120)
    run_agent_cmd.add_argument("--agent-python", default=None)
    run_agent_cmd.set_defaults(func=cmd_run_agent)

    verify_run_cmd = sub.add_parser("verify-run", help="M3：真实 run → Receipt v2 / Verdict v2")
    verify_run_cmd.add_argument("--contract", default=BUILD_DEFAULT + "/contract.t3.json")
    verify_run_cmd.add_argument("--run", default=BUILD_DEFAULT + "-m3/run")
    verify_run_cmd.add_argument("--bundle", default=BUILD_DEFAULT + "/bundle")
    verify_run_cmd.add_argument("--out", default=BUILD_DEFAULT + "-m3/verify")
    verify_run_cmd.set_defaults(func=cmd_verify_run)

    drt = sub.add_parser("drt", help="Python ↔ SQL 随机差分")
    drt.add_argument("--bundle", default=BUILD_DEFAULT + "/bundle")
    drt.add_argument("--n", type=int, default=10000)
    drt.add_argument("--out", default=BUILD_DEFAULT + "-m3/drt.json")
    drt.set_defaults(func=cmd_drt)

    proof = sub.add_parser("proof", help="T3 domain proof")
    proof_sub = proof.add_subparsers(dest="proof_action", required=True)
    proof_check = proof_sub.add_parser("check", help="检查 Domain/Sales.lean")
    proof_check.add_argument("--domain", default="formal/Lean4AgentEval/Domain/Sales.lean")
    proof_check.add_argument("--out", default=BUILD_DEFAULT + "-m3/proof_report.json")
    proof_check.set_defaults(func=cmd_proof_check)

    llm = sub.add_parser("llm-propose", help="在线 DeepSeek FDE 生成候选 schema/propositions（不裁决）")
    llm.add_argument("--task-id", required=True)
    llm.add_argument("--proposition", required=True)
    llm.add_argument("--schema", default=None, help="当前 DynamicSchema JSON")
    llm.add_argument("--data-profile", default=None, help="数据画像 JSON")
    llm.add_argument("--failure-context", default=None, help="失败门禁/反例 JSON")
    llm.add_argument("--requirements", default=None, help="requirements JSON array")
    llm.add_argument("--schema-version", type=int, default=0)
    llm.add_argument("--model", default=DEFAULT_MODEL,
                     help="DeepSeek 模型；当前 API 支持 deepseek-v4-pro / deepseek-flash，v4.1 会 400")
    llm.add_argument("--endpoint", default="https://api.deepseek.com/chat/completions")
    llm.add_argument("--api-key-file", default=None, help="apikey.md 路径；也可用 DEEPSEEK_API_KEY_FILE / DEEPSEEK_API_KEY")
    llm.add_argument("--max-tokens", type=int, default=6000)
    llm.add_argument("--timeout", type=float, default=120)
    llm.add_argument("--out", default=BUILD_DEFAULT + "-llm/proposal.json")
    llm.set_defaults(func=cmd_llm_propose)

    verify = sub.add_parser("verify", help="Receipt v2 -> Verdict v2")
    verify.add_argument("--contract", default=BUILD_DEFAULT + "/contract.frozen.json")
    verify.add_argument("--receipts", required=True)
    verify.add_argument("--out", default=None)
    verify.set_defaults(func=cmd_verify)

    doctor = sub.add_parser("doctor", help="环境检查")
    doctor.set_defaults(func=cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print("错误: " + str(exc), file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
