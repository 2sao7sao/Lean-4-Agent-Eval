<img src="assets/readme-banner.png" alt="Lean-4-Agent-Eval — 把验收转化为可核验的评估合同" width="100%" />

<p align="center">
  7SAO 自进化 Agent 能力栈第 3 层 ·
  <a href="https://github.com/2sao7sao/EvolveMemory">EvolveMemory</a>（人） ·
  <a href="https://github.com/2sao7sao/EvolveKB">EvolveKB</a>（知识） ·
  <strong>Lean-4-Agent-Eval</strong>（验证）
</p>

# Lean-4-Agent-Eval

**从简短需求沟通到可审查评估合同、双实现独立核验评估集与 Lean 必检判定模型，让验收标准、过程证据和最终交付一一对应。**

<p align="center">
  <a href="./README.md">English</a> ·
  <a href="#quick-start">快速开始</a> ·
  <a href="#how-it-works">工作流程</a> ·
  <a href="#current-evidence">当前证据</a> ·
  <a href="#status-and-roadmap">状态与路线</a> ·
  <a href="#boundaries">验证边界</a> ·
  <a href="#documentation">文档索引</a>
</p>

<p align="center">
  <a href="https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml"><img src="https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI workflow status" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-E8B78D" alt="MIT 许可证" /></a>
  <a href="./pyproject.toml"><img src="https://img.shields.io/badge/python-3.11%2B-E8B78D" alt="Python 3.11+" /></a>
  <a href="./CHANGELOG.md"><img src="https://img.shields.io/badge/version-0.3.0_(M2_offline)-E8B78D" alt="版本 0.3.0 — M2 离线原型" /></a>
  <a href="./formal/lean-toolchain"><img src="https://img.shields.io/badge/Lean_4-verdict_model-E8B78D" alt="Lean 4 判定模型" /></a>
</p>

## 为什么做这个项目

Agent 完成了一次工具调用、写出了一份通顺报告，并不直接说明用户的业务目标已经达成。可靠的评估需要先把模糊需求拆解为明确、可追溯的标准，再用独立证据核验实际过程与交付物，且绝不把“证据缺失（`UNKNOWN`）”或遗漏检查悄悄算作通过。

`Lean-4-Agent-Eval` 围绕 **需求拆解 → 验收标准生成 → 评估集构建 → 执行取证 → 分层验证 → 回归迭代** 建设。

| 能力 | 当前可用范围（`v0.3.0`，M0–M2 离线原型） |
| --- | --- |
| 澄清需求 | 从简短中文/英文术语沟通识别月度销售快照到 PPT 的关键字段；缺失、不确定、冲突或超范围要求先追问。 |
| 生成验收标准 | 根据金额口径、月份、币种单位、分组维度、页数、语言和外发权限，动态生成 6 条需求、8 个必检项与 5 类证据要求。 |
| 审查与更正 | 保存多轮记录与字段来源（`T001`…）；绑定合同 `SHA-256` 审查哈希；任何需求更正都会使旧确认立即失效。 |
| 校验合同结构 | 校验 Schema、引用、必检覆盖及冻结条件；空合同、缺必检覆盖或存在未决问题均拒绝通过。 |
| 自动构建评估集 | 从已确认合同与基准 CSV 生成 **55** 个正常（12）、边界（13）、异常（30）场景，按 `19 / 18 / 18` 划分开发/校准/保留分区且同源变体不跨区。 |
| 双实现参考复算 | 主路径使用 Python `Decimal` + `Fraction` 精确计算；独立核验器使用位置式 CSV 解析 + `SQLite` 整数聚合复算全部金额与逐行审计明细。 |
| 检验评分器 | 用 **60** 个合成控制样本（`12 PASS`、`39 FAIL`、`6 UNKNOWN`、`3 ERROR`）测试差一分钱、错单位/分组、零基期伪造增长率、关键词堆砌、缺证据和模拟提取故障。 |
| 形式化判定模型 | Lean 4（`formal/Lean4AgentEval/Verdict.lean`，**11 个命名定理**）证明非空必检通过条件、失败优先、遗漏必检项阻止通过等性质，并审计公理依赖。 |

当前版本是 **本地确定性领域规则原型**，无需模型 API Key。M0–M2 离线流程已接通；真实 Agent 执行、实际 `.pptx` 解析与全页渲染、运行器工具边界 trace 采集在 M3 推进（[Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1)）。

<a id="quick-start"></a>
## 快速开始

需要 Python 3.11+。演示使用合成沟通记录与合成订单数据，在本地运行。

```bash
git clone https://github.com/2sao7sao/Lean-4-Agent-Eval.git
cd Lean-4-Agent-Eval
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt

# 1. 重放 M1 需求澄清 -> 合同审查 -> 合成确认
.venv/bin/python scripts/intake.py demo

# 2. 从已确认合同构建 M2 评估集（55 个场景 + 60 个评分器控制）
.venv/bin/python scripts/evalset.py build \
  --contract .artifacts/m1-demo/contract.json \
  --input examples/sales-to-ppt/input/sales.csv \
  --out .artifacts/m2-demo

# 3. 在独立进程中复算参考答案与控制样本
.venv/bin/python scripts/evalset.py verify \
  --bundle .artifacts/m2-demo \
  --contract .artifacts/m1-demo/contract.json
```

M1 预期输出摘要（`scripts/intake.py demo`）：

```text
needs_clarification → needs_clarification → ready_for_review → requirements_confirmed
user_turns: 3 · requirements: 6 · acceptance_checks: 8
contract_status: draft · execution_ready: false
```

M2 预期输出摘要（`scripts/evalset.py build` 与 `verify`）：

- `status: "PASS_FOR_M2_DATASET_AND_CONTROLS"`
- `reference_checks: 55`（开发/校准/保留为 `19 / 18 / 18`；正常 `12`、边界 `13`、异常 `30`；可计算 `24`、需澄清 `31`）
- `control_count: 60`（`12 PASS`、`39 FAIL`、`6 UNKNOWN`、`3 ERROR`；其中 `FAIL` 表示故意构造的错误候选被评分器正确拒绝）

在 `.artifacts/m1-demo/` 查看 `contract.json`、`review.md`、`session.json`；在 `.artifacts/m2-demo/` 查看 `bundle.json`、`verification.json`、`agent/` 与 `evaluator/`。只将单个 `agent/<split>/<case-id>/` 目录交给被测 Agent；`evaluator/` 保存私有参考答案、逐行审计明细和评分器反例。输出目录不可覆盖，重跑时请更换 `--out`（或执行 `.venv/bin/python scripts/evalset.py demo --out .artifacts/another-demo`）。

启动一次交互式需求沟通：

```bash
.venv/bin/python scripts/intake.py chat \
  --request '帮我分析销售数据，做一份五页中文PPT给经营负责人，说明变化贡献。' \
  --session .artifacts/my-intake/session.json \
  --out .artifacts/my-intake/export
```

支持一次补充多个口径、用“更正：…”修改已有口径（自动使旧确认失效），以及通过 `reply` 继续已保存会话；详见 [沟通与合同 API](docs/intake.md)。

<a id="how-it-works"></a>
## 工作流程

```mermaid
flowchart TD
  A["模糊用户需求"] --> B["M1：提取显式字段 · 缺失与冲突澄清"]
  B --> C["可审查草案合同 + 逐字段来源 + SHA-256 审查哈希"]
  C --> D["哈希绑定的需求确认（状态保持 draft）"]
  D --> E["M2：分层场景构建（55 个 CSV 场景 · 19/18/18 分区）"]
  E --> F["双实现参考复算（Decimal/Fraction vs 位置式 CSV + SQLite）+ 60 个评分器控制"]
  F -. "M3 下一阶段 (#1)" .-> G["运行器边界：真实 Agent trace + analysis.json + 渲染 PPTX"]
  G -. "必检回执映射" .-> H["Lean 4 判定核心：PASS / FAIL / UNKNOWN / ERROR"]
```

关键口径未补齐或存在冲突时，`contract` 保持为 `null`，系统不会悄悄替用户选一种解释。**需求已确认不等于执行已就绪：** 当前完整业务检查器仍标为 `planned`，生成合同保持 `draft`（`execution_ready: false`），确认记录也不构成邮件或外发批准。

<a id="current-evidence"></a>
## 当前证据

于 **2026-12-05** 基于主干提交 `38d3d95`（Python 3.11.7）重新核验，并与 2026-11-16 的 [M1 验收记录](docs/m1-validation.md)、[M2 验收记录](docs/m2-validation.md) 一致：

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
.venv/bin/python scripts/check_project.py
```

| 验证切片 | 命令 / 来源 | 实测结果（`38d3d95`） | 说明范围 |
| --- | --- | --- | --- |
| Python 全量回归 | `python -m unittest discover -s tests -p 'test_*.py' -v` | **70 / 70 通过** | 覆盖合同边界、澄清状态机、更正使确认失效、精确小数与分数计算、分区隔离、篡改参考检测及评分器反例。 |
| 仓库资产检查 | `python scripts/check_project.py` | `PASS_FOR_REPOSITORY_ASSETS` | 校验 JSON Schema、手工基准夹具（`examples/sales-to-ppt/`，10 行订单，`2200.00` → `1800.00` 元，差额 `-400.00` 元，精确比例 `-2/11` / `-18.18%`）、M1 重放及本地文档相对链接。 |
| M1 沟通重放 | `python scripts/intake.py demo` | `PASS_FOR_M1_DEMO`（`6` 需求 / `8` 必检） | 3 轮合成用户消息生成带哈希确认的 `draft` 合同，不越过执行冻结门禁。 |
| M2 数据集与独立复算 | `python scripts/evalset.py build` + `verify` | **55 / 55** 参考核验 + **60 / 60** 控制一致 | 独立 SQLite 整数聚合与主路径逐字段、逐行一致；60 个正反控制样本全部符合预期判定。 |
| Lean 4 判定模型（`v4.35.0`） | `python3 scripts/check_formal.py`（`main` CI） | **11 个命名定理** + **4 个负向控制** | 本地未安装 `lake` 时不重跑；由 GitHub Actions 在 `38d3d95` 核验通过（[CI Run #44452136053](https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/runs/44452136053)，2026-11-19）。 |

<a id="status-and-roadmap"></a>
## 状态与路线

当前源码包版本：`0.3.0`（首个打包草案版本，对应 M0–M2 离线里程碑）。

| 里程碑 / 方向 | 当前状态 | 下一项验收步骤 |
| --- | --- | --- |
| **M0** — 产品架构、合同 Schema 与 Lean 判定核心 | **已完成** | 持续在 CI 保持 Schema 引用、基准重算与 11 条定理公理审计通过。 |
| **M1** — 确定性需求沟通到评估合同 | **已完成**（销售到 PPT 规则） | 补充真实需求表达与用户审查样本，确保不确定口径始终触发澄清而非猜测。 |
| **M2** — 离线评估集构建与双实现参考核验 | **已完成**（`55` 场景 / `60` 控制） | 待接入运行环境后补齐保留集（holdout）的进程级访问隔离。 |
| **M3** — 真实文件、PPTX 渲染与运行器 trace | **下一阶段**（[Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1)） | 接入运行器/工具边界采集 trace，解析实际 `analysis.json` 与渲染 `.pptx` 页面，跑通首个真实 Agent 端到端闭环。 |
| **M4** — 裁判校准与预算化回归迭代 | **规划中** | 建立人工校准集评估裁判误差，区分 `pass@k` 与重复一致性，禁止靠放宽合同标准换取高分。 |
| **文档站点与发布工程** | **已就绪（`v0.3.0`）** | 合并至 `main` 后开启 GitHub Pages（`docs/` 工作流）并正式发布 `v0.3.0`。 |

各阶段完成门禁详见 [实施路线](docs/roadmap.md)。

<a id="boundaries"></a>
## 验证边界（当前不证明什么）

- **Lean 证明范围有限：** [`formal/Lean4AgentEval/Verdict.lean`](formal/Lean4AgentEval/Verdict.lean) 中的 11 个命名定理仅证明必检项判定聚合（`combine`、`aggregate`、`evaluateRequired`），**不证明**自然语言理解、Python 与 Lean 实现等价性、CSV/PPT 解析正确性、trace 真实性或 Agent 性能。
- **尚未执行真实 Agent 与实际 PPTX 验收：** 当前 M1/M2 回执均明确标注 `agent_execution: NOT_PERFORMED`、`actual_ppt_validation: NOT_IMPLEMENTED`、`full_contract_verdict: NOT_ASSESSED`。PPT 评分器控制仅操作合成提取字段，不证明真实 `.pptx` 可打开或排版可读。
- **规则解析与哈希边界：** `SalesSpecCompiler` 仅覆盖文档列出的月度销售快照到 PPT 模板，不含通用 LLM 语义理解；`SHA-256` 审查哈希与数据包指纹用于检测意外变更，不认证确认人真实身份，也不能抵御主动篡改者同时重写内容与哈希。
- **合成分区不等于生产保留集：** `19 / 18 / 18` 分区验证同源变体隔离与字节去重，尚无进程权限隔离或真实未知业务样本，不能据此报告总体成功率或置信区间。

完整信任边界说明见 [验证范围与信任边界](docs/verification-boundary.md)。

<a id="documentation"></a>
## 文档索引

| 资源 | 用途 |
| --- | --- |
| [英文静态站点（`docs/index.html`）](docs/index.html) | 面向 GitHub Pages 的单页概览：合同结构、验证边界、里程碑与复现命令。 |
| [沟通与合同 API（`docs/intake.md`）](docs/intake.md) | 支持口径、会话状态机、CLI 子命令与 Python API（`SalesSpecCompiler`）。 |
| [评估集与参考核验（`docs/evaluation-dataset.md`）](docs/evaluation-dataset.md) | 输入规则、55 个场景分层、`agent/` 与 `evaluator/` 隔离、双实现复算与 60 个评分器控制。 |
| [系统架构（`docs/architecture.md`）](docs/architecture.md) | 模块端口（`ports.py`）、核心对象生命周期、哈希规范及 trace / 端到端验收分离。 |
| [合同语义（`docs/evaluation-contract.md`）](docs/evaluation-contract.md) · [`schemas/`](schemas) | 合同字段、冻结条件、五类检查方法与四值判定（`PASS` / `FAIL` / `UNKNOWN` / `ERROR`）。 |
| [验证范围与信任边界（`docs/verification-boundary.md`）](docs/verification-boundary.md) | 形式证明、确定性复算与经验评分各自覆盖与未覆盖的边界。 |
| [M1 验收记录（`docs/m1-validation.md`）](docs/m1-validation.md) · [M2 验收记录（`docs/m2-validation.md`）](docs/m2-validation.md) | 2026-11-16 本地检查结果、有意义的失败测试与复现命令。 |
| [销售分析到 PPT 样例（`examples/sales-to-ppt/README.md`）](examples/sales-to-ppt/README.md) | 10 行合成订单快照、手算参考值、量表草案与 12 项原始覆盖计划。 |
| [版本说明（`docs/releases/v0.3.0.md`）](docs/releases/v0.3.0.md) · [`CHANGELOG.md`](CHANGELOG.md) | `v0.3.0` 变更摘要、提交演进与原型边界。 |
| [`src/lean4_agent_eval/`](src/lean4_agent_eval) · [`tests/`](tests) · [`formal/`](formal) | Python 核心实现、70 项 `unittest` 测试与 Lean 4 判定模型及公理审计。 |

## 贡献、相关项目与许可证

阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 了解本地环境配置、必跑检查与 M3 贡献切入点（[Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1)）。请遵守 [SECURITY.md](SECURITY.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)：仓库只维护合成样例与验证代码，切勿提交任何 API 密钥、真实业务数据、私有沟通记录或 `.artifacts/` 产物。

**7SAO 自进化 Agent 能力栈**同系列项目（当前均为独立原型，后续按共享 trace 与闭环提案逐步衔接）：

- **第 1 层 — [EvolveMemory](https://github.com/2sao7sao/EvolveMemory)：** 受治理的长期用户记忆运行时（写入策略、使用门控、更正与审计）。
- **第 2 层 — [EvolveKB](https://github.com/2sao7sao/EvolveKB)：** 面向执行的知识运行时（证据化 claims、`SKILL.md` playbook 与评审演进）。
- **第 3 层 — Lean-4-Agent-Eval（本仓库）：** 验收合同、双实现评估集核验与 Lean 4 必检判定聚合。

本项目采用 [MIT 许可证](LICENSE)。
