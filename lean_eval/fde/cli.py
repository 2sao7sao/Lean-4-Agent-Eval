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
from .contract import ContractError, contract_diff, freeze_contract, review_proposal
from .compiler import compile_bundle
from .dsl import load_dsl, typecheck
from .fidelity import confirm_report, load_json, run_fidelity
from .ir import diff_ir, load_json as load_json_ir, profile_from_csv, propose_ir, validate_ir, write_json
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

    proposal = sub.add_parser("proposal", help="FDE 提案门禁")
    prop_sub = proposal.add_subparsers(dest="proposal_action", required=True)
    review = prop_sub.add_parser("review", help="审阅合同/本体提案")
    review.add_argument("--proposal", required=True)
    review.set_defaults(func=cmd_proposal_review)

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
