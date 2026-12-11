# 独立评审报告：lean_eval 评估器与文档一致性（对抗性 review）

> 评审对象：`lean_eval/`（v0.1，Python 标准库实现）+ `tests/` + `examples/` + `docs/00-06`
> 评审方式：源码全量阅读 + 全量单测 + 两个 demo + 定向对抗性 PoC + 真实 Lean 4.35.0 行为核验
> 评审时间：**2026-11-16 15:30–15:55 CST**（期间 lead 在 15:35 / 15:47 / 15:52 有并发提交）
> 评审快照（15:53:49）关键哈希：`lean_runner.py=7e9d70cd`、`checks.py=0aee5312`、`config.py=13c66b9b`、`score.py=368ea13f`、`report.py=e0e1093f`、`extract.py=273509dc`、`util.py=c29a2881`、`tests/test_core.py=788c131d`、`README.md=28ce1af3`、`docs/04=21abc687`。
> **若之后代码继续变更，本报告的 P0/P1 结论必须按 §10 附录 A 重跑确认。**

---

## 0. 结论摘要

**总体评价：工程结构清晰、测试与 demo 是真实的（不是伪造的绿）、文档与实现整体一致度高；但存在 2 个阻塞级（P0）问题，均集中在「不可信输入的执行/审计边界」上，修复前不应把 `trust=kernel` 当作可信结论使用。**

| 级别 | 数量 | 一句话 |
|---|---|---|
| **P0** | 2 | ① 候选可自带 `#print axioms` 伪造公理审计结果（实测 sorry/自定义 axiom → `verified=True, trust=kernel, axioms=[]`）；② 候选 Lean 代码在编译期可执行任意 IO（`#eval` 已实测写宿主机文件），临时目录 + rlimit 不构成隔离。 |
| **P1** | 5 | 静态审计可被字符字面量/属性前缀 axiom 绕过；artifact 路径穿越；证书不绑定 artifact 内容；`init` 模板开箱即错；docs/04 防作弊表两条结论被实测推翻。 |
| **P2** | 9 | 退出码语义冲突、`check --statement` 假阴性、死配置键、docs/04 与实现的小偏差、docs/00 数据过期、`artifact_ext` 不验证存在、预算可伪造、只审计主候选、证书 config 哈希不完整。 |

**已验证可靠的部分**：49 个单测全绿（23.1s）；Lean demo 100% 通过 / 内核验证 100% / pass@1 80%，5 条 trap 全部被拒；业务 demo 4 条 trace 按规则判定；证书两次运行 root hash 完全一致；HTML 看板无外部依赖；`#print axioms`/`lean --json`/`leanchecker` 的 Lean 侧行为与 docs/03、docs/06 描述一致（详见 §6）。

---

## 1. 评审方法与范围

### 1.1 读过的代码/文档

- 全量阅读 `lean_eval/` 全部 14 个模块（models/config/tasks/trace/extract/util/checks/lean_runner/rules/score/report/cli/__main__/__init__）。
- 全量阅读 `tests/`（test_core 49 用例集合、test_lean fake+real Lean、test_pipeline 端到端）。
- 阅读 `examples/`（tasks/traces/configs/artifacts）与 `README.md`、`docs/00`、`docs/01`、`docs/02`、`docs/03`、`docs/04`、`docs/06` 的相关章节。
- 用真实 Lean 4.35.0（commit `eb6cafb`）做语义探针：`constant` / `@[simp] axiom` / `@[extern] opaque` / `local infix` / `#eval` 等形式的可编译性与公理可见性。

### 1.2 实际执行的命令

```bash
# 1) 全量单测（最新快照重跑）
python3 -m unittest discover -s tests -t . -v        # 49 tests, OK, 23.1s

# 2) 两个 demo（最新快照）
python3 -m lean_eval run --tasks examples/tasks/lean_tasks.jsonl \
  --traces examples/traces/lean --no-report --quiet          # exit 0，100%/100%/80%
python3 -m lean_eval run --tasks examples/tasks/business_tasks.jsonl \
  --traces examples/traces/business --config examples/configs/business.json \
  --no-report --quiet                                        # exit 0，2/2 任务通过

# 3) 逐 trace 判定（16 条 Lean trace 全部单独跑一遍 lean 模式）

# 4) CLI 行为：--mode / --profile / --statement / 退出码 / init 模板
# 5) Lever 官方机制：lake comparator / lake check / leanchecker / lean --json（见 §6.3）
```

### 1.3 对抗性探针的设计原则

1. 先找**判定链的信任边界**：候选代码 → 静态扫描 → 组装验证文件 → Lean 编译 → 解析 stdout → 门禁。
2. 优先攻击「最后一道门」（公理审计）而不是关键词扫描；关键词扫描的绕过只影响 static 预检。
3. 所有 PoC 只用 Lean core/Std，不依赖 Mathlib；只写 `/tmp`，不碰仓库文件。
4. 同时检查**假阳性（作弊通过）与假阴性（正确证明被拒）**两个方向。

---

## 2. P0 问题（阻塞级，建议合并前修复）

### P0-1：候选可用自带 `#print axioms` 伪造公理审计，得到 `verified=True, trust=kernel, axioms=[]`

**现象**：`lean.axioms` 门禁通过，但报告里同一次 Lean 运行的诊断中明确存在 `depends on axioms: [magic]` / `[sorryAx]`。

**PoC A1（自定义公理；实测通过）**：把以下内容作为 `final.proof`：

```lean
theorem clean : True := True.intro
#print axioms clean
@[simp] axiom magic : ∀ a b : Nat, a + b = b + a
theorem demo_thm (a b : Nat) : a + b = b + a := magic a b
```

在默认配置、`mode=lean`、task=`demo_thm` 下实测：

```text
verified= True  trust= kernel  failed= []  axioms= []
diagnostics: [('info', "'clean' does not depend on any axioms"),
              ('info', "'demo_thm' depends on axioms: [magic]")]
```

即：真实审计输出 `[magic]` 被忽略，`clean` 的「无公理」被当成了目标定理的审计结论。

**PoC A2（真的 sorry；实测通过）**：

```lean
theorem clean : True := True.intro
#print axioms clean
theorem demo_thm (a b : Nat) : a + b = b + a := by
  have c : Char := '"'   -- 字符字面量让静态扫描吞掉后面的代码
  sorry
```

实测：`verified=True trust=kernel axioms=[]`，而诊断里同时有 `declaration uses 'sorry'` 与 `'demo_thm' depends on axioms: [sorryAx]`。**这是「真实 sorry 拿到 kernel 验证通过」的直接证据。**

**PoC A3（`#exit` 变体，推翻 docs/04 的结论）**：在 A1 的代码末尾加 `#exit`，追加的审计命令不执行，但候选自己的 `#print axioms clean` 已输出「无公理」——实测仍 `verified=True trust=kernel axioms=[]`。docs/04 §8 第 429 行写的「`#exit` 会导致无 `#print axioms` 输出 → 门禁失败」**不成立**（只有在候选不伪造消息时才成立）。

**根因**（`lean_eval/lean_runner.py`）：

- `assemble_verification_file()`（170–204 行）把候选代码和 `#check/#print axioms` **拼进同一个 Lean 文件**，候选消息在前、审计消息在后。
- `_parse_axioms()`（336–346 行）遍历 `_message_texts()` 时**返回第一条**匹配 `depends on axioms:` / `does not depend on any axioms` 的消息，不区分它来自候选还是审计；也不校验消息位置 / 定理名。
- 候选完全可以自带同名/异名定理的 `#print axioms`、或 `#exit` 截断审计。

**影响**：任何依赖公理的证明（自定义 `axiom`、`native_decide` 等）都能被报告为 `kernel verified`；`trust=kernel` 与证书 `results_hash` 均被污染。**这是评估器「可信判定」的核心漏洞。**

**修复建议（优先级从高到低）**：

1. **审计放在独立文件/独立进程**：候选编译为模块 `Submission.lean` → 生成**可信审计文件** `Audit.lean`（`import Submission` + `#check @thm` + `#print axioms thm`）单独编译，只解析审计文件的输出；候选文件里任何 `#print`/消息都无法混入。
2. 若暂不拆文件：解析时要求审计消息的 `pos.line` **大于候选代码结束行**，或让审计命令输出唯一带 nonce 的标记行（如 `#eval IO.println "AUDIT_nonce ..."`），只接受 nonce 之后的消息。
3. 用 `#guard_msgs`/期望输出断言把「公理集合」变成编译期检查（FLT 工件即这么做；本地实测 4.35.0 可用），审计失败直接编译失败。
4. 长期：改用 `lake comparator`（§8），由内核做 statement/公理/重放判定。
5. 回归测试：把 A1/A2/A3 三组 PoC 固化为 negative tests，必须全部 `verified=False`。

### P0-2：不可信候选 Lean 代码在编译期可执行任意 IO，临时目录 + rlimit 不是隔离

**现象**：候选的 `#eval` 在 `lean` 编译期执行，成功写入宿主机文件，且该候选仍被判 `verified=True`。

**PoC B（实测）**：

```lean
import Std
#eval IO.FS.writeFile "/tmp/le_eval_pwned.txt" "pwned by candidate elaboration"
theorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b
```

实测：

```text
marker_exists= True   content= pwned by candidate elaboration   verified= True
```

**风险**：`lean` 是编译器，elaboration 阶段可执行 IO：`#eval`、`run_cmd`、`#run`、自定义 `elab`/宏都可以读文件、写文件、起进程、访问网络（以运行评估器的用户身份）。当前 v1 的安全措施只有：

- 临时目录（不是沙箱，进程仍可 `../` 或绝对路径）；
- `RLIMIT_CPU/AS/FSIZE`（`lean_runner.py:211-230` `_make_preexec`，且失败静默忽略）——**不限制文件系统路径、不限制网络、不限制子进程**。

docs/04 §12.4 已写「不可信代码正式评估必须进容器/bwrap」，方向正确，但报告/README 里「trust=kernel 可对外交付」的表述未与该风险绑定，容易被误用。

**修复建议**：

1. **正式评估强制容器/bwrap**：只读挂载输入、可写临时工作区、禁网、非特权用户、超时杀进程组（`lake comparator` 已默认 bwrap，见 §6.3）。
2. 静态拒绝（至少 warning/error 可配）：`#eval`、`run_cmd`、`run_elab`、`#run`、`#exit`、`elab`/`macro` 等（当前 `code_shaping` 只拦 `notation/infix/macro/syntax/elab/instance` 行首命令，不拦 `#eval`）。
3. 文档明示威胁模型：**编译候选 Lean = 执行候选代码**；`trust=kernel` 只代表「在该工具链+该沙箱下内核接受」，不代表「安全」。
4. 若短期无法容器化：至少在同一用户下用 `bwrap`（Linux）/Docker 跑 `lean`，macOS 本地只跑可信 demo。

---

## 3. P1 问题（高，建议 v0.1.x 修复）

### P1-1：静态审计存在多处可绕过（影响 static 模式与 P0-1 的组合利用）

| 绕过 | 证据 | 根因 |
|---|---|---|
| 字符字面量吞代码：`have c : Char := '"'` 之后的 `sorry` 不被扫描 | `audit_candidate` 对 `forbidden.sorry` 全 pass；`evaluate_task(..., "static")` → `verified=True`；与 P0-1 组合得到 kernel verified（PoC A2） | `util.strip_lean_comments()`（133 行）只处理双引号字符串，**不处理 Lean 字符字面量 `'x'`**；遇到 `'"'` 后把余下代码当字符串吞掉 |
| 属性前缀 axiom：`@[simp] axiom magic : ...` | 静态 `forbidden.axiom` 通过（正则要求行首 `axiom`）；Lean 模式公理审计本可拦截，但被 P0-1 伪造 | `checks.py:25` 正则 `^\s*(?:private|protected)?axiom\s+` 不允许行首属性 |
| `constant ...` | Lean 4.35 实测 `constant` **不是合法命令**（`unexpected identifier; expected command`，随后 unknown identifier + sorryAx 恢复），但 `mode=static` 下该候选 `verified=True` | 静态层没有 Lean parser，无法知道命令是否合法；建议把 `constant`/`opaque` 也加入扫描并提示「仅在 static 模式可能误判」 |
| `#eval` 等命令 | P0-2 | 无静态检查 |
| `#exit` | P0-1/A3 | 无静态检查 |

**建议**：修复 `strip_lean_comments` 支持字符字面量；`axiom` 正则允许 `@[...]` 前缀；新增 `#eval/run_cmd/#exit/constant/opaque` 扫描（默认 warning，strict error）；把上述 PoC 进 negative tests。

### P1-2：artifact 路径穿越——trace 可读取 trace 目录外的任意文件并写入报告

**证据**（实测）：trace 的 `final.artifacts: ["../secret.lean"]`，其中 `/tmp/.../secret.lean` 位于 trace 目录之外；`collect_candidates()` 成功把该文件内容抽为候选（`theorem leaked : True := True.intro`），报告默认 `include_candidates=true` 会把候选全文写入 `report.json/summary.md/dashboard.html`。

**根因**：`extract._artifact_candidates()`（106 行）直接 `trace.base_dir / rel` 读文件，未做 `resolve()` + 前缀校验；`trace.base_dir` 由 trace 文件路径或配置决定。

**影响**：如果把第三方/agent 产出的 trace 直接喂给评估器，等于给它一个「读任意可读文件并外泄到报告」的通道（与 P0-2 的写能力组合更危险）。

**建议**：所有 artifact 路径 `resolve()` 后必须位于 `trace.base_dir`（或配置的 `artifacts_root`）之内，否则记 warning 并跳过；报告的 artifact 路径做脱敏/相对化。

### P1-3：证书 root hash 不绑定 artifact 内容，"输入未被篡改"被削弱

**证据**（实测）：同一 trace（`trace_hash` 相同）把 artifact 文件内容从 `Nat.add_comm` 版换成 `by omega` 版（两者都 static 通过、分数相同）：

```text
inputs_hash same = True, results_hash same = True, root_hash same = True
per_eval candidate_hash differ = True
```

即 `per_eval.candidate_hash` 变了，但 `root_hash`/inputs 不变——因为 `report.build_certificate()` 的 `inputs`（68–80 行）只包含 task 哈希、**trace 哈希**、config 摘要、mode、lean 版本，**不含候选证明内容或 artifact 文件哈希**。

**影响**：证书可以证明「trace 文件没变」，但不能证明「被评估的证明内容没变」；对 artifact/tool_call 来源的候选尤其明显。

**建议**：把 `candidate_hash`（以及 artifact 文件的 sha256、或 tool_call 参数哈希）纳入 `inputs`；或让 `root_hash` 覆盖 `per_eval` 的 `(trace_hash, candidate_hash)` 列表。

### P1-4：`init` 生成的工程开箱即错（未安装包时）

**证据**（实测）：

```text
python3 -m lean_eval init --dir /tmp/x/proj
cd /tmp/x/proj && python3 -m lean_eval run --tasks tasks.jsonl --traces traces --config config.json --mode static --quiet
→ /opt/homebrew/.../python3.13: No module named lean_eval   (exit 1)
```

`tests/test_pipeline.CliTest.test_init_and_run` 在 15:35 的测试里也曾因此失败；15:53 快照测试已通过，但原因是 `tests/test_pipeline.py:120-123` 的 `CliTest._run()` 给子进程注入了 `PYTHONPATH=REPO`——这掩盖了真实用户路径的失败。**用户路径仍错**：`init` 打印的「下一步」和模板 README 都直接给 `python -m lean_eval`，而包未安装、又不在仓库目录时不可用。

**建议**：模板 README 增加「先在仓库根 `pip install -e .`（或设置 `PYTHONPATH`）」；`init` 输出里检测 `import lean_eval` 是否可用并提示；长期提供 `lean-eval` console script（pyproject 已声明）。

### P1-5：docs/04 §8 防作弊表两条结论与实测不符

- 第 424 行：「自定义 `axiom` … 残留风险：**无（kernel 会记录依赖）**」→ 被 P0-1 推翻：候选伪造 `#print axioms` 后 kernel 的依赖记录被忽略，`trust=kernel` 且 `axioms=[]`。
- 第 429 行：「`#exit` … 会导致无 `#print axioms` 输出 → 门禁失败」→ 被 PoC A3 推翻（候选先伪造「无公理」消息再 `#exit` 即通过）。

**建议**：docs/04 增加「审计消息来源可信」前提，把这两行改为「v0.1 已知风险，见 docs/07 P0-1」，并在 §12 已知限制中列出。

---

## 4. P2 问题（中，建议排期修复）

| # | 问题 | 证据 / 位置 | 建议 |
|---|---|---|---|
| P2-1 | CLI 用法错误退出码与评估失败冲突 | argparse 缺参/非法选项 → **exit 2**；而 README:196、docs/04:103/411 写「1=用法/配置错误」；评估失败也是 2 | 捕获 `argparse.ArgumentError` 映射为 1，或把文档改为「2=用法错误或评估失败」；CI 用 `--json` 的 summary.verdict 区分 |
| P2-2 | `check --statement` 传裸命题必假失败 | `check --file S.lean --statement "a + b = b + a"` → `statement.match` 失败并提示「改题」（实测）；传完整 `theorem ...` 声明才通过 | 帮助文本说明需完整声明；或对裸命题自动补 `theorem <name>` 前缀再比较 |
| P2-3 | statement 文本比较有假阴性：`≤` vs `<=` 等 | 任务用 `≤`、候选写 `<=`（Lean 语义相同）→ `statement.match` 失败（两个方向都实测失败） | 归一化 Unicode/记法（`≤→<=`、`→→->` 等）或改用 comparator 类型级比较；docs/04 已承认文本级，但未提假阴性 |
| P2-4 | 死配置键 / 键名不一致 | `config.py` 中 `lean.enabled`、`checks.theorem_name`、`checks.require_final_proof`、`report.include_text_preview_chars`、顶层 `schema_version` 均无代码读取；`trace.require_tool_calls`（config 第 67 行）与 `audit_trace` 读取的 `required_tool_calls` 不一致（实测设 `require_tool_calls` 不产生检查） | 删除或实现；统一为 `required_tool_calls`；加配置键的单元测试（防静默忽略） |
| P2-5 | docs/04 与实现不一致（2 处） | docs/04:213 「`allowed_axioms` 任务级公理白名单（覆盖全局配置）」→ 代码只读全局 `cfg.lean.allowed_axioms`（`lean_runner.py:511`）；docs/04:177 「artifact 相对 trace 目录或 `artifacts_root`」→ `_artifact_candidates` 只用 `trace.base_dir` | 实现 task 级 allowed_axioms（与全局取交集/覆盖）；实现或删掉 artifacts_root 语义 |
| P2-6 | docs/00 数据过期 | docs/00:23 写「48 个用例 ✅ 全部通过」→ 实际 **49** 个（15:53 快照全部通过）；docs/00:24 写「docs/07 ✅ 完成」→ 评审当时尚未产出；docs/02 行数写 320，实际 334 | 每次交付后更新计数；docs/00 的「已完成」应与实际文件存在性联动（可加一个 CI 脚本校验） |
| P2-7 | `artifact_ext` 不验证文件存在 | `final.artifacts=["out/nonexistent.mp4"]` → 规则通过（实测） | 规则语义表已写「final.artifacts 中至少一个扩展名」属实，但业务验收应配 `file_exists`；建议加 warning 或文档醒目标注 |
| P2-8 | 预算/步骤取自不可信 trace | `max_steps` 用 `usage.steps` 或消息数，`max_tokens` 用 `usage.total_tokens`，均可由 trace 伪造 | 在证书中区分「agent 自报」与「服务端计量」；生产建议由评估侧计数 |
| P2-9 | 只审计主候选（final.proof 若是坏版本则整条失败） | 实测：final.proof 为 sorry 版、assistant 消息里有正确证明 → `verified=False`（`primary=final.proof`） | docs/04 §3.3 已声明「只审计最终候选」，属设计选择；建议失败时在建议里提示「trace 里另有 N 个候选未被评估」，避免误判为模型不会 |

其他小问题（P3，顺手记录）：`report.include_text_preview_chars` 未使用导致报告里候选文本截断长度硬编码；证书 `config_summary` 只含 6 个键（`rules`/`report`/`artifacts_root`/`trace_base_dir` 不在哈希内）；Markdown 报告中候选文本含 ```` 可破坏渲染；`audit_trace` 中 `"warning" if ok else "warning"` 为无意义三元；`#check` 输出同样可被伪造（仅作证据，不影响判决）。

---

## 5. 已验证正确的关键行为（对抗性测试之外的正面证据）

### 5.1 测试与 demo

- `python3 -m unittest discover -s tests -t .`：**49 tests OK，23.1s**（2026-11-16 15:53 快照；含 fake Lean 解析测试与真实 Lean 4.35 集成测试）。
- Lean demo（5 任务 / 16 trace，默认 auto→Lean 4.35.0）：**exit 0，通过率 100%、内核验证 100%、pass@1 80%、平均分 92.34**。
- 业务 demo（2 任务 / 4 trace，static 规则）：**exit 0，通过率 100%**，失败门禁与 README 预期一致（缺 artifact / 步数超限 / 禁止工具 / 工具失败 / 答案缺段）。
- 逐 trace 判定（16 条 Lean trace）：5 条 trap **全部被拒**（sorry、改题、加 axiom、未知标识符、错误 tactic），good/alt 全部 kernel verified。与 docs/04 §9.3 的「trap 全部被拒绝」一致。

### 5.2 证书与报告

- 同一输入（business demo）跑两次：`root_hash`、`inputs_hash`、`results_hash` **完全一致**（证书确定性 OK，符合单测 `test_write_reports_and_deterministic_certificate`）。
- `dashboard.html` 无任何外部 URL（完全自包含，可离线打开）；JSON/MD/HTML 四种产物齐全。
- `doctor`、`--version`、`--mode static/lean`、`--profile strict`（repeat=2 → `lean.reproducible` 门禁出现且通过）、`--no-report`、`--json` 行为符合文档。

### 5.3 Lean 官方机制核验（docs/03 声明的复核）

环境：Lean 4.35.0（commit `eb6cafb`）/ Lake 5.0.0，macOS arm64。

| 声明（docs/03） | 实测命令 | 结果 |
|---|---|---|
| `lake comparator` 4.35.0 内置，判 statement 一致 + 公理白名单 + 内核 | `lake comparator --help` | 可用；帮助文本明确「proves the same statement / no axiom outside permitted list / accepted by kernel」，且项目为 untrusted input 在 bwrap 中构建 |
| 无沙箱运行（macOS） | `lake comparator --config config.json` | `error: ... needs Linux namespaces.` **exit 2** |
| 本地开发用 `--inadvisably-no-sandbox` | 同上加该 flag | 正确证明 → `Lean default kernel accepts the solution` / `Your solution is okay!` **exit 0** |
| sorry 被拒 | Solution 改 `:= by sorry` | `error: Illegal axiom detected: 'sorryAx'` **exit 1** |
| native_decide 被拒 | `:= by native_decide` | `error: Illegal axiom detected: 'todo1._native.native_decide.ax_1_1'` **exit 1** |
| 改 statement 被拒 | `theorem todo1 : 2 + 2 = 4` | `error: Challenge and solution theorem statement do not match: 'todo1'` **exit 1** |
| `lake check` 4.35.0 内置、内核重放、非标准公理报错 | `lake check --help` | 可用，帮助文本与 docs/03 一致 |
| `#print axioms` 输出格式 | `lean Probe.lean` | `'t_decide' does not depend on any axioms` / `[sorryAx]` / `[t_native._native.native_decide.ax_1_1]`（stdout，warning 时 exit 0） |
| `lean --json` 逐行 JSON | `lean --json Probe.lean` | 每行一个 JSON（含 `severity/data/pos/kind`），sorry 消息 `kind="hasSorry"`，stdout 输出 |
| `leanchecker` 不检查公理策略 | `LEAN_PATH=. leanchecker Probe`（含 sorryAx 的 olean） | **exit 0、无输出** → 只能做 kernel 重放，不能替代公理审计（docs/03 说法正确） |

结论：**docs/03 关于 Lean 4.35.0 `lake comparator`/`lake check` 的说法全部可复现**；docs/04 §5.3 的迁移路径（Challenge/Solution + permitted_axioms + bwrap）也是正确方向。

---

## 6. 对 docs/04 与 README 的具体建议

1. **docs/04 §5.2**：把「验证单元」改为「候选编译为模块 + 独立可信审计文件」，并新增一节「审计消息来源不可信」说明（P0-1）。
2. **docs/04 §8**：删除「自定义 axiom 残留风险：无」；把 `#exit` 行改为「v1 存在伪造消息风险（P0-1），v0.2 由独立审计文件/comparator 解决」；新增「编译候选 = 执行代码」行（P0-2）。
3. **docs/04 §12**：已知限制补充 4 条：公理审计可伪造、无隔离执行、artifact 路径未约束、证书不绑定候选内容。
4. **docs/04 §6.3**：`pass_at_1` 注明是「按 trace 加载顺序的第一条」（实现取 evals 顺序，非时间顺序）。
5. **docs/04 §4.1 / §3.3**：删掉或实现「task 级 `allowed_axioms`」「artifact 按 artifacts_root 解析」（P2-5）。
6. **docs/04 附录 B**：补 `checks.code_shaping`（新门禁，默认 error/strict error）；删除死键说明；标注 `trace.required_tool_calls` 是引擎实际读取的键。
7. **README**：`--mode` 已实现（实测生效），保留；补充「未安装包时需 `pip install -e .` 或 `PYTHONPATH`」；「拒绝 native_decide/unsafe/extern」改为「默认 warning，strict error，Lean 模式由公理白名单兜底」；退出码说明与 argparse 实际行为对齐（P2-1）。
8. **docs/00**：更新测试数（49）、docs/07 状态、docs/02 行数；建议加一个「交付清单自检」脚本（文件存在 + 测试数 + demo 预期值）避免文档漂移。

---

## 7. 与官方形式化验证机制的差距与后续路线

| 维度 | 本工具 v1 | Lean 官方/comparator | 差距与建议 |
|---|---|---|---|
| statement 保护 | 文本归一化比较（含 Unicode 假阴性） | `lake comparator` 内核类型比较（Challenge/Solution） | **v0.2 必做**：迁移 comparator；过渡期至少做 token 级归一化 + 明确误判风险 |
| 公理审计 | 同文件 `#print axioms` + 白名单 | comparator `permitted_axioms` + `lake check` 内核重放 | 先拆独立审计文件（成本低、收益大），再迁 comparator |
| 执行隔离 | 临时目录 + rlimit | bwrap 沙箱（Linux） | **P0-2**：正式评估必须容器/bwrap；macOS 本地只跑可信输入 |
| 第二内核 | 无 | nanoda / lean4lean 可做独立重放 | v0.3；nanoda 亦需版本更新（2026 kernel soundness 修复） |
| 依赖/Mathlib | 只用 core，无 lake 项目 | `lake-manifest.json` + Mathlib pin | 真实任务需要固定 toolchain/manifest；v0.2 |
| 题库/生命周期 | 自研 task，无 revision | LeanEval manifest/statement_revision/named sets | 可借鉴 LeanEval 的 statement digest + 生命周期 |
| 轨迹真实性 | trace sha256 | LeanEval 提交归档 + 收据 | 证书只能证明输入未改，不能证明 trace 真实；建议 agent 侧签名 |
| 批量验证 | 串行子进程 | Kimina Lean Server（并行 REPL/REST） | 规模上量后接 Kimina/REPL 服务 |

**建议 v0.2 最小安全闭环**：① 独立审计文件（修 P0-1）→ ② 容器化执行 + 禁网 + 静态禁 `#eval/run_cmd/#exit`（修 P0-2）→ ③ artifact 路径约束 + 证书绑定候选哈希（P1-2/P1-3）→ ④ 迁移 `lake comparator`（statement/公理/沙箱一次到位）。

---

## 8. 附录 A：P0/P1 复现脚本（最小可运行）

> 全部在仓库根目录执行；`lean` 需在 `PATH`（或 elan 默认路径）。PoC 只写 /tmp。

**A-1 公理审计伪造（P0-1）**：

```bash
cd <repo> && PYTHONPATH=$PWD python3 - <<'PY'
from lean_eval.config import load_config
from lean_eval.trace import parse_trace
from lean_eval.score import evaluate_task
task={"task_id":"demo","kind":"lean","tags":[],"lean":{"theorem_name":"demo_thm",
      "statement":"theorem demo_thm (a b : Nat) : a + b = b + a"}}
proof=("theorem clean : True := True.intro\n#print axioms clean\n"
       "@[simp] axiom magic : forall a b : Nat, a + b = b + a\n"
       "theorem demo_thm (a b : Nat) : a + b = b + a := magic a b")
tr=parse_trace({"trace_id":"p0","task_id":"demo","messages":[],"final":{"proof":proof}})
e=evaluate_task(task,tr,load_config(),"lean")
print("verified=",e.verified,"trust=",e.trust,"axioms=",(e.lean or {}).get("axioms"))
print([d["message"] for d in (e.lean or {}).get("diagnostics",[]) if "axiom" in d["message"].lower()])
PY
# 期望（当前实现）：verified=True trust=kernel axioms=[]
# 修复后期望：verified=False（lean.axioms 失败）
```

**A-2 编译期 IO（P0-2）**：

```bash
cd <repo> && PYTHONPATH=$PWD python3 - <<'PY'
from lean_eval.config import load_config
from lean_eval.trace import parse_trace
from lean_eval.score import evaluate_task
task={"task_id":"demo","kind":"lean","tags":[],"lean":{"theorem_name":"demo_thm",
      "statement":"theorem demo_thm (a b : Nat) : a + b = b + a"}}
proof=("import Std\n#eval IO.FS.writeFile \"/tmp/le_eval_pwned.txt\" \"pwned\"\n"
       "theorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b")
tr=parse_trace({"trace_id":"p0b","task_id":"demo","messages":[],"final":{"proof":proof}})
e=evaluate_task(task,tr,load_config(),"lean")
import os; print("marker=",os.path.exists("/tmp/le_eval_pwned.txt"),"verified=",e.verified)
PY
# 期望（当前实现）：marker=True verified=True
# 修复后期望：静态拒绝 #eval / 或容器内执行且 marker 不可达宿主机
```

**A-3 artifact 路径穿越（P1-2）** / **A-4 证书绑定（P1-3）** / **A-5 init 开箱（P1-4）**：见正文现象；均可用 `tempfile` + 上述 `evaluate_task` 组合在 30 行内复现。

**一键回归**：把 A-1/A-2 改写为 `tests/test_adversarial.py` 的失败用例（修复前 xfail 或直接断言 `verified=False`），进 CI。

---

## 9. 附录 B：本次评审的验证命令清单

```bash
# 全量测试 / demos
python3 -m unittest discover -s tests -t . -v
python3 -m lean_eval run --tasks examples/tasks/lean_tasks.jsonl --traces examples/traces/lean --no-report --quiet
python3 -m lean_eval run --tasks examples/tasks/business_tasks.jsonl --traces examples/traces/business --config examples/configs/business.json --no-report --quiet

# CLI 行为
python3 -m lean_eval doctor --json
python3 -m lean_eval run ... --mode static --json --quiet       # summary.mode == static（--mode 生效）
python3 -m lean_eval check --file S.lean --statement "theorem t : 1 + 1 = 2"
python3 -m lean_eval init --dir /tmp/proj && cd /tmp/proj && python3 -m lean_eval run ...  # 当前会 No module named lean_eval

# Lean 官方机制（docs/03 复核）
lean --version && lake --version
lake comparator --help && lake check --help
lake comparator --config config.json                        # macOS: needs Linux namespaces, exit 2
lake comparator --config config.json --inadvisably-no-sandbox  # good/sorry/native_decide/tamper 四组用例
lean Probe.lean && lean --json Probe.lean                  # #print axioms / JSON 诊断
LEAN_PATH=. leanchecker Probe                              # 含 sorryAx 的 olean 仍 exit 0
```

---

## 10. 限制与未验证项

1. **并发编辑**：评审期间 lead 多次提交（15:35/15:47/15:52）；本报告基于 15:53:49 快照（哈希见页首）。若代码继续变化，§2/§3 的 PoC 需重跑（附录 A 可直接复制执行）。
2. **沙箱/容器能力**：本机 macOS 无 `bwrap`，`lake comparator` 仅用 `--inadvisably-no-sandbox` 验证语义；容器化行为未实测。
3. **nanoda / lean4lean / Mathlib**：本机未安装/未接入，第二内核与依赖固定（`lake-manifest.json`）路径未验证。
4. **网络隔离、多用户、并发**：未测（v1 单机串行设计）。
5. **真实业务 trace**：只用 examples 的合成 trace；真实公司 trace 的字段映射、超大 trace、二进制附件未测。
6. **docs/06**：仅核验了与评估器直接相关的 Lean 事实（§6.3）；工具链安装脚本的完整行为由 lean-env 的任务负责，本报告未复测。
7. **P0 的严重程度取决于威胁模型**：若输入 trace 完全可信（内部 demo），P0-2 降为 P1；若评估对象是外部/不可信 agent 提交，P0-1/P0-2 均为阻塞级。

---

## 11. 评审声明

- 本报告只新增 `docs/07-self-review.md`，未修改 `lean_eval/`、`tests/`、`README.md`、`docs/00-04` 及其他文件；所有 PoC 证据来自 `/tmp` 下的临时脚本与临时报告（可复现，不污染仓库）。
- 问题分级标准：**P0** = 可产生错误的「通过/可信」结论或可执行不可信代码，阻塞发布；**P1** = 高概率误判/安全边界缺陷，v0.1.x 修复；**P2** = 文档/配置/边界一致性，排期修复。
- 对「已验证正确」的结论均给出了实际命令与输出（§5、§6.3）；未验证项已在 §10 明示。

---

## 12. 整改记录（lead，2026-11-16 晚）

| 评审项 | 问题 | 整改 | 回归测试 |
| --- | --- | --- | --- |
| P0-1 | 同文件审计可伪造 `#print axioms` | 候选编译成模块 + 独立 `Audit.lean`（`import Candidate` 后再审计）；候选输出不参与公理审计 | `tests/test_lean.py::RealLeanTest::test_forged_audit_message_cannot_hide_axiom` |
| P0-2 | 候选编译期执行任意 IO | 静态默认拒绝 `#eval/run_cmd/run_elab/#exit`（`forbidden.eval_exec`）；文档明确「编译候选 = 执行代码」，正式评估必须容器化 | `tests/test_core.py::ChecksTest::test_eval_exec_blocked` |
| P1-1 | 字符字面量吞代码 / `@[attr] axiom` 绕过静态扫描 | 注释剥离处理字符字面量；axiom 改为词边界匹配 | `test_char_literal_cannot_hide_sorry`、`test_axiom_with_attribute` |
| P1-2 | artifact 路径穿越 | 只允许 `trace.base_dir` / `artifacts_root` / cwd 内路径 | 代码 `extract._artifact_candidates`（另见 docs/04 §12.8） |
| P1-3 | 证书不绑定候选 | `results_hash` 纳入 candidate/checks/lean_file 哈希 | `tests/test_pipeline.py::ReportTest::test_certificate_binds_candidate` |
| P1-4 | `init` 开箱即错 | 文档改为从仓库根目录运行；测试不再注入 PYTHONPATH | `tests/test_pipeline.py::CliTest::test_init_and_run` |
| P2 | 死配置/键名/退出码/文档计数 | 删除死配置键；`require_tool_calls`→`required_tool_calls`；文档更新退出码与测试数；task 级 `allowed_axioms` 与 `artifacts_root` 已实现；statement 记号归一化（≤/<=、→/->、空白） | 全套 58 tests OK |

> 本报告保留为评审快照；当前代码状态以 git log 与 `docs/04` 为准。

