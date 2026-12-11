"""lean_eval.leanify — FDE Ontology → Lean 定理陈述骨架（自动形式化 v1）。

边界（必须诚实）：
* 本模块自动生成的是 **可编译的 Lean 定理陈述**，不是已证明的定理；证明义务用 sorry 标记。
* statement 的语义是否忠实于业务，需要 reviewer 确认；自动生成只保证语法与类型可检查。
* 数据来自 ontology 的 formal_targets[].data，写入 Lean 后以 data_hash 绑定；
  数据变化会改变生成文件哈希，避免"证明对了但数据是旧的"。

v1 支持模板：graph_invariants（有限图上的可达/无环/度数/关系值域）。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .config import load_config
from .lean_runner import find_lean
from .ontology import load_ontology, validate_ontology
from .util import ensure_dir, sha256_obj, sha256_text, write_json, write_text

TEMPLATES = {"graph_invariants"}


class LeanifyError(ValueError):
    pass


def _lean_bool(value: Any) -> str:
    return "true" if value else "false"


def _nat_list(values: Any) -> str:
    return "[" + ", ".join(str(int(v)) for v in values) + "]"


def _pair_list(values: Any) -> str:
    return "[" + ", ".join("(" + str(int(a)) + ", " + str(int(b)) + ")" for a, b in values) + "]"


def _render_graph_template(target: dict[str, Any]) -> str:
    data = target.get("data") or {}
    ns = str(data.get("namespace") or "FdeGraph")
    start = int(data.get("start", 0))
    all_nodes = data.get("all_nodes") or []
    endings = data.get("endings") or []
    choice_nodes = data.get("choice_nodes") or []
    story_nodes = data.get("story_nodes") or []
    edges = data.get("edges") or []
    relations = data.get("relations") or []
    lines: list[str] = []
    lines.append("import Init")
    lines.append("")
    lines.append("/-!")
    lines.append("# 自动生成的 Lean 证明义务骨架（FDE ontology → Lean v1）")
    lines.append("")
    lines.append("- 模板: graph_invariants")
    lines.append("- 生成器只保证定理陈述可编译，不保证已证明；sorry 表示待证。")
    lines.append("- 定理陈述的语义需业务 + 形式化 reviewer 确认（trust.statement_review）。")
    lines.append("- 数据哈希: " + sha256_obj(data)[:16])
    lines.append("-/")
    lines.append("")
    lines.append("namespace " + ns)
    lines.append("")
    lines.append("def start : Nat := " + str(start))
    lines.append("")
    lines.append("def allNodes : List Nat := " + _nat_list(all_nodes))
    lines.append("def endings : List Nat := " + _nat_list(endings))
    lines.append("def choiceNodes : List Nat := " + _nat_list(choice_nodes))
    lines.append("def storyNodes : List Nat := " + _nat_list(story_nodes))
    lines.append("")
    lines.append("def edges : List (Nat × Nat) := " + _pair_list(edges))
    lines.append("")
    lines.append("structure EdgeRel where")
    lines.append("  src : Nat")
    lines.append("  dst : Nat")
    lines.append("  relation : String")
    lines.append("deriving Repr, DecidableEq")
    lines.append("")
    if relations:
        rel_items = []
        for item in relations:
            if isinstance(item, dict):
                a, b, rel = item.get("src"), item.get("dst"), item.get("relation")
            else:
                a, b, rel = item[0], item[1], item[2]
            rel_items.append("{ src := " + str(int(a)) + ", dst := " + str(int(b))
                             + ', relation := "' + str(rel) + '" }')
        lines.append("def edgeRelations : List EdgeRel := [")
        lines.append("  " + ",\n  ".join(rel_items))
        lines.append("]")
    else:
        lines.append("def edgeRelations : List EdgeRel := []")
    lines.append("")
    lines.append("def outDegree (n : Nat) : Nat := (edges.filter (fun e => e.1 = n)).length")
    lines.append("")
    lines.append("inductive Path : Nat → Nat → Prop")
    lines.append("  | refl (n : Nat) : Path n n")
    lines.append("  | step {a b c : Nat} (h : (a, b) ∈ edges) (rest : Path b c) : Path a c")
    lines.append("")
    lines.append("inductive PathPos : Nat → Nat → Prop")
    lines.append("  | step {a b c : Nat} (h : (a, b) ∈ edges) (rest : Path b c) : PathPos a c")
    lines.append("")
    lines.append("/-- 已自动附带并证明的辅助引理。 -/")
    lines.append("theorem path_trans {a b c : Nat} (h1 : Path a b) (h2 : Path b c) : Path a c := by")
    lines.append("  induction h1 with")
    lines.append("  | refl => exact h2")
    lines.append("  | step h rest ih => exact Path.step h (ih h2)")
    lines.append("")
    seen = {"path_trans"}
    for theorem in target.get("theorems") or []:
        name = str(theorem.get("name") or "").strip()
        statement = str(theorem.get("statement") or "").strip()
        if not name or not statement or name in seen:
            continue
        if not name.replace("_", "").replace(".", "").isalnum():
            raise LeanifyError("定理名不合法: " + name)
        seen.add(name)
        lines.append("/-- 业务命题: " + str(theorem.get("description") or "") + " -/")
        lines.append("theorem " + name + " : " + statement + " := by")
        lines.append("  sorry")
        lines.append("")
    lines.append("end " + ns)
    lines.append("")
    return "\n".join(lines)


def generate_lean(ontology_path: str | Path, out_dir: str | Path,
                  check: bool = False, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    path = Path(ontology_path)
    base = path.resolve().parent
    ontology = load_ontology(path)
    errors, warnings = validate_ontology(ontology, root=base)
    if errors:
        raise LeanifyError("ontology 校验失败: " + "; ".join(errors[:8]))
    targets = ontology.get("formal_targets") or []
    if not targets:
        raise LeanifyError("ontology 没有 formal_targets，没有可生成 Lean 的证明义务")
    out = ensure_dir(out_dir)
    manifest: dict[str, Any] = {
        "ontology_id": ontology.get("ontology_id"),
        "ontology_hash": sha256_obj(ontology),
        "generated_by": "leanify.v1",
        "proof_status": "sorry",
        "files": [],
        "warnings": warnings,
    }
    for target in targets:
        template = target.get("template")
        if template not in TEMPLATES:
            raise LeanifyError("模板 " + str(template) + " 尚未实现（v1 支持: " + ", ".join(sorted(TEMPLATES)) + "）")
        if template == "graph_invariants":
            text = _render_graph_template(target)
        else:
            raise LeanifyError("未知模板: " + str(template))
        data = target.get("data") or {}
        ns = str(data.get("namespace") or "FdeGraph")
        file_name = str(target.get("lean_file") or (ns + ".lean"))
        lean_path = out / file_name
        write_text(lean_path, text)
        file_hash = sha256_text(text)
        compile_result = None
        if check:
            cfg = cfg or load_config()
            lean = find_lean(cfg)
            if not lean:
                compile_result = {"available": False, "ok": None, "stderr": "Lean 不可用"}
            else:
                proc = subprocess.run([lean, str(lean_path.resolve())], cwd=str(out),
                                      capture_output=True, text=True, timeout=120)
                compile_result = {
                    "available": True, "ok": proc.returncode == 0,
                    "exit_code": proc.returncode,
                    "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:],
                }
        entry = {
            "template": template,
            "proof_status": "sorry",
            "statement_review": (target.get("trust") or {}).get("statement_review", "pending"),
            "namespace": ns,
            "file": str(lean_path),
            "file_hash": file_hash,
            "data_hash": sha256_obj(data),
            "theorems": [{"name": str(t.get("name")), "statement": str(t.get("statement"))}
                         for t in target.get("theorems") or []],
            "trust": target.get("trust") or {},
            "compile": compile_result,
        }
        manifest["files"].append(entry)
    write_json(out / "lean_manifest.json", manifest)
    return manifest
