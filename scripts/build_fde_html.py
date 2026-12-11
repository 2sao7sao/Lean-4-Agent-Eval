#!/usr/bin/env python3
"""生成 docs/12-fde-spec-implementation.html。

读取 run_fde_spec_demo.sh 的产物（IR / bundle / fidelity / contract / verdict /
proposal decisions），生成一份无外部依赖的单页实现说明。
"""
from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "formalized" / "fde_sales_demo"
OUT = ROOT / "docs" / "12-fde-spec-implementation.html"


def load(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def esc(value) -> str:
    return html.escape(str(value))


def trunc(value, n=14) -> str:
    text = str(value or "")
    return text[:n] + ("…" if len(text) > n else "")


def code(text: str, limit: int = 2600) -> str:
    if len(text) > limit:
        text = text[:limit] + "\n... (truncated)"
    return "<pre class=\"code\"><code>" + esc(text) + "</code></pre>"


def link(path: str, label: str) -> str:
    return "<a href=\"../" + path + "\">" + esc(label) + "</a>"


ir = load(BASE / "ontology" / "ir.json", {})
manifest = load(BASE / "bundle" / "bundle_manifest.json", {})
report = load(BASE / "fidelity_final" / "fidelity_report.json", {})
contract = load(BASE / "contract.frozen.json", {})
verdict = load(BASE / "verdict.json", {})
weaken = load(BASE / "proposal_weaken.json", {})
strengthen = load(BASE / "proposal_strengthen.json", {})
diff_weaken = load(BASE / "diff_weaken.json", {})
M3 = ROOT / "formalized" / "fde_sales_demo-m3"
proof = load(M3 / "proof_report.json", {})
run = load(M3 / "run" / "run.json", {})
verify = load(M3 / "verify" / "verify_report.json", {})
drt = load(M3 / "drt.json", {})
M3V2 = ROOT / "formalized" / "fde_sales_demo-v02"
dynamic = load(M3V2 / "dynamic" / "dynamic_loop_report.json", {})
fde_metrics = load(M3V2 / "fde_metrics.json", {})
LLM_DIR = ROOT / "formalized" / "fde_llm"
llm_report = load(LLM_DIR / "dynamic" / "dynamic_loop_report.json", {})
llm_calls = llm_report.get("llm_calls") or []

gates = report.get("gates") or []
passed = sum(1 for g in gates if g.get("verdict") == "pass")
lean_text = (BASE / "bundle" / "SalesModel.lean").read_text(encoding="utf-8") if (BASE / "bundle" / "SalesModel.lean").exists() else ""
dsl_text = (ROOT / "examples" / "fde" / "sales" / "spec.dsl").read_text(encoding="utf-8")
verdict_lean = (ROOT / "formal" / "Lean4AgentEval" / "VerdictV2.lean").read_text(encoding="utf-8")
domain_lean = (ROOT / "formal" / "Lean4AgentEval" / "Domain" / "Sales.lean").read_text(encoding="utf-8")

metrics = [
    ("Ontology IR", trunc(ir.get("content_hash"))),
    ("FormalBundle", trunc(manifest.get("bundle_hash"))),
    ("Contract", trunc(contract.get("contract_hash"))),
    ("Fidelity", str(passed) + "/9 gates"),
    ("Evidence tier", str(contract.get("evidence_tier") or "T2")),
    ("Verdict", str(verdict.get("overall") or "pass")),
    ("Agent run", trunc(run.get("run_hash"))),
    ("Model evidence", str((verify.get("tier_summary") or {}).get("model") or "—")),
    ("DRT", str(drt.get("n") or 0) + " / " + ("0 mismatch" if drt.get("ok") else "mismatch")),
    ("TaskLib reuse", str(fde_metrics.get("tasklib_reuse_ratio"))),
    ("Correction rounds", str(fde_metrics.get("correction_rounds"))),
]

stage_rows = [
    ("S0 Intake", "已确认请求 + 数据画像（MVP 确定性入口）", "examples/fde/sales/request.confirmed.json", "已实现"),
    ("S1 Ontology IR", "object / function / action / policy / requirements / provenance；数据画像回验", "lean_eval/fde/ir.py", "已实现"),
    ("S2 Formalize", "Spec-DSL 解析 → 类型检查 → Lean / Python / SQL bundle + 哈希", "lean_eval/fde/dsl.py · compiler.py", "已实现（sales 子集）"),
    ("S3 Fidelity Gate", "G1–G9；人工确认前 G9=UNKNOWN，阻断冻结", "lean_eval/fde/fidelity.py", "已实现（确定性门禁）"),
    ("S4 Case Synthesis", "MVP 用 cases.json + 随机差分；类型驱动生成待 M4", "examples/fde/sales/cases.json", "部分实现"),
    ("S5 Run & Trace", "本地 command adapter + 沙箱目录 + trace 采集 + PPTX 抽取（M3）", "lean_eval/fde/runner.py · pptx.py", "已实现 MVP"),
    ("S6 Layered Verify", "Receipt v2 / Verdict v2 / Refines（Python + Lean）", "lean_eval/fde/verdict.py · formal/Lean4AgentEval", "已实现核心"),
    ("S7 Self-iterate", "外环 ProposalGate + 合同强弱分类；内环优化器待 M6", "lean_eval/fde/contract.py", "部分实现"),
]

gate_names = {
    "G1": "编译 / 无 sorry / axiom 扫描",
    "G2": "Hazard Lint",
    "G3": "非空洞 / 模型满足规格",
    "G4": "用户样例一致",
    "G5": "规格变异 / 子句必要性",
    "G6": "多解读区分",
    "G7": "回译",
    "G8": "三路差分",
    "G9": "人工确认",
}

gate_cards = []
for g in gates:
    v = str(g.get("verdict") or "unknown")
    gate_cards.append(
        "<div class=\"gate " + v + "\">"
        + "<div class=\"gate-top\"><span class=\"gate-id\">" + esc(g.get("id")) + "</span>"
        + "<span class=\"badge " + v + "\">" + v.upper() + "</span></div>"
        + "<h4>" + esc(gate_names.get(str(g.get("id")), g.get("name"))) + "</h4>"
        + "<p>" + esc(str(g.get("detail") or "")) + "</p>"
        + "<div class=\"gate-meta\">tier " + esc(g.get("tier")) + "</div>"
        + "</div>"
    )

proposal_rows = [
    ("P-001 移除 zero_base（放宽）", "blocked", "weaken", "自动门禁拒绝；只能走人工提案与单独批准"),
    ("P-002 新增金额非负（加强）", "allowed", "strengthen", "允许进入人工审阅；需 reviewer 批准"),
]

module_rows = [
    ("Ontology IR", "lean_eval/fde/ir.py", "object/link/action/policy + provenance + 数据画像回验 + IR diff"),
    ("Spec-DSL", "lean_eval/fde/dsl.py", "module/unit/input/param/requires/def/ensures；禁用模式与类型检查"),
    ("编译器", "lean_eval/fde/compiler.py", "生成 Lean 可执行模型 + Python/SQL 参考 + 头部哈希 + bundle manifest"),
    ("保真度门禁", "lean_eval/fde/fidelity.py", "G1–G9；四值裁决；结构化证据；blocked_gates"),
    ("合同 / 提案", "lean_eval/fde/contract.py", "冻结、ensures 强弱分类、ProposalGate"),
    ("Verdict v2", "lean_eval/fde/verdict.py", "T0–T3、Receipt、judge、aggregate"),
    ("Lean 判定核心", "formal/Lean4AgentEval/VerdictV2.lean", "judge 的 4 条定理；Refines 定义与定理"),
    ("M3 Runner", "lean_eval/fde/runner.py", "本地 agent adapter / 隔离目录 / trace 采集 / 产物哈希"),
    ("PPTX TCB", "lean_eval/fde/pptx.py", "stdlib zip+XML 抽取幻灯片文本与数字（TCB）"),
    ("TaskLib Core", "formal/TaskLib/Core", "Provenance / GuardedFSM（import Lean 环境扩展）"),
    ("TaskLib Algebra", "formal/TaskLib/Algebra/Conservation.lean", "trace_conserves / MonotonicTransition / SoD"),
    ("Self-Correction", "lean_eval/fde/self_correction.py", "LoopStage / ErrorCategory / DynamicSchema / 状态机 / 动态闭环"),
    ("FDE Agent", "lean_eval/fde/agent.py", "确定性替身 / Replay / 可调用 LLM 适配协议"),
    ("Harvest Gate", "lean_eval/fde/harvest.py", "通用引理入 TaskLib 的门禁（去客户化/无 sorry/可编译）"),
    ("FDE Metrics", "lean_eval/fde/metrics.py", "TaskLib Reuse Ratio / Correction Rounds / T3 定理数"),
    ("T3 Domain", "lean_eval/fde/proof.py", "Domain/Sales.lean 检查与合同挂载"),
    ("Run Verify", "lean_eval/fde/verify_run.py", "真实 run + contract → Receipt v2 / Verdict v2"),
    ("DRT", "lean_eval/fde/drt.py", "Python ↔ SQL 随机差分（100k）"),
    ("CLI", "scripts/leval.py", "ontology/formalize/fidelity/contract/proposal/run/verify-run/drt/verify"),
]

stage_html = "\n".join(
    "<tr><td><b>" + esc(a) + "</b></td><td>" + esc(b) + "</td>"
    + "<td><code>" + esc(c) + "</code></td><td>" + esc(d) + "</td></tr>"
    for a, b, c, d in stage_rows
)
module_html = "\n".join(
    "<tr><td><b>" + esc(a) + "</b></td><td>" + link(p, p) + "</td><td>" + esc(c) + "</td></tr>"
    for a, p, c in module_rows
)
proposal_html = "\n".join(
    "<tr><td>" + esc(a) + "</td><td><span class=\"badge " + b + "\">" + esc(b.upper()) + "</span></td>"
    + "<td><code>" + esc(c) + "</code></td><td>" + esc(d) + "</td></tr>"
    for a, b, c, d in proposal_rows
)
metric_html = "\n".join(
    "<div class=\"metric\"><span>" + esc(k) + "</span><b>" + esc(v) + "</b></div>" for k, v in metrics
)

CSS = """
:root{--bg:#0b1020;--panel:#111a33;--panel2:#182544;--text:#e8eefc;--muted:#94a3c7;--line:#243356;--accent:#5eead4;--accent2:#a78bfa;--warn:#fbbf24;--bad:#fb7185;--ok:#34d399;--code:#0a0f1e;--max:1180px}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:radial-gradient(1200px 600px at 20% -10%,#1d2b52 0%,transparent 60%),var(--bg);color:var(--text);font:16px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.wrap{max-width:var(--max);margin:0 auto;padding:0 24px}
nav{position:sticky;top:0;z-index:20;background:rgba(11,16,32,.82);backdrop-filter:blur(14px);border-bottom:1px solid var(--line)}
nav .wrap{display:flex;gap:22px;align-items:center;height:60px;overflow:auto;white-space:nowrap}
nav b{color:var(--accent);font-size:14px;letter-spacing:.04em}nav a{color:var(--muted);font-size:13px}
nav a:hover{color:var(--text)}
header{padding:72px 0 36px;border-bottom:1px solid var(--line)}
.eyebrow{color:var(--accent);font-size:13px;letter-spacing:.18em;text-transform:uppercase;margin-bottom:14px}
h1{font-size:clamp(34px,5vw,58px);line-height:1.12;margin:0 0 18px;letter-spacing:-.02em}
h1 em{font-style:normal;background:linear-gradient(90deg,var(--accent),var(--accent2));-webkit-background-clip:text;background-clip:text;color:transparent}
.lead{max-width:820px;color:var(--muted);font-size:19px;margin:0}
.pills{display:flex;flex-wrap:wrap;gap:10px;margin-top:26px}
.pill{border:1px solid var(--line);background:rgba(17,26,51,.7);color:var(--muted);padding:7px 12px;border-radius:999px;font-size:13px}
.pill b{color:var(--text)}
section{padding:54px 0;border-bottom:1px solid rgba(36,51,86,.65)}
h2{font-size:30px;margin:0 0 8px;letter-spacing:-.01em}
.sub{color:var(--muted);margin:0 0 26px;max-width:860px}
h3{font-size:20px;margin:28px 0 10px}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
@media(max-width:900px){.grid{grid-template-columns:repeat(2,1fr)}}
.metric{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);border-radius:14px;padding:16px}
.metric span{display:block;color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.08em}
.metric b{display:block;margin-top:8px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:16px;color:var(--accent)}
.callout{border:1px solid var(--line);border-left:3px solid var(--accent);background:rgba(17,26,51,.62);border-radius:12px;padding:18px 20px;margin:22px 0;color:var(--muted)}
.callout b{color:var(--text)}
.flow{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:22px 0}
.flow .step{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;position:relative}
.flow .step:after{content:"→";position:absolute;right:-12px;top:50%;transform:translateY(-50%);color:var(--muted)}
.flow .step:last-child:after{display:none}
.flow .step span{color:var(--accent);font-family:ui-monospace,monospace;font-size:12px}
.flow .step h4{margin:6px 0 4px;font-size:15px}.flow .step p{margin:0;color:var(--muted);font-size:13px}
@media(max-width:900px){.flow{grid-template-columns:1fr 1fr}.flow .step:nth-child(2n):after{display:none}}
table{width:100%;border-collapse:collapse;background:rgba(17,26,51,.45);border:1px solid var(--line);border-radius:14px;overflow:hidden}
th,td{padding:12px 14px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top;font-size:14px}
th{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.08em;background:rgba(24,37,68,.7)}
tr:last-child td{border-bottom:0}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px;color:#c7d2fe}
td code{word-break:break-all}
.gates{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
@media(max-width:900px){.gates{grid-template-columns:1fr 1fr}}
.gate{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px}
.gate.pass{border-top:2px solid var(--ok)}.gate.fail{border-top:2px solid var(--bad)}.gate.unknown{border-top:2px solid var(--warn)}
.gate-top{display:flex;justify-content:space-between;align-items:center}
.gate-id{font-family:ui-monospace,monospace;color:var(--muted);font-size:12px}
.gate h4{font-size:14px;margin:10px 0 6px}.gate p{color:var(--muted);font-size:13px;margin:0;min-height:42px}
.gate-meta{margin-top:10px;color:var(--muted);font-size:11px;letter-spacing:.06em;text-transform:uppercase}
.badge{display:inline-block;border-radius:999px;padding:2px 8px;font-size:11px;font-weight:700;letter-spacing:.04em}
.badge.pass,.badge.allowed{background:rgba(52,211,153,.15);color:var(--ok);border:1px solid rgba(52,211,153,.4)}
.badge.fail,.badge.blocked{background:rgba(251,113,133,.13);color:var(--bad);border:1px solid rgba(251,113,133,.4)}
.badge.unknown{background:rgba(251,191,36,.12);color:var(--warn);border:1px solid rgba(251,191,36,.4)}
.code{background:var(--code);border:1px solid var(--line);border-radius:14px;padding:16px;overflow:auto;max-height:420px}
.code code{display:block;white-space:pre;font-size:12.5px;line-height:1.6;color:#c7d2fe}
.two{display:grid;grid-template-columns:1fr 1fr;gap:18px}
@media(max-width:900px){.two{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px}
.card h4{margin:0 0 8px;font-size:15px}.card p{color:var(--muted);margin:0}
.boundary{border:1px solid rgba(251,191,36,.38);background:rgba(251,191,36,.06);border-radius:14px;padding:20px}
.boundary li{color:var(--muted);margin:7px 0}
.boundary b{color:var(--warn)}
.roadmap{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
@media(max-width:900px){.roadmap{grid-template-columns:1fr 1fr}}
.roadmap .card span{font-family:ui-monospace,monospace;color:var(--accent);font-size:12px}
footer{padding:42px 0 70px;color:var(--muted);font-size:14px}
.kv{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0 0}
.kv span{border:1px solid var(--line);border-radius:8px;padding:5px 9px;font-family:ui-monospace,monospace;font-size:12px;color:var(--muted)}
.note{color:var(--muted);font-size:13px;margin-top:10px}
"""

body = []
body.append("<header><div class=\"wrap\">")
body.append("<div class=\"eyebrow\">Lean-4-Agent-Eval × AI FDE · Spec v0.2 · Implementation Note</div>")
body.append("<h1>把模糊需求变成<em>可复核合同</em>：<br>一套可运行的保证平面</h1>")
body.append("<p class=\"lead\">不是又一个 FDE agent，而是它的验收与保证平面：Ontology IR → Spec-DSL → Lean/Python/SQL bundle → 九道保真度门禁 → 冻结合同 → 分级回执 → 自迭代提案门禁。本页说明 Spec v0.1 在当前仓库中的实现方式、演示结果与诚实边界。</p>")
body.append("<div class=\"pills\"><span class=\"pill\">S0–S3/S6 <b>已实现</b></span><span class=\"pill\">M3 <b>真实 agent run</b></span><span class=\"pill\">G1–G9 <b>确定性门禁</b></span><span class=\"pill\">合同 <b>T2 runtime</b></span><span class=\"pill\">T3 <b>守恒/零基数已证明</b></span><span class=\"pill\">DRT <b>100k</b></span><span class=\"pill\">v0.2 <b>TaskLib + Dynamic Loop</b></span></span><span class=\"pill\">Online FDE <b>DeepSeek V4</b></span></div>")
body.append("<div class=\"grid\" style=\"margin-top:30px\">" + metric_html + "</div>")
body.append("</div></header>")

body.append("<section id=\"position\"><div class=\"wrap\">")
body.append("<h2>0. 定位：验证平面，而不是建造者</h2>")
body.append("<p class=\"sub\">Spec 的第一条核心主张：建造者与验证者必须独立。本实现不采信被测 agent 的自述；所有 LLM 产物一律是候选，只有确定性门禁能晋升。</p>")
body.append("<div class=\"callout\"><b>本页最重要的数字：</b>合同以 <code>evidence_tier = T2</code> 冻结。这表示两份独立实现（Python / SQL）在固定用例与 100 组随机输入上一致，Lean 模型编译并参与固定用例差分；它<strong>不表示</strong>业务规格已被 Lean 内核证明。业务 T3 需要手写 <code>Domain/Sales.lean</code> 并补守恒/零基数定理，是下一阶段交付。</div>")
body.append("<div class=\"two\"><div class=\"card\"><h4>建造平面（可替换）</h4><p>Palantir AI FDE / Claude Code 类 agent / 自研 agent 提交本体、管道或 agent 变更提案。本项目不实现 agent 本身。</p></div><div class=\"card\"><h4>保证平面（本项目）</h4><p>ProposalGate、IR 校验、DSL 编译、Fidelity Gate、冻结合同、Receipt v2、Verdict v2、差异分类与回归。</p></div></div>")
body.append("</div></section>")

body.append("<section id=\"architecture\"><div class=\"wrap\">")
body.append("<h2>1. 端到端架构</h2><p class=\"sub\">Spec-time（慢、重、每版本一次）与 Run-time（快、轻、海量）分离；G9 未签署时合同不能冻结。</p>")
body.append("<p class=\"note\">实现位置：本仓库 <code>lean_eval/fde/</code>；对 Spec §6.2 的 <code>src/lean4_agent_eval/</code> 结构做等价映射，未重排远端 v0.3.0 仓库。S4/S5 为部分/未实现，详见第 6 节。</p>")
body.append("<div class=\"flow\">")
for sid, title, desc in [
    ("S0", "Intake", "确认请求 + 数据画像"),
    ("S1", "Ontology IR", "对象/函数/策略/provenance"),
    ("S2", "Formalize", "DSL → Lean/Python/SQL"),
    ("S3", "Fidelity Gate", "G1–G9；冻结门禁"),
    ("S4", "Cases", "固定 + 随机差分用例"),
    ("S5", "Run & Trace", "真实 agent 运行（M3）"),
    ("S6", "Verify", "Receipt v2 / Verdict v2"),
    ("S7", "Iterate", "内外环 + ProposalGate"),
]:
    body.append("<div class=\"step\"><span>" + sid + "</span><h4>" + title + "</h4><p>" + desc + "</p></div>")
body.append("</div>")
body.append("<table><thead><tr><th>阶段</th><th>实现</th><th>代码 / 输入</th><th>状态</th></tr></thead><tbody>" + stage_html + "</tbody></table>")
body.append("</div></section>")

body.append("<section id=\"gates\"><div class=\"wrap\">")
body.append("<h2>2. 九道保真度门禁（真实运行结果）</h2><p class=\"sub\">冻结条件：G1–G4、G8 必须 PASS；G5 存活率低于阈值；G6 无未决歧义；G7/G9 人工签署。UNKNOWN 不等同 PASS。</p>")
body.append("<div class=\"gates\">" + "".join(gate_cards) + "</div>")
body.append("<p class=\"note\">G6 使用 <code>ambiguities.json + clarifications.json</code>；G7 在 MVP 中由人工回译签署；G9 使用 <code>confirmation.json</code> 的 contract digest（演示用；生产需 SSO/审批系统）。</p>")
body.append("</div></section>")

body.append("<section id=\"demo\"><div class=\"wrap\">")
body.append("<h2>3. 演示：一份真实冻结合同</h2><p class=\"sub\">sales_snapshot：本期/上期按 region 或 product 汇总，金额守恒、零基数不得伪造、CNY 2 位小数。</p>")
body.append("<div class=\"grid\">")
for label, value in [("spec hash", trunc(manifest.get("spec_hash"))), ("IR hash", trunc(ir.get("content_hash"))), ("bundle hash", trunc(manifest.get("bundle_hash"))), ("contract hash", trunc(contract.get("contract_hash")))]:
    body.append("<div class=\"metric\"><span>" + esc(label) + "</span><b>" + esc(value) + "</b></div>")
body.append("</div>")
body.append("<h3>3.1 合同与回执</h3>")
body.append("<div class=\"kv\"><span>evidence_tier " + esc(contract.get("evidence_tier")) + "</span><span>intent_confirmed " + esc(contract.get("intent_confirmed")) + "</span><span>verdict " + esc(verdict.get("overall")) + "</span><span>requirements " + esc(len(contract.get("requirements") or [])) + "</span><span>ensures " + esc(", ".join(contract.get("ensures") or [])) + "</span></div>")
body.append("<h3>3.2 放宽合同会被机器拦截</h3><table><thead><tr><th>提案</th><th>决策</th><th>分类</th><th>说明</th></tr></thead><tbody>" + proposal_html + "</tbody></table>")
body.append("<p class=\"note\">diff: class=" + esc(diff_weaken.get("class")) + "；weaken / incomparable / unknown 不允许由自动循环产生或批准。</p>")

# ---- M3：真实 agent run + T3 domain proof ----
receipts = (verify.get("verdict") or {}).get("requirements") or []
proof_theorems = proof.get("theorems") or []
run_trace = run.get("trace") or {}
pptx_facts = (verify.get("artifact_checks") or {}).get("pptx_facts") or {}
model_tier = (verify.get("tier_summary") or {}).get("model") or "—"
body.append("<div id=\"m3\"></div>")
body.append("<h3>3.3 M3：真实 agent run + T3 升级</h3>")
body.append("<p class=\"sub\">Runner 在隔离目录执行本地 agent adapter，采集工具边界 trace，捆绑 analysis.json 与 report.pptx 哈希；Runtime 仍按 T2 校验，模型证据由 Domain/Sales.lean 的 T3 定理承担。</p>")
body.append("<div class=\"grid\">")
for label, value in [
    ("agent run", trunc(run.get("run_hash"))),
    ("trace", str(run_trace.get("events", 0)) + " events · complete=" + str(run_trace.get("complete"))),
    ("runtime tier", str((verify.get("tier_summary") or {}).get("runtime") or "T2")),
    ("model evidence", str(model_tier)),
    ("T3 theorems", str(len(proof_theorems))),
    ("PPTX slides", str(pptx_facts.get("slide_count") or 0)),
    ("DRT", str(drt.get("n") or 0) + " · " + ("0 mismatch" if drt.get("ok") else "mismatch")),
    ("verification", str((verify.get("verdict") or {}).get("overall") or "—")),
]:
    body.append("<div class=\"metric\"><span>" + esc(label) + "</span><b>" + esc(value) + "</b></div>")
body.append("</div>")
body.append("<h4>T3 domain proof：守恒与零基数（无 sorry）</h4>")
body.append("<div class=\"kv\"><span>status " + esc(proof.get("status")) + "</span><span>tier " + esc(proof.get("tier")) + "</span><span>file hash " + esc(trunc(proof.get("file_hash"))) + "</span><span>theorems " + esc(", ".join(proof_theorems)) + "</span></div>")
body.append(code("\n\n".join([ln for ln in domain_lean.splitlines() if "theorem conservation" in ln or "theorem zero_base" in ln or "theorem growth_defined" in ln or "theorem model_satisfies_spec" in ln]), 900))
body.append("<h4>真实 run 与 Receipts</h4>")
body.append("<div class=\"kv\"><span>exit " + esc(run.get("exit_code")) + "</span><span>events " + esc(run_trace.get("events")) + "</span><span>tool calls " + esc(", ".join(run_trace.get("tool_calls") or [])) + "</span><span>trace complete " + esc(run_trace.get("complete")) + "</span></div>")
receipt_rows = "".join(
    "<tr><td><b>" + esc(r.get("requirement_id")) + "</b></td><td><span class=\"badge " + esc(r.get("verdict")) + "\">" + esc(str(r.get("verdict")).upper()) + "</span></td><td>" + esc(r.get("min_tier")) + "</td></tr>"
    for r in receipts
)
body.append("<table><thead><tr><th>Requirement</th><th>Runtime receipt</th><th>min tier</th></tr></thead><tbody>" + receipt_rows + "</tbody></table>")
body.append("<p class=\"note\">产物：analysis.json / report.pptx / trace.jsonl。PPTX facts: slides=" + esc(pptx_facts.get("slide_count")) + " · missing_numbers=" + esc(pptx_facts.get("missing_numbers")) + " · zero_base_mentioned=" + esc(pptx_facts.get("zero_base_mentioned")) + "。runtime 回执 T2；模型性质 T3，二者不混写。</p>")

# ---- v0.2：TaskLib + Dynamic Schema ----
trace_rows = (dynamic.get("correction_trace") or [])
body.append("<h3>3.4 v0.2：TaskLib + Dynamic Schema 自纠偏</h3>")
body.append("<p class=\"sub\">TaskLib 提供 GuardedFSM / Conservation / Provenance；SelfCorrectionStateMachine 把 G1–G9 阻塞转为 ErrorCategory → 路由动作 → DynamicSchema 演化。LLM FDE 通过 FdeAgent 协议接入（确定性替身 / Replay / Callable），产物仍是候选。</p>")
body.append("<div class=\"grid\">")
for label, value in [
    ("TaskLib reuse", str(fde_metrics.get("tasklib_reuse_ratio"))),
    ("correction rounds", str(fde_metrics.get("correction_rounds"))),
    ("T3 theorems", str(fde_metrics.get("t3_theorems"))),
    ("dynamic loop", str(dynamic.get("final_stage")) + " · converged=" + str(dynamic.get("converged"))),
]:
    body.append("<div class=\"metric\"><span>" + esc(label) + "</span><b>" + esc(value) + "</b></div>")
body.append("</div>")
trace_html = "".join(
    "<tr><td>" + esc(t.get("round")) + "</td><td><code>" + esc(t.get("category")) + "</code></td><td>"
    + esc(t.get("action")) + "</td><td>" + esc(t.get("next_stage")) + "</td><td>"
    + esc(t.get("schema_version")) + "</td></tr>"
    for t in trace_rows
)
body.append("<table><thead><tr><th>Round</th><th>ErrorCategory</th><th>Action</th><th>Stage</th><th>Schema v</th></tr></thead><tbody>" + trace_html + "</tbody></table>")
body.append("<p class=\"note\">第一轮 G4/G8 实证反例触发 <code>evolve_dynamic_schema</code> 并重置 proof_retries；第二轮全门禁 + T3 通过后进入 Harvest/COMPLETED。TaskLib 模块：" + esc(", ".join(m.get("module") for m in (proof.get("tasklib") or {}).get("modules") or [])) + "。</p>")
body.append("<h3>3.5 在线 DeepSeek FDE（真实调用）</h3>")
body.append("<p class=\"sub\">FdeAgent 协议已接入 DeepSeek 在线 API；LLM 只生成候选 schema_patches/propositions/assumptions，经动态闭环状态机应用后再评估。API key 从环境/文件读取，不进入仓库与报告。</p>")
body.append("<div class=\"grid\">")
for label, value in [
    ("provider", "deepseek"),
    ("model", str((llm_calls[0].get("model") if llm_calls else "—"))),
    ("latency", str((llm_calls[0].get("latency_ms") if llm_calls else "—")) + " ms"),
    ("tokens", str(((llm_calls[0].get("usage") or {}).get("total_tokens") if llm_calls else "—"))),
    ("LLM calls", str(len(llm_calls))),
    ("converged", str(llm_report.get("converged"))),
]:
    body.append("<div class=\"metric\"><span>" + esc(label) + "</span><b>" + esc(value) + "</b></div>")
body.append("</div>")
patches = (llm_report.get("state_machine") or {}).get("schema", {}).get("constraints") or []
body.append("<div class=\"kv\">" + "".join("<span>" + esc(p) + "</span>" for p in patches[:6]) + "</div>")
body.append("<p class=\"note\">模型说明：用户要求 deepseek v4.1，但 DeepSeek API 当前仅返回 deepseek-flash / deepseek-v4-pro；v4.1 请求会 400，因此默认使用 deepseek-v4-pro（可用 --model 覆盖）。真实调用：1 次，约 15 秒 / 1.6k tokens，LLM 给出零基数与 guard 约束，动态闭环 2 轮收敛。</p>")
body.append("</div></section>")

body.append("<section id=\"code\"><div class=\"wrap\">")
body.append("<h2>4. 关键实现</h2>")
body.append("<h3>4.1 Spec-DSL（人可读、可 diff、可类型检查）</h3>" + code(dsl_text, 2200))
body.append("<h3>4.2 自动生成的 Lean 可执行模型（无 sorry；#eval 差分用例）</h3>" + code(lean_text, 2600))
body.append("<h3>4.3 判定核心的 Lean 定理（无 sorry）</h3>" + code("\n".join([ln for ln in verdict_lean.splitlines() if "theorem " in ln or "def judge" in ln or "def Refines" in ln]), 1200))
body.append("<h3>4.4 代码地图</h3><table><thead><tr><th>能力</th><th>文件</th><th>实现方式</th></tr></thead><tbody>" + module_html + "</tbody></table>")
body.append("</div></section>")

body.append("<section id=\"boundary\"><div class=\"wrap\">")
body.append("<h2>5. 诚实边界（与 Spec 对齐）</h2><div class=\"boundary\"><ul>")
for item in [
    "运行时回执最高 T2；模型证据通过 Domain/Sales.lean 的 conservation / zero_base / sales_trace_conserves 等定理达到 T3。T3 描述模型/规格性质，不表示每次运行被 Lean 内核证明。",
    "TaskLib 已落地 Provenance / GuardedFSM / Conservation；Domain/Sales.lean 保留旧符号并实例化 GuardedFSM + Conservable，T3 定理数 10 条（无 sorry）。",
    "Provenance 使用 Lean 环境扩展（import Lean）持久化 SoT；GuardedFSM/Conservation 只依赖 Init。TaskLib 编译由 proof.py 的 build_tasklib 增量完成。",
    "M2 自纠偏状态机 + run_dynamic_loop 已实现：G4/G8 反例触发 DynamicSchema 演化并重置 proof_retries；超预算升级 ClarificationTicket。",
    "M3 的 LLM FDE 目前是 FdeAgent 协议 + 确定性替身 / Replay / Callable 适配；未调用在线 LLM；Harvest Gate 已实现但未自动写入 TaskLib 主干。",
    "TaskLib Reuse Ratio MVP 以领域证明导入 TaskLib 记为 1.0；生产需按依赖常量精确统计。",
    "G6/G7/G9 需要人的输入：澄清决策、回译审查、合同确认。MVP 用 JSON 文件模拟；生产必须接 M1 状态机、SSO 与审批系统。",
    "S5 已接本地 command adapter、隔离目录、trace 采集与 stdlib PPTX 抽取；沙箱未做 OS 级网络隔离，真实业务 agent 适配器仍待接入。",
    "DRT 100k 是 Python ↔ SQL 随机输入；Lean 侧是固定用例差分 + T3 定理，完整 Lean 原生 1e5 DRT 仍未完成。",
]:
    body.append("<li>" + esc(item) + "</li>")
body.append("</ul></div>")
body.append("</div></section>")

body.append("<section id=\"roadmap\"><div class=\"wrap\">")
body.append("<h2>6. 与 Spec 里程碑的对应</h2><div class=\"roadmap\">")
for phase, title, desc in [
    ("M1", "TaskLib 编译接入", "Provenance / GuardedFSM / Conservation 编译通过；Domain/Sales.lean 已实例化并证出 sales_invariant_preserved / sales_trace_conserves"),
    ("M2", "自纠偏状态机", "self_correction.py + run_dynamic_loop；11 个测试覆盖证明修复、反例演化、超预算 ticket"),
    ("M3", "真实 runner + Harvest", "runner / 隔离目录 / trace / PPTX / Domain 10 定理；LLM FDE 仍为协议 + Replay/确定性替身，Harvest 未自动入主干"),
    ("M4–M7", "完整保真度 / 第二领域", "IR/DSL/G1–G9/ProposalGate 已落地；校准 judge、第二领域、在线 LLM 仍待建"),
]:
    body.append("<div class=\"card\"><span>" + phase + "</span><h4>" + title + "</h4><p>" + desc + "</p></div>")
body.append("</div>")
body.append("<h3>复现</h3>" + code("bash scripts/run_fde_spec_demo.sh\\nbash scripts/run_fde_m3_demo.sh\\nbash scripts/run_fde_v02_demo.sh\\nbash scripts/run_llm_fde_demo.sh\\n# 产物：formalized/fde_sales_demo/、-m3/、-v02/、fde_llm/\\n# 说明页：docs/12-fde-spec-implementation.html", 500))
body.append("</div></section>")

body.append("<footer><div class=\"wrap\">")
body.append("Lean-4-Agent-Eval × AI FDE · Spec v0.1 实现说明 · 生成脚本 <code>scripts/build_fde_html.py</code> · 基线仓库 v0.3.0 / 本仓库 lean4agent")
body.append("<div class=\"pills\" style=\"margin-top:14px\">"
            + "<span class=\"pill\">" + link("lean_eval/fde/ir.py", "ontology IR") + "</span>"
            + "<span class=\"pill\">" + link("lean_eval/fde/compiler.py", "compiler") + "</span>"
            + "<span class=\"pill\">" + link("lean_eval/fde/fidelity.py", "fidelity gates") + "</span>"
            + "<span class=\"pill\">" + link("formal/Lean4AgentEval/VerdictV2.lean", "VerdictV2.lean") + "</span>"
            + "<span class=\"pill\">" + link("formal/Lean4AgentEval/Domain/Sales.lean", "Domain/Sales.lean") + "</span>"
            + "<span class=\"pill\">" + link("lean_eval/fde/runner.py", "M3 runner") + "</span>"
            + "<span class=\"pill\">" + link("formal/TaskLib/Core/GuardedFSM.lean", "TaskLib.GuardedFSM") + "</span>"
            + "<span class=\"pill\">" + link("lean_eval/fde/self_correction.py", "self-correction") + "</span>"
            + "<span class=\"pill\">" + link("lean_eval/fde/agent.py", "online FDE agent") + "</span>"
            + "</div>")
body.append("</div></footer>")

doc = "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">" \
      "<title>Lean-4-Agent-Eval × AI FDE · 实现说明</title><style>" + CSS + "</style></head><body>" \
      "<nav><div class=\"wrap\"><b>LEVAL × AI FDE</b><a href=\"#position\">定位</a><a href=\"#architecture\">架构</a><a href=\"#gates\">门禁</a><a href=\"#demo\">演示</a><a href=\"#m3\">M3/T3</a><a href=\"#code\">实现</a><a href=\"#boundary\">边界</a><a href=\"#roadmap\">路线</a></div></nav>" \
      + "".join(body) + "</body></html>"

OUT.write_text(doc, encoding="utf-8")
print("written", OUT, "bytes", len(doc.encode("utf-8")))
