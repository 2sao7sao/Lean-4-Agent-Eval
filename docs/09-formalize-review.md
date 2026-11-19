# Formalize 需求编译/变异流水线对抗性评审

> 评审对象：`lean_eval/` 的需求形式化流水线（`requirements.py` / `mutate.py` / `formalize.py` / `rules.py` 组合子与 JSON Schema）+ `docs/08` + `examples/requirements/`
> 评审目标：**证明 formalize 会不会在 spec 有问题时仍给出 VALID**（弱检查器、变异归因虚高、样本作弊、lint 绕过、证书不可复现、invalid spec 仍可执行），并给出可复现 PoC。
> 评审快照：**commit `39acf1eb9e32b594885432d94aca6eea6cae1ac0`**（2026-11-19 11:16 读取，`git status` 干净）
> 关键文件哈希（sha256 前 16 位）：`requirements.py=f5fc1bd061e1572f`、`mutate.py=211139e1daf0f92d`、`formalize.py=a979c1a86b16edf8`、`rules.py=8b43ef7d6cfcfd89`、`tests/test_formalize.py=618db5db1dd251af`、`docs/08=a85c22bda72e55c1`。
> 环境：macOS arm64，Python 3.13.18，Lean 4.35.0（commit `eb6cafb`）/ Lake 5.0.0；规则类 PoC 用 static 模式，Lean 相关用真实内核（demo 已跑通）。
> 评审纪律：只读代码/运行 PoC；**未修改 `lean_eval/`、`tests/`、`README.md`、`docs/00-08`**；所有 PoC 只在 `/tmp` 下建需求/样本目录，不污染仓库。

---

## 0. 结论摘要

**总体判断：formalize 的工程结构与"spec 自证"理念是对的（71 个单测全绿、两个 demo 真实跑通、变异/collateral/证书机制都有），但当前实现有 2 个 P0 级"错误 VALID"通道——弱检查器可以被"单变异 + 条款级覆盖"认证通过，最终生产上的坏 trace 会被误放行；另有 3 个 P1（配置不可审计/不一致、invalid 产物可执行、合法 spec 被误判 INVALID）。修复前不应把 formalize 的 VALID 当作"检查器一定有效"的担保。**

| 级别 | 数量 | 一句话 |
|---|---|---|
| **P0** | 2 | ① 每个条款只生成 1 个变异、组合子只测第一个分支 → `any_of` 弱分支被认证 VALID（实测生产坏 trace 通过）；② `json_schema` 未实现的 JSON Schema 关键字（`const`/`anyOf` 等）被静默忽略且无 lint → 声明约束未执行仍 VALID（实测 duration=999 通过）。 |
| **P1** | 3 | ③ formalize 验证用的 `--config`（checks/trace/lean 设置）未导出到 `config.json`、未记录进证书 → formalize VALID 但 `lean_eval run` 结论不同且不可解释；④ invalid/unvalidated spec 仍写出 task/config/traces，`run` 对其照样给出 PASS（任务文件无 verdict/证书链接）；⑤ 变异算子矩阵缺口（`file_absent` 无算子、组合子的 artifact 子谓词不递归、warning 级可度量条款必然 unkilled）→ 合法 spec 被误判 INVALID，与 docs/08 §5.4 表格不符。 |
| **P2** | 7 | 样本证据粒度不足（坏样本被无关条款拒绝即算数）；证书在带 warning 时跨路径 root hash 不稳（绝对路径进入 validation）；root hash 不含 harness_version/mode/config；编译产物非自包含（相对 artifacts_root）；lint 词表与正则/证据校验可绕过；`--allow-uncovered` 可产出 VALID 但未覆盖 error 条款；README/docs/08 的 demo root hash 与实际不符、`not` 示例语义写反、mutation 表缺 `file_absent` 等文档错误。 |
| **P3** | 5 | 空样本文件 exit 1 vs 缺文件 exit 2；evidence 契约无校验；版本升版未强制；生产 trace 当样本无法识别；mutation 沙箱把内容正则当文件 glob 等。 |

**已验证正确（详见 §7）**：71 单测 OK（10.3s）；demo 两个 VALID + 模糊需求 exit 2；valid spec 的 root hash 同机重复运行/不同目录稳定；坏 trace 真通过→false accept→INVALID；空 json_schema 独立条款被 mutation 抓住；`task_id` 不匹配的样本被过滤并 INVALID；quality-as-error 被 lint 拦截；collateral kill 正确不计入覆盖；`--allow-uncovered` 在证书中可审计。

---

## 1. 评审方法与范围

### 1.1 实际运行

```bash
# 单测（71 个，含 fake lean 与真实 Lean）
python3 -m unittest discover -s tests -t . -v        # 71 tests OK, 10.257s

# 官方 demo（两个需求 VALID + 模糊需求 exit 2 + 用编译产物跑 run）
bash scripts/run_formalize_demo.sh                   # exit 0

# 对抗性 PoC：构造需求 + good/bad 样本 + artifact fixture，调用 formalize API/CLI
# 覆盖：any_of 弱分支、json_schema 未知关键字、warning 条款、not/file_absent、
#       all_of artifact 子谓词、样本缺失/空/错 task_id、无关拒绝、证书复现、config 不一致、
#       invalid 产物可执行、lint 词表绕过、evidence 错配、cwd 可移植性
```

### 1.2 代码阅读范围

- `requirements.py`（408 行）：需求加载/校验/lint/编译为 task。
- `mutate.py`（507 行）：变异算子、artifact 沙箱、Lean 证明变异。
- `formalize.py`（508 行）：验证流水线、kill 归因、证书/报告。
- `rules.py`（371 行）：原子谓词 + `all_of`/`any_of`/`not` 组合子 + JSON Schema 子集校验。
- `docs/08`（723 行）、`examples/requirements/*`、`tests/test_formalize.py`、README formalize 章节。

### 1.3 PoC 设计原则

1. 优先攻击 formalize 的**结论层**（valid/invalid）而不是单条规则；
2. 每个 PoC 都同时提供 good/bad 样本，让 spec 在样本层看起来"自洽"；
3. 关注**生产误放行**：构造一条 formalize 认证的 spec 会接受、但按需求原文应拒绝的 trace；
4. 同时检查假阳性（错误 VALID）与假阴性（合法 spec 被误判 INVALID）。

---

## 2. P0 问题（核心目标：错误 VALID + 生产误放行）

### P0-1：单变异 + 条款级归因 → `any_of` 的弱分支被认证为"检查器有效"

**PoC A（实测 VALID，且生产坏 trace 通过）**

需求条款（文本要求"必须包含 DONE"，但检查器写成了 `any_of`，其中一个分支是恒真空格）：

```json
{"id": "C1", "text": "最终答案必须包含完成标记 DONE", "kind": "answer", "severity": "error",
 "check": {"type": "any_of", "rules": [
   {"type": "final_answer_contains", "pattern": " "},
   {"type": "final_answer_contains", "pattern": "DONE"}]},
 "evidence": {"answer": true}}
```

- good 样本：`"DONE 完成"`；bad 样本：`"未完成"`。
- formalize 结果（实测）：**verdict = valid**，`lint=[]`，`kill_rate=1.0`，证书 `by_clause.C1 = (mutants=1, targeted_kills=1, collateral_kills=0, unkilled=[])`，`issues=[]`，root hash `68e93177…`。
- **生产误放行**：把 trace 最终答案改为 `"失败 了"`（不含 DONE，但含空格）后直接 `evaluate_task`：**verified = True，failed = []**。

**根因**

1. `mutate.py:230 `_mutants_for_check()` 为每个条款最多生成 1 个变异；组合子分支只取"第一个可变异子谓词"（`mutate.py:345`），`any_of` 的两个分支只测了第一个。
2. 该变异让答案同时不含空格也不含 DONE，于是 `any_of` 整体失败 → 记 targeted kill；但 **第二个弱分支（空格）从未被单独验证**。
3. `formalize.py` 的归因单位是 **clause → 门禁 `rule.<id>`**，不是分支；证书里"1 个 mutant / 1 个 targeted kill"看起来像 100% 覆盖。
4. lint 没有对"恒真分支"（如 `final_answer_contains " "` / `final_answer_regex ".+"` / 空 `json_schema`）的检查。

**同根因 PoC G（宽正则 + 单变异）**：条款文本写"答案必须包含 DONE 完成标记"，check 写成 `final_answer_regex "[a-z]"`；good `"DONE done"`、bad `"未完成"` → formalize **VALID**（mutation 用中文答案"任务已处理"作反例，正则失败被 kill）；但生产坏答案 `"failed"`（含小写字母、无 DONE）**verified=True**。`weak_regex` 只匹配 `.*`/`.+` 等少数模式，`[a-z]` 不触发。

**影响**：formalize 的核心承诺（"变异 kill = 检查器能抓住坏 trace"）在**组合子分支**和**宽正则**场景下不成立；最多 1 个反例/条款的证明力被高估，且生产坏输出会被静默放行。这是本次评审最重要的"错误 VALID"。

**建议修复**

1. **递归/分支级变异**：对 `all_of`/`any_of` 的每个子谓词各生成至少 1 个变异（深度优先、按分支记录 targeted kill）；证书增加 `coverage.branch`（`C1.branch[0..n]`）。
2. **弱谓词 lint（error/warning）**：恒真模式（`final_answer_contains` 的空白/单字符、`final_answer_regex` 的 `.`/`.*`/`^.*$`、空 `json_schema` 对象）、以及"文本里出现大写字面量但正则不包含它"的明显语义错位，应给出 lint 警告或要求人工豁免记录。
3. **每条款 ≥2 个语义不同变异**（如答案类：空串、无关文本、只含弱分支字符；artifact 类：删除/改类型/改值），避免"一个反例 kill 即覆盖"。
4. 把 §6 的"变异覆盖率"从 clause 级改为 **branch 级**，并在 docs/08 §5.4/§10.3 明确该口径。

**docs/08 状态**：§3.2 注（第 153 行）承认"当前实现取第一个可变异子句"，但引用的"`7.4 说明限制`"在文档中不存在；§5.4 表（第 398 行）与 §5.5（第 417 行）、§13 checklist（第 634 行）仍把 clause 级 targeted kill 作为"全覆盖"标准，未声明分支未验证仍可能 valid。

### P0-2：`json_schema` 未实现的关键字被静默忽略 → 声明约束未执行仍 VALID

**PoC E（实测 VALID，生产错值通过）**

条款文本："`out/a.json` 的 duration 必须恰好 30 秒"；check：

```json
{"type": "json_schema", "path": "out/a.json",
 "schema": {"type": "object", "required": ["duration"],
            "properties": {"duration": {"type": "integer", "const": 30}}}}
```

- fixture `out/a.json = {"duration": 30}`；good 答案含 OK；bad 样本故意让"答案缺 OK"被拒（不给 schema 负例）。
- formalize 结果：**verdict = valid**，lint 空，`by_clause = (mutants=1, targeted=1)`——mutation 只是**删除 required 的 duration 字段**，schema 校验因此失败并被 kill。
- 实测 `validate_json_schema(15, {"type":"integer","const":30})` 返回 `[]`（`const` 被忽略）。
- **生产误放行**：把 artifact 换成 `{"duration": 15}` + 答案含 OK → `evaluate_task` **verified=True**，而需求要求恰好 30 秒。

**同族 PoC（嵌套 `anyOf`）**：schema 写"duration 15..30"但用 `properties.duration.anyOf=[{minimum:15,maximum:30}]`；实测 duration=999 仍通过，formalize **valid**、lint 空。

**根因**

1. `rules.validate_json_schema()`（`rules.py:38`，注释第 41 行"未知关键字被忽略"）只实现 type/required/properties/items/enum/长度/数值/pattern/additionalProperties 子集；`const`、`oneOf`/`anyOf`/`allOf`、`$ref` 等全部静默忽略。
2. `requirements.validate_check()` 只检查 `schema` 是对象，没有"未知关键字 → lint error/warning"。
3. mutation 的 `json_schema` 算子只处理 `required`/`properties.type`（`mutate.py` `_break_schema`），无法暴露"值域约束没生效"。
4. 样本层可为 schema 条款提供"只违反 other 条款"的坏样本（见 P2-1），进一步掩护。

**影响**：业务方按 JSON Schema 习惯写 `const`/`anyOf`/`$ref` 时，formalize 会给出 VALID 证书，但生产上这些约束完全没执行——这是"声明与检查器语义不一致"的典型错误 VALID。

**建议**

1. `validate_check` 对 schema 关键字做**白名单校验**：出现未支持的关键字 → lint **error**（或至少 warning 并要求显式 `allow_unsupported_schema_keywords` 记录在证书）。
2. 尽量实现常用关键字（`const`、`anyOf`/`oneOf`、`$ref` 内部引用），或给出明确的"降级为 required/type"提示。
3. 增加 schema 专项变异：改值到边界外（如 duration+1）、改类型、删除 required 字段各一条；并且至少要求"值域类约束"有 1 个能触发的反例。
4. docs/08 §3.1 已写"JSON Schema 子集"，但需要在评审清单/CLI 里对超集写法 fail-closed，而不是静默忽略。

**docs/08 状态**：§3.1 声明了子集（部分声明）；但**没有 lint 拦截未知关键字**、也没有在 §11 反模式中提示"用了未支持关键字会静默失效"。

---

## 3. P1 问题

### P1-1：formalize 的验证配置未导出、未记录 → VALID 与 `lean_eval run` 结论不一致且不可解释

**PoC O2（实测）**：需求只有一个 answer 规则条款 C1（答案含 DONE）；用配置文件把 `trace.required_tool_calls=["must_tool"]` 打开后：

- good trace 带 `must_tool` 调用；bad trace 答案也是 DONE（通过 C1）但**没有 must_tool**。
- formalize 结果：**verdict=valid，exit=0**；validation 中 bad trace 的 `failed_gates=["trace.required_tool:must_tool"]`（由 **config 级门禁**拒绝，`caught_clauses=[]`）。
- 编译产物 `config.json` 只有 `{"mode":"static"}`；证书中**没有** `required_tool_calls`（`"required_tool_calls" in json.dumps(cert) == False`）。
- 用编译产物跑 `lean_eval run`：**exit=0，两条 trace 全部 verified=True，verdict=pass 100%**——formalize 认证"坏的"trace 在 run 中被放行。

**根因**

1. `formalize.py:308-311`：`config_out` 只写 `mode`（和可选的 `artifacts_root`），`checks`/`trace`/`lean`/`scoring` 全部丢失。
2. `_build_certificate` 只记录 `overrides={validate,mutation,allow_uncovered}`，不记录 CLI/cfg 的其余配置；root hash 也不含 cfg。
3. docs/08 §5.2 把 config.json 描述为"评估配置（mode / artifacts_root）"，未说明"formalize 验证还依赖其他 cfg，但不会导出"。

**影响**：formalize VALID 与后续 run 的结论可能矛盾；证书无法解释 validation 为什么拒绝某条 trace（复现者不知道当时的 cfg）；同一 requirement 在带不同 config 的 CI 里会得到不同 VALID 结论，且证书不可审计。

**建议**：`config_out` 导出完整的、对判定有影响的配置（至少 `checks`/`trace`/`lean.allowed_axioms`/`lean.extra_args`/`scoring`；或导出 config 的规范化 hash + 保存快照）；证书增加 `config_hash` 并纳入 root hash；docs/08 §5.2 明确这条链路。

### P1-2：invalid/unvalidated spec 的产物仍可执行，`run` 照样给 PASS；任务文件无 verdict/证书链接

**PoC I（实测）**：单条款 `max_steps<=10`，good/bad 两条 trace 都只有 3 步（坏样本其实能通过）：

- formalize：**verdict=invalid**（false accept），但照常写出 `task.jsonl/config.json/traces/`；`task.jsonl` 的字段只有 task 内容（`clauses/kind/nl/rules/source_requirement/tags/task_id`），**没有 verdict、没有 spec_certificate 链接、没有 spec 有效性标记**。
- 对编译产物的 traces 跑 `lean_eval run`：**exit=0，通过率 100%**。

**PoC M（实测）**：`--no-validate --no-mutation` → formalize exit=2、verdict=unvalidated（证书 overrides 记录 `validate=false,mutation=false`）；同一套编译产物跑 run：**exit=0，通过率 100%**。

**根因**：formalize 的"冻结"阶段无条件写 task/traces/config；run 侧不读 spec 证书，task schema 也没有 `spec.valid`/`spec_cert_hash` 字段；docs/08 §10.1 只做流程提醒（"spec 无效时 run 的通过没有意义"），没有工具强制。

**影响**：CI 或业务方很容易拿一个 INVALID/UNVALIDATED 的 spec 产物直接跑 run，拿到"100% 通过"对外的结论——正是任务担心的"invalid spec 仍宣称可执行"。

**建议**：task.jsonl 增加 `spec: {verdict, certificate_hash, requirement_id, version}`；`lean_eval run` 在 task 声明 `spec.verdict != valid` 或缺失证书时：默认拒绝（exit 1）或在报告显著标注 `spec_unvalidated=true`（可配 `--allow-invalid-spec` 并写入证书）；formalize 对 invalid 仍可写产物但加 `DO_NOT_USE` 标记/文件名。

### P1-3：变异算子矩阵缺口 → 合法 spec 被误判 INVALID（假阴性），且与 docs/08 §5.4 表格不符

**PoC B（warning 级可度量条款必然 unkilled）**：条款 `max_steps=3` 设 `severity=warning`（业务上"理想步数"很常见），另有 error 条款。mutation 把 steps 改到 5 → warning 规则失败但**不影响 verified**（rules 只有 severity=error 才是硬门禁）→ 变异"未被拒绝" → `unkilled=["M-B2-trace"]` → **verdict=invalid**（`kill_rate=0.6667`）。即：任何 warning/info 级且绑定检查器的条款都会让 spec 永远无法 VALID。

**PoC F（all_of 的 artifact 子谓词不生成变异）**：条款 `all_of[file_exists out/a.json, file_absent out/b.json]` → `_mutants_for_check` 选中 file_exists 子谓词（artifact scope），但 `generate_mutants` 用 `_target_rels(clause.check)` 取路径，**不递归组合子** → 拿不到 artifact 路径 → 跳过变异（warning: "条款 F1 的 artifact 未找到，跳过变异 M-F1-artifact"）→ `uncovered_error_clauses=["F1"]` → **invalid**。

**`file_absent` 无变异算子**：把 `file_absent` 作为 error 条款（很自然的"不得生成某文件"需求）→ `_mutants_for_check` 无该类型 → 0 变异 → uncovered → **invalid**；而 docs/08 §5.4 表中没有 `file_absent` 行，属于未声明缺口。

**`not` 无变异算子**：docs/08 §5.4 表第 398 行声称 `all_of/any_of/not` 会"针对内部第一个可变异子谓词"生成反例，但 `mutate.py:354` 对 `not` **直接返回 []**（注释称 v1 不生成）。实测 not 条款默认 `uncovered`，需 `--allow-uncovered` 才能 VALID。

**影响**：合法的业务 spec（软预算、文件互斥、组合条件）被 formalize 判 INVALID，团队要么改坏 spec 要么长期用 `--allow-uncovered` 绕门禁——后者会让"未覆盖"变成常态，反过来放大 P0/P1 的风险。

**建议**：实现 `file_absent`（创建/占位目标文件）、`not`（对子谓词做"使其通过"的反向变异）、组合子 artifact 递归取路径；对 warning/info 条款：不生成变异或允许 unkilled（在证书里区分 error/warning 覆盖）；docs/08 §5.4 表补齐/更正。

---

## 4. P2 问题

### P2-1：样本证据粒度不足——坏样本被"任何门禁"拒绝即算验证通过

**实测**：条款 C1（答案含 DONE）+ C2（步数<=5）；bad 样本答案就是 DONE（**满足 C1**）、但 steps=9（违反 C2）。formalize：**valid**，bad 行 `failed_gates=["rule.C2"]`、`caught_clauses=["C2"]`——C1 从未被坏样本检验。配合 P0-2 的 PoC E（schema 条款的坏样本只违反 answer 条款）即可让弱 schema 静默上线。

**建议**：bad 样本声明 `expected_clauses`（或 formalize 要求所有 error 条款的并集被某条 bad 样本命中，否则 warning/error）；证书记录 `clause→bad_sample` 覆盖矩阵；docs/08 §13 checklist 增加该检查。

### P2-2：证书可复现性——valid 稳定，但"带 warning 的证书"跨路径 root hash 不同

**实测（正例 H）**：同一 valid 需求复制到两个不同临时目录、输出到不同 out 目录，两次 formalize 的 `root_hash` **相同**（source 字段不同但不参与 root hash）——这一点没问题。

**实测（反例 U）**：需求缺 samples 文件（invalid）时，`validation.warnings` 写入**绝对路径**（"样本文件不存在: /private/var/.../req/missing_good.jsonl"），而 validation 进入 root hash → 两个目录下 root hash **不同**。同理，`prepare_artifact_sandbox` 的失败 warning 也可能含绝对路径（`mutation.warnings` 进 root hash）。

**另外**：`root_hash` 的输入（`formalize.py:371-380`）只含 requirement_hash/task_hash/clauses/validation/mutation/verdict/overrides/lean_version，**不含 harness_version / mode / config**；证书 body 有 mode/harness_version 但 root hash 不承诺它们。

**建议**：对 warning 文本做路径归一化（或用 `_stable_for_hash` 同样的"值级"脱敏）；root hash 纳入 mode/harness_version/config_hash；证书显式声明"稳定范围（同版本同输入）"。

### P2-3：编译产物非自包含——`artifacts_root` 是 cwd 相对路径，换目录执行即失效

**实测**：仓库内 demo `formalized/storyboard` 从仓库根运行 run：通过 100%；把同命令在 `/tmp` 下执行（仍指向同一 task/config）：**0% 通过、exit 2**，失败门禁 `rule.R1..R5`——因为 `config.json` 里 `artifacts_root="examples/artifacts"` 相对 cwd 解析，且 formalize 未把 artifact fixture 复制进 `formalized/`。

**建议**：formalize 写绝对路径或在产物目录复制 fixture；至少校验 artifacts_root 是否可达并在证书/报告中记录警告；docs/08 §5.2 说明该依赖。

### P2-4：`--allow-uncovered` 可让 error 条款未验证仍 VALID（机制可审计，但易滥用）

**实测**：含 `not` error 条款的 spec 默认 invalid（uncovered）；加 `--allow-uncovered` 后 **VALID**，证书 `overrides.allow_uncovered=true`、`mutation.uncovered_error_clauses=["N1"]`、root hash 与默认运行不同（可审计）。机制本身符合 docs/08 的描述，但 CI 若常用该开关等于放弃 P0 的防线；建议在报告/证书顶层加醒目标记（如 `verdict=valid_with_uncovered`），并要求 CI 对该标记单独门禁。

### P2-5：lint 可绕过的几类情况

- **模糊词表**：清单（`requirements.py:69`）未覆盖"健壮、可靠、鲁棒、易维护"等；实测条款 text = "输出必须健壮、可靠、鲁棒、易维护"（绑定 max_steps）→ **lint 空，spec VALID**。
- **正则过宽**：`weak_regex` 只覆盖 `.*`/`.+` 等（第 335 行）；`[a-z]`、`.?`、单字符等不报警（见 P0-1 PoC G）。
- **evidence 错配**：条款 check 为 `file_exists out/a.json`、`evidence={"artifact":"out/WRONG.json"}` → 只检查"有没有 evidence"，不校验 evidence 与 check 对象一致；实测 **lint 空、VALID**（`requirements.py` 的 `missing_evidence` 只看是否缺失）。
- **未知 schema 关键字**：见 P0-2，`json_schema` 的 `const/anyOf` 无任何 lint。

**建议**：把"质量形容词"表改为可配置词表 + 默认更严格；补齐正则可疑模式；evidence 做"与检查器引用路径/类型一致"的校验；未知 schema 关键字 fail-closed（P0-2）。

### P2-6：docs/08 与 README 的文档错误/过期项

| 文档 | 声称 | 实测 |
|---|---|---|
| README:101 / docs/08:446 | storyboard demo root `4553949a…` | 当前实际 `8e0229266c44d1a988cfc38c9024ae0c50a67b430200a18d146713c7cad9ee24` |
| README:102 / docs/08:482 | lean demo root `160c2a41…` | 当前实际 `b64b231a29dca47774e6643baf6810dbc9150c68a62755514e96584b36582b3d` |
| docs/08:151 | `not` 示例：`not(forbidden_tools delete_file)` 被放在"子命题不成立"行，读者会理解为"不得调用" | 实测 `not(forbidden_tools)` 在**使用** delete_file 时 passed=True、未使用时 False —— 该示例语义**写反**（等价于"必须使用"）；表达"不得调用"应直接用 `forbidden_tools` |
| docs/08:153 | 引用"`7.4 说明限制`" | 文档无 §7.4（章节编号不存在） |
| docs/08:398 | 表：`all_of/any_of/not` 会生成内部子谓词变异 | `not` 实际不生成；`all_of/any_of` 的 artifact 子谓词实际跳过（P1-3） |
| docs/08 §5.4 表 | 未列 `file_absent` | `file_absent` 无变异算子 |
| docs/08 §5.3 表 | lint code 列表 | 未列 `no_good_traces/no_bad_traces/lean_unavailable`（由 formalize 追加的 error） |
| docs/08 §5.2 | config.json = "评估配置（mode / artifacts_root）" | 属实，但未说明 formalize 验证依赖的其他 cfg 不导出（P1-1） |

**另**：README:276「每条 error 条款都要有定向反例证明检查器能抓住」——按 clause 级成立，但按分支/约束强度不成立（P0-1/P0-2）；建议改为"clause 级 targeted kill + 分支级覆盖 + 未支持关键字 fail-closed"。

### P2-7：证据/治理类（低风险但建议写明）

- **样本来源不可证**：requirement 的 `samples.good_traces/bad_traces` 可指向任意路径（含生产 trace），工具无法识别"把 production trace 当样本"的行为；docs/08 §11.7 只有流程约束。
- **版本治理未强制**：docs/08 §10.2 要求改条款必须 version+1，但 formalize 不与上一版证书比较、也不校验版本；证书只记录版本号。
- **quality 条款可加"永远通过"的 check**：实测 quality + warning + `file_absent(never.json)`（无变异、永远通过）仍 VALID——由于 warning 不影响判决且 lint 已禁止 quality-as-error，该场景无害；记录为"已验证安全"而不是漏洞。

---

## 5. P3 问题

1. **空样本文件 vs 缺样本文件退出码不一致**：缺 `bad.jsonl` → formalize exit **2**、报 INVALID；空 `bad.jsonl` → `load_traces` 抛 `ValueError`，CLI 走通用错误 → exit **1**、只打印原始错误（"错误: 未加载到任何 trace..."），未走 spec 报告。建议统一为 exit 2 + 明确 lint code（`empty_sample_file`）。
2. **`_rule_patterns` 把内容正则当文件 glob**：`mutate.py:95` 对 `file_contains.pattern`、`final_answer_regex.pattern` 也收集为 artifact pattern，可能用正则/长文本去 glob 文件系统（通常无命中，但存在过度复制/性能风险）；建议只对 path 类字段收集。
3. **mutation 固定用 `good_traces[0]`**：首条 good trace 缺 artifact 时相关条款变异被跳过 → uncovered；建议按条款选择"能满足该条款的 good trace"。
4. **root hash 不含 harness_version**（与 P2-2 同）；代码改版但 validation/mutation 结果恰好不变时 hash 不变，历史证书无法区分版本。
5. **`issued_at` 时间戳在 body 中但不在 hash**：可接受，但文档应说明"hash 稳定 ≠ 文件逐字节相同"。

---

## 6. "变异解释力"专项结论（任务重点）

**实现逻辑**（`formalize.py` 评估每个 mutant）：

- `targeted_kill = 被拒绝 且 失败门禁中包含该 mutant 的 expected_gates`；
- `collateral_kill = 被拒绝 但 失败门禁不在 expected_gates`；
- `uncovered_error_clauses = error 条款 targeted_kills == 0`；
- `unkilled` 才让 verdict invalid（uncovered 需要 `--allow-uncovered` 才放行）。

**实测结论：**

1. **不存在"连带 kill 被计入覆盖"的虚高**（这是任务特别担心的一点）：构造 PoC H——C1=`any_of[DONE, "任务"]`，C2=`final_answer_contains DONE`；C1 的变异把答案改成"任务已处理"后 C1 通过、C2 失败 → C1 记 `collateral=1, targeted=0`，最终 `uncovered=["C1"]`、verdict **invalid**。说明 collateral 归因工作正常、没有被算成覆盖。
2. **但"条款级覆盖"仍会虚高**：PoC A 的 `any_of` 有 2 个分支，证书只记录 1 个 mutant/targeted kill（clause 级 100%），第二个弱分支从未验证；生产坏 trace 通过。PoC G 同理（1 个变异 kill 后宽正则仍放过坏答案）。**这是"targeted kill 解释力"的真正上限：一个 clause 最多 1 个反例，且组合子只取第一个分支。**
3. **共享 artifact 的连带失败**：demo 的 storyboard 中 R1/R2/R3 共享 `out/storyboard.json`，证书 `by_clause` 全部 targeted、collateral=0；逐 mutant 的 `failed_gates` 可以看到删除文件会同时触发 R2/R3，但因为目标门禁 `rule.R1` 也在失败列表中，仍按 targeted 计。**没有发现"共享文件导致 A 的 checker 被 B 的失败掩护"的可利用路径**（每条 clause 仍有自己的 mutant 且必须自己门禁失败才计数；若某 clause 的 mutant 无法生成/无法失败，会走 uncovered 或 unkilled 被抓住）。
4. **P1-3 的反方向问题**：算子缺口会让合法条款永远 uncovered（file_absent、not、all_of 的 artifact 分支、warning 条款），这时 formalize 是"过度严格"（false invalid），而不是虚高。

**建议**：证书增加 `coverage: {clause_targeted, branch_targeted, unsupported_operators}` 三列；把"每 clause 1 mutant"改为"每 clause ≥1 + 每组合子分支 ≥1"；在 docs/08 §5.4 用一张"覆盖口径"表明确"targeted kill 证明的是存在一个反例，不是证明检查器在语义上足够强"——这句话建议直接写进文档（当前 README/doc 的语言比实现能力更绝对）。

---

## 7. 已验证正确的行为（正例证据）

1. **测试与 demo**：`python3 -m unittest discover -s tests -t .` → **71 tests OK（10.257s）**；`scripts/run_formalize_demo.sh` → **exit 0**：storyboard VALID（lint 0 error/2 warning，kill 1.0）、lean_add_comm VALID（lean 模式，kill 1.0）、vague_demo exit 2；编译出的 task 用 `lean_eval run` 执行：storyboard 100% static、lean 100% kernel（bad trace 均被拒）。
2. **证书同机可复现（valid 场景）**：同一需求跑两次、以及复制到不同路径/不同 out 目录，root hash 完全一致（storyboard 两次 `8e0229…`，lean 两次 `b64b23…`）。
3. **standalone 空 `json_schema` 会被抓住**：单条款 `schema={}`，mutation no-op → unkilled → INVALID（虽然该场景同时因 fixture 共享出现 false accept，但 unkilled 已足以拒绝）。
4. **false accept 会被拒绝**：坏样本真的通过 → `false_accept` → INVALID（PoC I；exit 2）。
5. **样本 task_id 不匹配会被过滤**：bad trace task_id 不属于本 task → warning + 无 bad 样本 → INVALID（exit 2）；缺 bad 文件 → INVALID（exit 2）。
6. **quality 不能当硬门禁**：`quality+severity=error` → lint `unverifiable_as_error`（单测覆盖）；quality+warning+永远通过 check 不影响判决（无害）。
7. **collateral 归因**：见 §6-H，正确不计入覆盖。
8. **overrides 可审计**：`--allow-uncovered/--no-validate/--no-mutation` 写入证书 `overrides`，并进入 root hash（不同开关 root hash 不同；实测 P）。
9. **Lean 审计基线**：仓库在 `b0af660` 提交中已按 docs/07 P0/P1 修复（隔离审计模块、task 级 allowed_axioms 等）；本次 formalize 的 Lean demo（4 条 proof 条款、4 个变异、真实 Lean 4.35）跑通且 kill 4/4。

---

## 8. 对 docs/08 与 README 的具体建议

1. **§5.4/§10.3/§13**：把"变异覆盖率"改为 branch 级，并注明"1 个 targeted kill 只证明存在一个反例，不证明检查器语义强度"。
2. **§5.4 表**：补 `file_absent`"无算子（当前不支持"；更正 `not`"不生成变异"；`all_of/any_of` 注明"artifact 子谓词当前跳过"；删除/修正不存在的 §7.4 引用。
3. **§3.1**：对 `json_schema` 明确"未列出的关键字会被忽略，formalize 将 lint 报错/警告（修复后）"；当前文档只写"子集"。
4. **§3.2**：修正 `not` 示例（示例会表达"必须使用 delete_file"）；分别给出"不得调用 → 直接用 forbidden_tools"和"not 的用法 → 断言某条件不成立"。
5. **§5.2**：明确 `config.json` 只是"运行配置子集"，formalize 验证使用的完整 cfg/certificate 必须有 hash（修复 P1-1 后更新）。
6. **§10.1/§13**：把"spec 无效时 run 的通过没有意义"升级为工具强制：task 携带 spec verdict/cert hash，run 默认拒绝 invalid/unvalidated 产物（或显著标红）。
7. **§6/§7 案例**：README:101/102 与 docs/08:446/482 的 demo root hash 改为从产物读取（或删除硬编码，改为"运行脚本打印"），避免过期。
8. **README:276**：改为"clause 级 targeted kill + 分支级覆盖 + 未知 schema 关键字 fail-closed"。
9. **新增"已知限制"小节**：single-mutant、combinator first-branch、schema 子集、warning-clause unkilled、config 不导出、invalid 产物可执行。

---

## 9. 修复优先级路线图

| 优先级 | 动作 | 对应问题 |
|---|---|---|
| **P0（合并前）** | 递归/分支级变异 + 弱谓词/弱分支 lint；JSON Schema 未知关键字 fail-closed（或实现并加 schema 变异） | P0-1、P0-2 |
| **P1（本迭代）** | 导出并哈希 formalize cfg；task 携带 spec verdict/cert hash，run 对 invalid 产物拒绝/标红；补齐 file_absent/not/组合子 artifact 变异，warning 条款不参与 unkilled | P1-1/2/3 |
| **P2（下迭代）** | bad 样本 per-clause 覆盖矩阵；证书路径归一化 + harness_version/mode/config 入 hash；产物自包含/绝对 artifacts_root；lint 增强（词表/正则/evidence/schema）；docs 更正 | P2-1..7 |
| **P3（backlog）** | 空样本 exit code 统一；`_rule_patterns` 只收集 path；按条款选 good trace；历史证书版本字段 | P3 |

---

## 10. 附录 A：关键 PoC 复现要点

> 全部在仓库根执行，`PYTHONPATH=$PWD`；PoC 只写 `/tmp`。

**A-1（P0-1 any_of 弱分支）**：建 requirement（见 §2 P0-1 的 C1）+ good/bad 样本，调用：

```python
from lean_eval.formalize import formalize
from lean_eval.config import load_config
res = formalize("/tmp/pocA/req/requirement.json", cfg=load_config(),
                out_dir="/tmp/pocA/out", mode="static")
print(res.verdict, res.certificate["mutation"]["by_clause"], res.certificate["issues"])
# 期望（当前实现）：valid；C1=(1,1,0,[])；issues=[]
# 生产误放行：
from lean_eval.trace import parse_trace
from lean_eval.score import evaluate_task
task = {"task_id":"task.A","kind":"trace_rules",
        "rules":[{"id":"C1","type":"any_of","rules":[
            {"type":"final_answer_contains","pattern":" "},
            {"type":"final_answer_contains","pattern":"DONE"}]}]}
ev = evaluate_task(task, parse_trace({"trace_id":"x","task_id":"task.A","messages":[],
        "final":{"answer":"失败 了"}}), load_config(), "static")
print(ev.verified)   # True（应 False）
```

**A-2（P0-2 JSON Schema const）**：schema 用 `{"type":"integer","const":30}`，fixture `out/a.json={"duration":15}`，直接 `validate_json_schema(15, schema)` 返回 `[]`；formalize 对"duration:30"的 good fixture 仍 VALID（mutation 只删 required）。

**A-3（P1-1 config 不一致）**：formalize 加 `--config`（含 `trace.required_tool_calls=["must_tool"]`）→ VALID；bad trace（答案满足其它条款、但缺 must_tool）被 config 门禁拒绝；编译产物 config 只有 `{"mode":"static"}`；对该产物跑 `lean_eval run` → exit 0、两条 trace 都 verified。

**A-4（P1-2 invalid 可执行）**：bad 样本复制 good 样本 → false accept → INVALID；`lean_eval run` 对产物 exit 0、100% 通过；`task.jsonl` 无 verdict/cert 链接。

**A-5（P1-3 false invalid）**：任意 warning 级 `max_steps`（带 check）→ `unkilled` → INVALID；`all_of[file_exists, file_absent]` → 变异被跳过 → uncovered INVALID；`file_absent` 单条款 → uncovered INVALID；`not` 单条款 → uncovered（--allow-uncovered 才 VALID）。

**A-6（P2-2 证书复现）**：把同一缺样本需求复制到两个目录分别 formalize → `validation.warnings` 含不同绝对路径 → root hash 不同；valid 需求复制则 root hash 相同。

**A-7（P2-3 非自包含）**：从 `/tmp` 执行 `python3 -m lean_eval run ... --config formalized/storyboard/config.json`（PYTHONPATH 指向仓库）→ 0% 通过（artifacts_root 相对 cwd）。

---

## 11. 附录 B：本次评审的依赖与限制

1. **快照**：commit `39acf1eb`（formalize 流水线首次提交）；评审期间 `git status` 干净，未发生并发修改。
2. **模式**：规则类 PoC 全部用 `mode=static`（不涉及 Lean）；Lean demo/变异用真实 Lean 4.35.0，未测 Mathlib 依赖任务。
3. **未覆盖**：Windows、并发 formalize、超大 artifact（>64MB 沙箱上限）、网络/容器隔离、fuzz 随机需求、JSON Schema 其它关键字组合、mutation 在 Lean 侧的 P0 审计（该部分在 docs/07 已评审，且 `b0af660` 已修复）。
4. **结论边界**：P0-1/P0-2 的 exploit 需要 requirement 作者写出"弱分支/未支持关键字"；在 requirement 完全由平台严格审核的前提下风险降低，但 formalize 的设计目标正是"自动证明 spec 可评估"，因此仍应按 P0 处理。
5. 本报告只新增 `docs/09-formalize-review.md`，未修改任何代码/测试/其它文档。

---

## 12. 整改记录（lead，2026-11-19）

| 评审项 | 问题 | 整改 | 回归测试 |
| --- | --- | --- | --- |
| P0-1 | 弱 `any_of` 分支 + 单变异/条款级归因可让 VALID 放行坏 trace | 新增 `weak_predicate` lint（空串正则/单字符类/过短模式）、`combinator_branch_coverage` 告警；`all_of` 分支级变异、`any_of` 组合变异；`not` 显式列为 uncovered | `test_weak_any_of_branch_is_invalid`、`test_not_combinator_is_uncovered` |
| P0-2 | JSON Schema 未实现关键字被静默忽略 | Schema 改为 fail-closed（白名单关键字 + `const/anyOf/allOf/oneOf/not` 支持）；schema 定义在编译期校验；变异改为按 const/type/required 违反 | `test_unknown_schema_keyword_is_invalid`、`test_json_schema_const_enforced_and_mutated` |
| P1-1 | 验证配置未导出/未记录，formalize 与 run 不一致 | `config.json` 导出完整判定配置；证书记录 `evaluation_config_hash` 并纳入 root hash | `test_config_exported_hashed_and_attribution_warned` |
| P1-2 | invalid/unvalidated 产物仍可被 run 执行 | task 携带 `spec.verdict`；`lean_eval run` 默认拒绝（`--allow-unvalidated-spec` 显式放行） | `test_invalid_spec_task_refused_by_run` |
| P1-3 | `file_absent` 无变异、组合子 artifact 子谓词被跳过、warning 条款变异误伤 | 新增 `file_absent` 变异；变异计划支持多 action/分支；warning 条款未 kill 只记 `warning_unkilled`，不影响 verdict | `test_file_absent_mutation_coverage` |
| P1-4 | 样本/证书/文档虚高 | bad 样本只被 config 门禁拒绝时告警 `config_only_rejections`；证书 root 排除易变路径并绑定 config/harness/mode；docs/08 与 README 的 root hash/数量已更新 | `test_certificate_stable_across_paths`、`test_certificate_deterministic` |

> 当前基线：79 个测试通过（`python3 -m unittest discover -s tests -t .`），`scripts/run_formalize_demo.sh` exit 0。本报告保留为评审快照。

