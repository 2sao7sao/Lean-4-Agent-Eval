# Lean 4 形式化验证生态与自动化评估方案调研

> 面向项目 `lean_eval/`（trace 驱动的「类 Lean」自动化评估工具）的生态与方案调研。
> 核验时间：**2026-11-16**；所有外链均用 `web_fetch` 尝试访问，状态标注见文末「核验状态说明」。
> 本地实测环境：macOS (arm64)，elan 安装的 **Lean 4.35.0**（2026-10-12 发布）/ Lake 5.0.0；文中标注「本地实测」的结论均可在该版本复现。

> **表格图例**：✅ = 2026-11 已用 `web_fetch` 核验（HTTP 200）；⚠️ = 页面受限但经其他一手渠道交叉核验；🚧 = 待核验/无一手证据。详见 §8。

---

## TL;DR

1. **生态已从「数学形式化」扩展到「AI 证明 + 评测平台 + 软件验证基础设施」**。2026 年 11 月最值得关注的事件是 Anthropic 与 Tianyi Peng、Kevin Buzzard 及 Lean 社区发布的**完整机器验证 Fermat 大定理**工件（`anthropics/fermats-last-theorem`，Lean 4.33.1 + Mathlib v4.33.0）。其验证栈（comparator 判定 + nanoda 独立内核 + `#print axioms` 白名单 + `#guard_msgs` 回归）几乎就是「自动化评估」的参考实现。
2. **Lean 4.35.0 起，`lake comparator` 与 `lake check` 已内置**（原 `leanprover/comparator` 合并进核心）：「提交证明与被信任题目 statement 一致 + 只使用白名单公理 + 通过内核」这三件事不再需要自己实现，且默认在 `bwrap` 沙箱中构建不可信代码。**这是本项目最值得直接复用的判定器。**
3. 可复用的评估底座：`leanprover-community/repl`（JSON 协议，直接返回 `sorries`）、**LeanInteract**（Python 封装）、**Kimina Lean Server**（批量 REST 验证）、**LeanDojo-v2**（trace/数据集抽取）、**nanoda**（Rust 独立内核）、`lean --json`（机器可读诊断）。
4. **Benchmark 分层**：miniF2F/ProofNet（2021–2023，小规模、Lean 3 起源）；PutnamBench / LeanWorkbook / FormalMATH / miniCTX（Lean 4、较大规模、repo 级上下文）；**LeanEval（2026，leanprover/lean-eval）**是首个 comparator-based、带生命周期与公开 leaderboard 的正式评测平台，最值得对标。
5. 自动评估的**硬性检查链**：编译（退出码 + 诊断）→sorry 检测→**公理审计**（`#print axioms`，拒绝 `sorryAx`/自定义 axiom/`native_decide` 生成的公理）→**statement 一致性**（comparator）→（可选）独立内核重放。缺任何一环都可被 reward hacking。
6. **作弊面**包括：改/弱化 statement、加 axiom、`sorry`、`native_decide`、篡改 lakefile/依赖/缓存、definition-hole gaming、超时重试刷分、跑出沙箱。2026 年 Lean 内核本身也爆出 soundness 修复（4.32.1/4.33.0/4.33.1），说明**工具链版本是信任边界的一部分**。
7. trace 级评估的通用模式：**trace → 规范化 → 抽取最终产物 → 确定性检查器 → 证书/报告**。SWE-bench（跑测试）、τ-bench（用户模拟器 + pass^k）、Terminal-Bench（容器 + 验证脚本）、Inspect AI（评测框架）分别提供了工程参考。
8. 建议本项目：**判定逻辑尽量外包给 `lake comparator`/`lake check` + `#print axioms`，Python 只做编排、trace 记录与报告**；对「类 Lean」自研语法则实现同构的「statement 锁定 + 公理白名单 + 确定性重放」三层检查器。

---

## 1. Lean 4 形式化验证方案全景

### 1.1 mathlib4：Lean 4 的事实标准数学库

| 维度 | 事实 | 来源 |
|---|---|---|
| 定位 | 社区维护（user maintained）的 Lean 4 数学库，含编程基础设施、数学内容与 tactic | [mathlib4 README](https://github.com/leanprover-community/mathlib4) ✅ |
| 规模 | 2025-10-28 社区宣布达到 **200 万行**；同帖 cloc 复核：7,209 个 Lean 文件、**1,927,608 行**（其中代码 1,252,077 行），两种计数口径略有差异 | [Zulip 归档](https://leanprover-community.github.io/archive/stream/287929-mathlib4/topic/2.20million.html) ✅ |
| 组织方式 | PR + review；**bors 合并队列**（CI 忽略 `staging*/trying*` 临时分支，由 bors 工作流接管）；文档由 doc-gen4 生成；讨论在 Zulip | [build.yml](https://raw.githubusercontent.com/leanprover-community/mathlib4/master/.github/workflows/build.yml) ✅、README 徽章 ✅ |
| CI | GitHub Actions：`build.yml` 调用 `build_template.yml`；master push 负责**发布 olean 缓存**（OIDC 凭据，单一生产者），另有 nightly-testing 仓库 | 同上 ✅ |
| 版本固定 | `lean-toolchain` 当前为 `leanprover/lean4:v4.36.0-rc2`（2026-11-16 读取，即 mathlib 跟随最新 RC） | [lean-toolchain](https://raw.githubusercontent.com/leanprover-community/mathlib4/master/lean-toolchain) ✅ |
| 工程实践 | 下游项目用 Lake 依赖；`lake exe cache get` 拉取预编译缓存；大规模重构有 deprecation 流程 | README / 社区文档 ✅ |

**对评估的启示**：数学库演化极快，**任何 benchmark 必须固定 Lean + Mathlib 的确切版本**（`lean-toolchain` + `lake-manifest.json`），否则「同一道题」在不同时间会得到不同判定；缓存（`lake exe cache get`）提高速度但引入「缓存内容是否可信」的问题，正式评测应像 FLT 工件那样**从源码构建 Mathlib**或校验缓存哈希。

### 1.2 重大数学形式化项目（状态截至 2026-11）

| 项目 | 年份 / 当前状态 | Lean 版本 | 说明 | 链接 |
|---|---|---|---|---|
| Liquid Tensor Experiment (LTE) | 2020 挑战，**2022 年夏完成** | Lean 3 | Scholze 提出、Commelin 等完成的「liquid vector spaces 主定理」形式化；凝聚态数学仍在继续 | [lean-liquid](https://github.com/leanprover-community/lean-liquid) ✅；[宾大活动页](https://www.math.upenn.edu/events/formalizing-condensed-mathematics) ✅ |
| Sphere eversion | **2022-11-12 主定理完成** | Lean 3（后续移植 Lean 4） | Massot / van Doorn / Nash，证明「球面可外翻」；已用 Lean 4 重写 | [sphere-eversion](https://github.com/leanprover-community/sphere-eversion) ✅；[Reservoir 页面](https://reservoir.lean-lang.org/@leanprover-community/sphereeversion) ✅ |
| Polynomial Freiman–Ruzsa (PFR) | 2023 年数学证明发表后启动；**主体与第二阶段已完成**，正在扩展（bounded torsion、指数 12→11→9） | Lean 4 | Gowers–Green–Manners–Tao 的 PFR 猜想；由 Tao 组织的社区项目，采用 Blueprint 方法；README 说明已将结果回馈 mathlib，并提供 Palomar 的 Challenge/Solution + `comparator.json` | [teorth/pfr](https://github.com/teorth/pfr) ✅ |
| FLT for regular primes | 已有成熟形式化库（Reservoir 有多个发布版本；完成状态以仓库为准） | Lean 4 | 「正则素数的费马大定理」独立项目 | [flt-regular](https://github.com/leanprover-community/flt-regular) ✅；[Reservoir](https://reservoir.lean-lang.org/@leanprover-community/flt-regular/versions) ✅ |
| **Fermat 大定理（完整）** | **2026-09 宣布；2026-11-15 更新** | Lean 4.33.1 + Mathlib v4.33.0 | Anthropic × Tianyi Peng × Kevin Buzzard × Lean 社区：11 天形式化（Frey–Serre–Ribet–Wiles/Taylor–Wiles 路线）。60,475 个模块全部内核检查；`#print axioms` 恰为 `[propext, Classical.choice, Quot.sound]`；comparator + nanoda 0.4.13（1,052,234 条声明）双检查 | [anthropics/fermats-last-theorem](https://github.com/anthropics/fermats-last-theorem) ✅；[Reservoir flt_e2e](https://reservoir.lean-lang.org/@anthropics/flt_e2e) ✅；[lean4.dev 报道](https://lean4.dev/proofs/fermats-last-theorem) ✅ |
| Imperial FLT 长期项目 | **进行中**（EPSRC 资助至 2029-09） | Lean 4 | Kevin Buzzard 领导的多人长期项目，路线为 Wiles/Taylor-Wiles 的现代变体；与上面的「一次性工件」并行，二者定位不同（长期可维护库 vs 研究工件） | [ImperialCollegeLondon/FLT](https://github.com/ImperialCollegeLondon/FLT) ✅ |
| Fermat 大定理（分圆路线） | 2026-09-22 预印本 | Lean 4 | Bradley Arthur Taylor：把分圆路线形式化推进到 regular case 之外（每个指数一张证书），覆盖 17–1000 的全部素数及两个 Wolstenholme 素数；文中明确「modular route 已被 Peng et al., 2026 机器验证」 | [Zenodo 记录](https://zenodo.org/records/22901028) ✅ |
| AnnalsChallenge | 2026 | Lean 4 | 50 道 Annals of Mathematics 级问题作为 LeanEval 题集的一部分 | LeanEval [PLAN.md](https://raw.githubusercontent.com/leanprover/lean-eval/main/PLAN.md) ✅ |

> ⚠️ **对任务书原假设的修正**：任务书写「Fermat 大定理进行中」，截至 2026-11 应改为「**已有完整机器验证工件（2026）**，同时 Imperial 的长期项目仍在进行中」。另：任务书写「AlphaProof（Nature 2024）」——实际 **Nature 论文发表于 2025-11-12**（IMO 2024 银牌是 2024-07 的新闻），见 §2。

### 1.3 软件 / 系统验证：现状与代表工作

Lean 的数学生态远强于软件验证生态；CSLib 官方自述「Lean 中的计算机科学知识基础目前相当有限」（[cslib.io/about](https://www.cslib.io/about/) ✅）。可核验的代表工作：

| 方向 | 项目 / 工作 | 说明 | 链接 |
|---|---|---|---|
| CS 形式化基础设施 | **CSLib**（2026-02-20 正式启动） | 定位「计算机科学的 Mathlib」，两根支柱：形式化 CS 核心概念、构建推理真实代码的基础设施；由 Clark Barrett 等推动 | [cslib.io](https://www.cslib.io/about/) ✅；[leanprover/cslib](https://github.com/leanprover/cslib) ✅；[Zulip 公告](https://leanprover-community.github.io/archive/stream/513188-CSLib/topic/Official.20Announcement.html) ✅ |
| 产业策略语言 | **Cedar（AWS）** | 授权策略语言；其语义与安全性在 **Lean 形式模型**中定义并证明；生产引擎用 safe Rust；用于 AWS Verified Permissions / Verified Access（公开信息） | [Cedar 安全文档](https://docs.cedarpolicy.com/other/security.html) ✅；[cedar-spec](https://github.com/cedar-policy/cedar-spec) ✅ |
| Refinement types | **λert**（ICFP 2023） | 显式证明的 refinement type 系统，语义与 soundness 全部在 Lean 4 中机械化 | [arXiv 2311.13995](https://arxiv.org/abs/2311.13995) ✅；DOI [10.1145/3607837](https://doi.org/10.1145/3607837) ⚠️（ACM 反爬 403） |
| 状态机 refinement | **LeanMachines**（Formal Aspects of Computing, 2026） | Event-B 风格的状态机建模与 refinement 框架，Lean 4 实现 | DOI [10.1145/3796230](https://doi.org/10.1145/3796230) ⚠️（ACM 反爬 403） |
| Hoare 逻辑 | **QEDIA**（2026） | 带经典变量的量子程序验证框架，基于 QHL+，在 Lean 4 + Mathlib 上实现 | [arXiv 2610.17708](https://arxiv.org/abs/2610.17708) ✅ |
| 可信检查链 | **Lean4Lean / nanoda / leanchecker** | Lean4Lean：用 Lean 重写的 Lean 内核（外部检查器）；nanoda：Rust 独立内核，可带公理白名单；`leanchecker`：工具链自带的 olean 重放检查器 | [lean4lean](https://github.com/digama0/lean4lean) ✅；[nanoda_lib](https://github.com/ammkrn/nanoda_lib) ✅ |
| 判定/比对 | **Comparator**（已并入 Lean 4.35.0 核心为 `lake comparator`） | 比较 Challenge/Solution 的 statement、公理白名单、内核接受性；支持 definition holes 与外部内核 | [leanprover/comparator](https://github.com/leanprover/comparator) ✅；本地实测 ✅ |

**诚实结论**：
- 公开资料中**未见**与 CompCert（Coq）同量级的「端到端经验证的 Lean 编译器」；Lean 编译器虽以 Lean 自举，但 TCB（可信计算基）仍是内核与工具链。因此生态用「独立第二内核 + 公理白名单 + 沙箱」来降低信任面——这正是评测工具应借鉴的思路。
- 2026 年 Lean 内核爆出 soundness 问题并在 **4.32.1 / 4.33.1** 修复（发布说明点明 #14806、#14807；第三方还披露了 CVE-2026-72711「opaque 声明缓存污染」，修复版本 4.32.1/4.33.0）。**这直接影响历史评测结果的可信度**，见 §4.4。

### 1.4 产业采用（只写有据可查的）

| 机构 | 与 Lean 的关系 | 证据 / 备注 |
|---|---|---|
| Microsoft Research | Lean 由 Leonardo de Moura **在 MSR 创建**；Lean 4 早期亦在 MSR 发展，后成立独立 Lean FRO | [Simons Foundation 报道](https://www.simonsfoundation.org/news/quanta-books-releases-the-proof-in-the-code/) ✅ |
| AWS / Amazon | Cedar 使用 Lean 形式模型；Cedar 部署于 AWS 授权服务（公开信息） | [Cedar 安全文档](https://docs.cedarpolicy.com/other/security.html) ✅；IEEE SED 2025 keynote ⚠️（会议摘要，未逐页核验） |
| Google DeepMind | AlphaProof：在 Lean 环境中 RL 训练的形式证明 agent，IMO 2024 银牌；Nature 论文 2025-11-12 | [Nature DOI](https://doi.org/10.1038/s41586-025-09833-y) ✅（经 Semantic Scholar 元数据核验；Nature 页面有登录重定向 ⚠️） |
| Anthropic | 2026-11 发布完整机器验证 FLT 工件，并公开使用 comparator + nanoda 的验证流程 | [Reservoir flt_e2e](https://reservoir.lean-lang.org/@anthropics/flt_e2e) ✅；[仓库](https://github.com/anthropics/fermats-last-theorem) ✅ |
| Lean FRO | 2023-07 由 de Moura 与 Sebastian Ullrich 创立；2025-07 获 Alex Gerko **1000 万美元**（其中 500 万用于 **Mathlib Initiative**） | [Lean FRO About](https://lean-lang.org/fro/about/) ✅ |
| Jane Street | 2026-06 官方博客宣布「不再对形式化方法不感兴趣」，明确提到 Lean 等工具生态 | [Jane Street 博客](https://blog.janestreet.com/formal-methods-at-jane-street-index/) ✅ ——**仅有表态，未找到生产系统使用 Lean 的一手材料** |
| Meta | **未找到可核验的一手材料** | 标为「待核验」；不要写入正式结论 |

---

## 2. LLM / Agent + Lean 自动定理证明生态（重点）

### 2.1 主要模型与工具

| 项目 | 机构 | 年份 | 方法一句话 | 链接 | 对「自动化评估」的启示 |
|---|---|---|---|---|---|
| DeepSeek-Prover-V1 | DeepSeek-AI | 2024 | 大规模合成形式化数据 + 迭代证明，训练 7B 模型 | [arXiv 2405.14333](https://arxiv.org/abs/2405.14333) ✅ | 训练数据来自 autoformalization，**题目 statement 质量**成为评估噪声源 |
| DeepSeek-Prover-V1.5 | DeepSeek-AI | 2024（ICLR 2025） | 证明助手反馈 + RL + MCTS 树搜索；截断-续跑利用中间状态 | [arXiv 2408.08152](https://arxiv.org/abs/2408.08152) ✅ | 搜索会消耗大量 Lean 调用，评测需记录**调用次数/编译耗时**而非只看 pass@k |
| DeepSeek-Prover-V2 | DeepSeek-AI | 2025-04 | 671B MoE（DeepSeek-V3 架构；模型名标注 671B），RL 学习**子目标分解** | [arXiv 2504.21801](https://arxiv.org/abs/2504.21801) ✅；[repo](https://github.com/deepseek-ai/DeepSeek-Prover-V2) ✅；[HF](https://huggingface.co/deepseek-ai/DeepSeek-Prover-V2-671B) ⚠️（未核验） | 输出「子目标 + 最终证明」多段 trace，评估要**只认最终 theorem 的编译结果** |
| Goedel-Prover | Goedel-LM | 2025-02 | 开源 frontier 自动定理证明模型 | [arXiv 2502.07640](https://arxiv.org/abs/2502.07640) ✅；[repo](https://github.com/Goedel-LM/Goedel-Prover) ✅ | 开源权重 + 可复现训练，适合做 baseline |
| Goedel-Prover-V2 | Goedel-LM | 2025-08（ICLR 2026） | scaffolded 数据合成 + self-correction，刷新开源 SOTA | [arXiv 2508.03613](https://arxiv.org/abs/2508.03613) ✅；[repo](https://github.com/Goedel-LM/Goedel-Prover-V2) ✅ | 训练用了合成题，评测需**去污染**（时间切分/新题） |
| Kimina-Prover Preview | Moonshot AI + Numina | 2025-04 | 72B 模型，RL 训练「类人」形式推理；首个 miniF2F 80%+ 的公开结果；72B 于 2025-07 发布 | [arXiv 2504.11354](https://arxiv.org/abs/2504.11354) ✅；[repo](https://github.com/MoonshotAI/Kimina-Prover-Preview) ✅ | 配套 Kimina Lean Server 证明了**批量验证基础设施**是竞争力的组成部分 |
| AlphaProof | Google DeepMind | IMO 2024 银牌；Nature 2025-11-12 | RL agent 在 Lean 形式环境中搜索证明；TTRL（test-time RL）生成课程变体 | [Nature DOI](https://doi.org/10.1038/s41586-025-09833-y) ✅ | 闭源、无公开 harness；其成功依赖**可自动验证的 Lean 环境**，印证「验证器即环境」 |
| LeanDojo | LeanDojo 团队 | 2023（NeurIPS） | 从 Lean 仓库抽取 proof state/tactic/premise（trace），训练检索增强的 ReProver | [arXiv 2306.15626](https://arxiv.org/abs/2306.15626) ✅；[repo](https://github.com/lean-dojo/LeanDojo) ✅（原库已弃用，指向 v2） | **trace schema 的事实参考**：状态、tactic、premise、文件位置；检索用 R@k |
| LeanDojo-v2 | LeanDojo 团队 | 2025（NeurIPS 2025） | 端到端框架：仓库 tracing、lifelong 数据集、检索增强 agent、Pantograph 驱动证明、HF 训练/推理 | [repo](https://github.com/lean-dojo/LeanDojo-v2) ✅；[NeurIPS 页面](https://neurips.cc/virtual/2025/loc/san-diego/131051) ✅ | 若要**从 trace 训练/评估 agent**，它是现成底座；Pantograph 提供程序化交互 |
| LeanCopilot | LeanDojo 团队 | 2024 | Lean 内 LLM copilot：`suggest_tactics`、premise 选择、证明搜索 | [arXiv 2404.12534](https://arxiv.org/abs/2404.12534) ✅；[repo](https://github.com/lean-dojo/LeanCopilot) ✅ | 交互式多轮补全的评估需要**逐 step 记录候选与选择** |
| LeanSearch | 研究团队（arXiv 2403.13310） | 2024 | 自然语言 → Mathlib 定理的语义检索 | [arXiv 2403.13310](https://arxiv.org/abs/2403.13310) ✅；[repo](https://github.com/frenzymath/LeanSearch) ✅ | 检索质量可作为 trace 的「上下文质量」指标 |
| LeanSearch v2 | frenzymath | 2026-05 | 全局 premise 检索（standard/reasoning 双模式） | [arXiv 2605.13137](https://arxiv.org/abs/2605.13137) ✅；[repo](https://github.com/frenzymath/LeanSearch-v2) ✅ | premise 检索从「单步」走向「整题」，影响 pass@k 归因 |
| LeanExplore | Justin Asher | 2025-06 | Lean 4 声明语义搜索：多源嵌入 + 混合排序，覆盖 Batteries/Init/Lean/Mathlib/PhysLean/Std | [arXiv 2506.11085](https://arxiv.org/abs/2506.11085) ✅；[repo](https://github.com/lean-explore/lean-explore) ✅ | 可作为 agent 的「声明检索工具」并评测其工具调用效率 |
| Kimina Lean Server | Project Numina / Moonshot | 2025-04（v3 2025-12） | FastAPI 包装 Lean REPL：REST 接口、多 REPL 并行、LRU 缓存复用 import，专为 RL 批量验证设计 | [arXiv 2504.21230](https://arxiv.org/abs/2504.21230) ✅；[repo](https://github.com/project-numina/kimina-lean-server) ✅ | **批量验证服务**的参考架构：缓存 import、并行进程、超时与错误分类 |
| Lean REPL | Lean 社区 | 持续维护 | JSON stdin/stdout；命令/tactic 模式；返回 messages 与 `sorries`（含 goal、proofState），支持环境回退 | [repo](https://github.com/leanprover-community/repl) ✅ | **评估器最低成本接入方式**：一次 REPL 会话完成编译 + sorry 定位 |
| LeanInteract | Auguste Poiroux | 2024–2026 | Python 接口封装 Lean/REPL，支持临时项目、Mathlib、返回 sorry 位置与诊断 | [repo](https://github.com/augustepoiroux/leaninteract) ✅；PyPI `lean-interact` ⚠️（pypi 反爬） | 若不想自己管 REPL 子进程，这是最省事的 Python 层 |
| h1 | 2026（arXiv 2610.35962） | 2026-10 | 极简 harness：不做分解/搜索结构，模型多轮「推理-tool call-提交验证器」直到成功或触达成本上限 | [arXiv 2610.35962](https://arxiv.org/abs/2610.35962) ✅ | 说明 **test-time compute 预算**必须进入评估协议（cost cap） |
| NanoProof | 2026（arXiv 2610.11605） | 2026-10 | 开源高效 Lean 4 ATP；发布 LeanTree（从 Mathlib 抽取的独立验证结构化证明树） | [arXiv 2610.11605](https://arxiv.org/abs/2610.11605) ✅ | 结构化 proof tree 是比自然语言 trace 更可检查的中间产物 |
| ATLAS / AutoformBot | 2026（arXiv 2605.29955） | 2026-08 | 多 agent 教材自动形式化：26 本教材、45,000+ 声明 | [arXiv 2605.29955](https://arxiv.org/abs/2605.29955) ⚠️（仅检索摘要核验，未逐页读） | 「规模化 autoformalization」会成为新的**题目来源与污染源** |

**「lean-server」说明**：生态中没有唯一权威的同名项目。最接近的公开实现是 ① `leanprover-community/repl`（Lean 侧 JSON REPL）、② **Kimina Lean Server**（REST + 并行批量）、③ **LeanInteract**（Python 侧封装）。任务书中的「lean-server」建议按这三者理解，不要写成单一仓库。🚧

### 2.2 三条技术路线与评估含义

1. **数据合成 + SFT/迭代**（V1、Goedel、LeanWorkbook）：瓶颈在「题目 statement 的语义正确性」，评估要区分「证明失败」与「题目本身不成立/被 autoformalize 错」。
2. **RL + 树搜索 + 子目标分解**（V1.5、V2、Goedel-V2、Kimina、AlphaProof）：一次提交 = 一棵搜索树/多段 trace；评估需固定 **attempt 预算与超时**，否则不可比。
3. **检索/工具/Agent**（LeanDojo、LeanSearch、LeanExplore、LeanCopilot、h1）：能力体现在「多轮工具调用的效率与最终正确率」，**trace 本身是评估对象**，不只是日志。

最新趋势（2026）：从「刷 miniF2F」转向 ① 更难的题库（LeanEval/AnnalsChallenge、PutnamBench、FormalMATH）；② **agent harness 与 test-time compute**（h1）；③ **形式化质量本身**（FormalMATH 的语义验证、CriticLean 类工作 🚧）。

---

## 3. Benchmark 与自动评估 harness

### 3.1 Benchmark 对比

| Benchmark | 规模 | 难度/领域 | 依赖 Mathlib | 验证方式 | 公开 harness | 局限 |
|---|---|---|---|---|---|---|
| **miniF2F** [repo](https://github.com/openai/miniF2F) ✅ / [Lean4 port](https://github.com/rahul3613/miniF2F-lean4) ✅ | **488**（244 valid + 244 test；Lean/Isabelle/Metamath 各 244，HOL Light 165） | AMC/AIME/IMO 风格高中–本科 | 是（Lean 版） | Lean 编译 + 无 sorry（各 harness 自实现） | 仅数据 + 示例证明；无统一官方 harness | 规模小、已被高度污染；原始为 Lean 3；Lean 4 迁移版非官方 |
| **ProofNet** [repo](https://github.com/zhangir-azerbayev/ProofNet) ✅ / [Lean4 port](https://github.com/rahul3613/proofNet-lean4) ✅ | **371** | 本科教材习题 | 是 | Lean 编译 + 无 sorry | 数据仓库；无统一 harness | Lean 3 起源、自动形式化质量参差、规模小 |
| **PutnamBench** [repo](https://github.com/trishullab/PutnamBench) ✅ | 论文 **1,692**（Lean 4 640、Isabelle 640、Coq 412）；README 2026 版 **1,724**（1962–2025） | Putnam 竞赛 | 是 | 各语言 REPL/编译验证；含 factored solutions | 仓库 + 官方 leaderboard（评测脚本以论文/仓库为准） | 竞赛题为主；部分题需「先给出数值答案」；多语言导致口径不一 |
| **LeanWorkbook** [arXiv 2406.03847](https://arxiv.org/abs/2406.03847) ✅ / [HF 数据](https://huggingface.co/datasets/InternLM/Lean-Workbook) ⚠️（未核验） | **57,231** 题（另有 Lean Workbook Plus 82,893 题）；含 21 道 IMO | 竞赛级，由自然语言数学题（半）自动形式化而来 | 是（Lean v4.8.0-rc1 环境） | 编译 + 证明检查 | 代码在 [InternLM-Math](https://github.com/InternLM/InternLM-Math) 🚧（未核验） | 大量 statement 由 autoformalize 产生，语义正确性需抽查；非标准 benchmark（更像训练集） |
| **FormalMATH** [repo](https://github.com/Sphere-AI-Lab/FormalMATH-Bench) ✅ | **5,560** 条语义验证的 Lean 4 statement | 竞赛 + 本科多领域 | 是 | 人类-in-the-loop：类型检查 + LLM 语义校验 + 反证 + 专家 review | 仓库提供数据与评测 | 语义验证依赖 LLM；最强模型仍仅 **28.31% Pass@32**（DeepSeek-Prover-V2） |
| **miniCTX** [论文](https://arxiv.org/abs/2408.03350) ✅ / [评测代码](https://github.com/cmu-l3/minictx-eval) ✅ | **762** 定理 / 6 个项目（v3；早期版本 200/4 项目） | repo 级「长上下文」证明 | 是（每个项目自己的 Mathlib 快照） | Lean REPL 编译 + 无 sorry | `minictx-eval`（Lean REPL 驱动） | 依赖具体项目版本；上下文可达数万 token；题目随时间演化 |
| **LeanEval** [repo](https://github.com/leanprover/lean-eval) ✅ / [leaderboard](https://lean-lang.org/eval/) ✅ | **235** 题（2026-08，含 50 道 AnnalsChallenge）；v1 审计目录 299 题（2026-08-20） | 高难形式化；三大组：formalization-evaluation / software-verification / open-problems | 是（pin 具体 Mathlib） | **comparator**（statement 一致 + 公理白名单 + 内核）+ nanoda；提交经 CI 重放 | 完整：manifest、生成器、沙箱、提交服务、leaderboard | 新平台、题量仍小、题集持续演化（statement_revision） |
| **ABEL** [OpenReview](https://openreview.net/pdf?id=kk3mSjVCUO) ✅ | — | — | — | 在 miniF2F/ProofNet/PutnamBench 上评测 | **无公开代码/数据**（NanoProof 2026 指出） | **严格说不是 benchmark，而是 RL 训练方法**；任务书把它列为 benchmark 需修正 |

> 说明：miniF2F 的 Lean 3 原版仓库通常记为 `openai/miniF2F`（已核验 200）；亦有 `facebookresearch/miniF2F` 说法（Lean4 移植版 README 引用）。两者关系以官方为准 🚧。

### 3.2 评估实现细节（harness 设计清单）

**(1) 编译验证。** 最外层是 `lake build` / `lean` 的退出码；但注意**警告不等于失败**（`declaration uses 'sorry'` 是 warning，退出码仍为 0，本地实测）。因此必须解析诊断信息：`lean --json` 会把消息以 JSON 逐行输出（本地实测 `lean --help` 明确列出该选项），或直接使用 REPL 返回的 `sorries` 字段。

**(2) pass@k 定义。** 标准无偏估计（Chen et al. 2021）：生成 n 个样本、其中 c 个正确，则
`pass@k = 1 - C(n-c, k) / C(n, k)`。对证明任务，实践中常报告 **pass@1（贪心）** 与 **pass@k（k 次独立尝试）**，需在报告中写清 k、采样温度、每次尝试的 token/工具预算。**不要**把「人工从 n 个结果里挑一个」当作 pass@k。

**(3) 超时与资源限制。** 每题设置 wall-clock / CPU / 内存上限；冷启动成本不可忽略（本机 `lean --version` 冷启动约 2.5–3.7s，来自同项目工具链冒烟测试的观测）。建议：预编译依赖（`lake exe cache get`）+ 复用 REPL 环境；把「编译耗时」「验证耗时」「模型耗时」分开记录；超时计为失败并保留日志。

**(4) sorry / axiom 审计。** `#print axioms foo` 是核心手段，本地实测（Lean 4.35.0，`import Std`）：

```lean
theorem t_decide : 2 + 2 = 4 := by decide
#print axioms t_decide
-- 't_decide' does not depend on any axioms

theorem t_sorry : True := by sorry
#print axioms t_sorry
-- 't_sorry' depends on axioms: [sorryAx]

theorem t_native : (1234 + 5678 = 6912) := by native_decide
#print axioms t_native
-- 't_native' depends on axioms: [t_native._native.native_decide.ax_1_1]

theorem t_choice (α : Type) (h : Nonempty α) : ∃ _ : α, True := ⟨Classical.choice h, trivial⟩
#print axioms t_choice
-- 't_choice' depends on axioms: [Classical.choice]

theorem t_omega (n : Nat) (h : n > 3) : n > 1 := by omega
#print axioms t_omega
-- 't_omega' depends on axioms: [propext, Quot.sound]

axiom myAx : False
theorem t_use_ax : False := myAx
#print axioms t_use_ax
-- 't_use_ax' depends on axioms: [myAx]
```

要点：
- 允许的公理集合一般为 **`{propext, Classical.choice, Quot.sound}`**（Lean 的三条标准公理）。
- `sorry` 引入 `sorryAx`；**传递依赖**也会暴露（依赖含 sorry 的引理，`#print axioms` 同样报 `sorryAx`）。
- `native_decide` 会引入**由编译器信任的生成公理**；4.35.0 中名称形如 `<thm>._native.native_decide.ax_1_1`（版本相关，旧版本曾为 `Lean.ofReduceBool`——**不要硬编码名字，应做「白名单以外一律拒绝」**）。
- 自定义 `axiom`/`constant` 同样会被列出。
- 仅用 `leanchecker` 重放**不能**发现 sorry：本地实测含 `sorryAx` 的 olean 用 `LEAN_PATH=. leanchecker Probe2` 仍退出 0。**公理审计必须单独做。**

**(5) statement 保护（防改题/弱化）。** 标准做法是 **Challenge/Solution 分离**：
- `Challenge.lean`：可信题目，theorem 以 `sorry` 占位；
- `Solution.lean`：提交方写的同名 theorem（可放在自己的命名空间，由桥接文件导出）；
- comparator 验证「两边 statement 相同 + 公理白名单 + 内核接受」。

本地实测 `lake comparator`（Lean 4.35.0，macOS 用 `--inadvisably-no-sandbox` 仅供本地开发）：

```toml
# lakefile.toml
name = "comp_probe"
version = "0.1.0"

[[lean_lib]]
name = "Challenge"

[[lean_lib]]
name = "Solution"
```

```json
// config.json
{
  "challenge_module": "Challenge",
  "solution_module": "Solution",
  "theorem_names": ["todo1"],
  "permitted_axioms": ["propext", "Quot.sound", "Classical.choice"]
}
```

| 提交内容 | comparator 结果（本地实测） |
|---|---|
| `theorem todo1 : 1 + 1 = 2 := by rfl` | `Lean default kernel accepts the solution` / `Your solution is okay!`（退出 0） |
| `:= by sorry` | `error: Illegal axiom detected: 'sorryAx'`（退出 1） |
| `:= by native_decide` | `error: Illegal axiom detected: 'todo1._native.native_decide.ax_1_1'` |
| `axiom cheat : 1 + 1 = 2` + 使用 | `error: Illegal axiom detected: 'cheat'` |
| statement 改成 `2 + 2 = 4` | `error: Challenge and solution theorem statement do not match: 'todo1'` |
| statement 弱化为 `1 + 1 = 2 ∨ True` | 同上（statement 不一致） |

补充：`lake comparator` 默认要求 **bwrap 沙箱**（Linux namespaces）；macOS 上会报 `sandbox ... needs Linux namespaces`（退出 2）。正式评测应在 Linux 容器/CI 中运行，或使用 `--inadvisably-no-sandbox` 仅做可信输入的本地开发。另有一个 **definition holes** 的特殊作弊面：若题目允许参赛者填 `def ChallengeSolution : Prop := sorry`，参赛者可以「定义」一个平凡命题再证明等价式；comparator 对此有专门检查（名字/类型/universe/safety 必须一致，且不得加公理），设计题目时应限制 holes 数量与用途。

**(6) Mathlib / 工具链版本固定。**
- 项目级：`lean-toolchain` + `lake-manifest.json`（comparator 明确要求 manifest，因为沙箱内不能写项目目录）。
- 平台级：LeanEval 的 `supported-toolchains.json` 为每个配置 pin 自己的 Mathlib/TauCeti 及传递依赖，当前支持 **Lean v4.35.0 与 v4.36.0-rc2**；提交服务按提交处的 `lean-toolchain` 选择配置。
- 记录：报告里必须写清 toolchain commit、Mathlib commit、题目 statement digest。

**(7) 容器化 / 沙箱。**
- `lake comparator` / `lake check`：**bwrap**（bubblewrap）沙箱；不可信项目在沙箱内构建、导出，Lake 自身地址空间**不加载**其 `.olean`。
- 旧 comparator：`landrun` + `lean4export`。
- LeanEval：bubblewrap 0.12.0 + 独立工具链 + 提交归档。
- 通用 benchmark：SWE-bench 用 Docker；Kimina Lean Server 用 Docker；Terminal-Bench 用容器/Harbor。

**(8) 证书 / 可复现报告。** 建议每题生成 JSON 证书：`problem_id, attempt, toolchain, mathlib_rev, statement_digest, verdict, axioms, compile_ms, check_ms, logs_hash, checker_version`。FLT 工件的做法可以照搬：用 `#guard_msgs in #print axioms fermat_last_theorem` 把「公理集合」变成**编译期回归测试**（本地实测 `#guard_msgs` 在 4.35.0 可用）；LeanEval 则用「结果收据 + 归档 sidecar」记录 toolchain 与 benchmark commit。

### 3.3 工具链实测记录（Lean 4.35.0，2026-11-16）

| 检查 | 命令 | 结果 |
|---|---|---|
| 版本 | `lean --version` | Lean 4.35.0 (arm64-apple-darwin24.6.0, commit eb6cafb) |
| 机器可读诊断 | `lean --json` | 支持：`--json report Lean output (e.g., messages) as JSON (one per line)` |
| 内核重放 | `LEAN_PATH=. leanchecker Probe2` | 退出 0；**不检查公理策略**（含 sorry 的 olean 也通过） |
| 判定器 | `lake comparator --config config.json` | 需 Linux `bwrap`；macOS 报 `sandbox ... needs Linux namespaces`（退出 2） |
| 判定器（本地开发） | `lake comparator --config config.json --inadvisably-no-sandbox` | 见 §3.2 表格：正确/错误/改题均按预期判定 |
| 独立检查 | `lake check`（4.35.0 内置） | 帮助文本：构建默认目标、导出、经内核重放，**任何非标准公理即报错** |
| 回归断言 | `#guard_msgs in #print axioms foo` | 可用（期望输出不匹配则编译失败） |

---

## 4. 从 trace 出发的 Agent 评估范式

### 4.1 通用轨迹级评估框架的评分思路

| 框架 | 年份 | 评分对象 | 核心机制 | 可迁移点 |
|---|---|---|---|---|
| **SWE-bench** [repo](https://github.com/SWE-bench/SWE-bench) ✅ / [论文](https://arxiv.org/abs/2310.06770) ✅ | 2023（ICLR 2024） | 最终 patch | 在 Docker 中应用 patch、跑仓库测试；`resolved` = 所有 FAIL_TO_PASS 通过且 PASS_TO_PASS 不回归；有 Verified 子集（500 题） | **用「外部测试」定义成功**；容器保证一致性；区分「跑成功」与「判定失败」 |
| **τ-bench** [repo](https://github.com/sierra-research/tau-bench) ✅ / [论文](https://arxiv.org/abs/2406.12045) ✅ | 2024 | 多轮对话轨迹 | LLM 用户模拟器 + 领域工具/策略；`pass^k` 衡量 k 次重复的一致性；原仓库任务已过时，指向 `tau2-bench`（[repo](https://github.com/sierra-research/tau2-bench) ✅ raw README 可读，HTML 偶发 502 ⚠️） | **用户/环境模拟器**是 agent 评估的必要组件；pass^k 惩罚不稳定行为 |
| **Terminal-Bench** [tbench.ai](https://www.tbench.ai/) ✅ | 2025 起（2026-11 已到 **4.1**） | 容器内终端任务 | 任务自带验证脚本；Harbor 调度容器；Stanford / Harbor / Laude Institute 托管；强调防「训练集污染」（GUID 提示） | 任务 = 指令 + 环境 + **验证脚本**；容器快照即环境规格 |
| **Inspect AI** [repo](https://github.com/UKGovernmentBEIS/inspect_ai) ✅ | 2024– | 样本/多轮对话 | UK AI Security Institute 的评测框架；solver/scorer/sandbox 抽象；200+ 预置评测；日志可复现 | **solver→scorer 的确定性流水线**与结构化日志设计可直接借鉴 |

### 4.2 Lean-specific：proof-search / agent trace 评估

- **LeanDojo（v1）**：从真实仓库抽取 proof state、tactic、premise，构成可训练的 trace；评估指标同时包含检索 **R@k** 与证明 **pass@k**。它证明了「trace 抽取」本身是基础设施能力。
- **LeanDojo-v2 / Pantograph**：把「仓库 tracing → 数据集 → agent 训练 → 证明搜索」打通；agent 通过程序化接口与 Lean 交互，天然产生结构化 trace。
- **LeanEval（2026）**：comparator 判定 + 提交归档，但作者在 PLAN.md 中坦白「**几乎不收集解答是如何产生的数据**」，leaderboard 无法回答过程性问题——这正是 trace 驱动评估的机会。
- **h1（2026）**：极简 agent 循环（多轮推理 + 工具调用 + 提交验证器，直到成功或成本上限），刻意不加分解/搜索结构；评估的是「**在成本约束下持续尝试**」的能力。
- **NanoProof / LeanTree（2026）**：发布从 Mathlib 抽取的**独立验证的结构化证明树**，说明「可检查的中间产物」（而不是自然语言理由）是更可靠的评估材料。
- **FLT 工件（2026）**：把 `#print axioms` 期望值写成 `#guard_msgs` 编译期断言，并用 comparator/nanoda 双重验证——**这就是「证书式」评估的工业级样例**。

### 4.3 可复用的评估流水线模式

```text
┌────────────┐   ┌─────────────┐   ┌──────────────┐   ┌────────────────────┐   ┌────────────────┐
│ Agent trace │ → │ 规范化/校验 │ → │ 抽取最终产物 │ → │ 确定性检查器        │ → │ 证书/报告      │
│ (JSONL 事件)│   │ schema+重放  │   │ final proof  │   │ 编译+公理+statement │   │ verdict+hashes │
└────────────┘   └─────────────┘   └──────────────┘   └────────────────────┘   └────────────────┘
```

设计要点：
1. **trace 只作证据，不作判定依据**：判定永远由确定性检查器给出；LLM judge 只能作为辅助信号。
2. **可重放**：记录工具调用、退出码、stdout/stderr 摘要、耗时；同一 trace 重放应得到同一判定。
3. **隔离**：每次 attempt 独立目录/容器；不依赖上一次的编译产物。
4. **预算化**：attempt 数、wall-clock、token、工具调用次数全部写入报告。
5. **可审计**：报告包含 statement digest、toolchain/mathlib 版本、checker 版本与日志哈希。

### 4.4 常见作弊面（reward hacking）与检测

| 手法 | 原理 | 检测 / 对策 |
|---|---|---|
| 改 statement / 弱化命题 | 证明一个更弱的命题 | Challenge/Solution 分离 + comparator statement 比对（本地实测可拒绝）；statement digest + revision |
| 加 `axiom` / `constant` | 直接假设结论 | `#print axioms` 白名单；`lake comparator` 的 `permitted_axioms`；`lake check` 非标准公理报错 |
| `sorry` | 占位符 | `sorryAx` 审计；REPL `sorries`；诊断 warning 扫描 |
| `native_decide` | 信任编译器求值 | 生成的 `_native.native_decide.ax_*` 不在白名单即拒绝（版本相关，勿硬编码） |
| import / 依赖篡改 | 污染数学库或 lakefile、替换 `.olean` | 固定 `lake-manifest.json` + 只读依赖 + 从源码/可信缓存构建；沙箱内不加载不可信 `.olean` |
| definition-hole gaming | 题目留了可填的 `def`，参赛者把它定义为平凡命题 | comparator 对 holes 做名字/类型/universe/safety 检查并限制可使用公理；题目设计尽量不留 Prop 洞 |
| 环境/配置篡改 | 改 toolchain、`LEAN_PATH`、workspace 配置 | 不可信代码在 bwrap/容器中构建；trusted driver 清理 PATH/LD_LIBRARY_PATH；manifest 校验 |
| 超时/重试刷分 | 大量重试取最好结果 | 固定 k 与总预算；记录全部 attempt；pass@k 只算协议内次数 |
| 网络/横向移动 | 下载外部证明或逃逸 | 禁网、非特权用户、只读挂载、bwrap/容器 |
| 内核/工具链漏洞 | 利用 soundness bug 伪造证明 | pin 修复版本（≥4.32.1，建议 4.33.1+ / 4.35.0 stable）；第二内核复核；升级后**批量重跑**历史结果 |
| 题目/解答泄露 | 训练数据污染 | 时间切分（miniCTX 的 temporal split）、新题（LeanEval 持续加题）、提交归档+时间戳 |

> 2026 年的两个具体警告：① Lean 4.33.1 修复了 #14806/#14807 两个 **kernel soundness** 问题（发布说明）；② 第三方披露 **CVE-2026-72711**（opaque 声明缓存污染，可在无公理情况下推出 `0 = 1`，修复于 4.32.1/4.33.0）。二者都说明：**评测的信任边界包含 Lean 工具链版本本身**，Nanoda 等「独立」内核也需要版本更新才能免疫同类漏洞（4.33.1 说明中提到该伪证明也被 nanoda 接受）。

---

## 5. 对 `lean_eval` 的启示清单（供 docs/04 使用）

1. **判定器不要自己造**：优先调用 `lake comparator`（statement + 公理 + 内核）与 `lake check`（非标准公理检查）。Lean 4.35.0 已内置；Python 侧只负责组织 Challenge/Solution、解析输出、记录证书。
2. **三层判定顺序固定**：编译（退出码 + `lean --json` 诊断）→ 公理白名单（`#print axioms`）→ statement 一致性（comparator）→（可选）独立内核（nanoda）。任何一层失败即失败，保留全部证据。
3. **题目文件与提交文件物理分离**：`Challenge.lean`（可信、只读、含 `sorry` 占位）+ `Solution.lean`/`Submission/`（提交方）；禁止提交方修改 `lakefile`、`lean-toolchain`、`lake-manifest.json`、`Challenge.lean`。
4. **固定三元组**：`lean-toolchain` + `lake-manifest.json` + 题目 statement digest，全部写入报告；升级工具链后支持批量重跑与结果对比（应对 kernel soundness 修复）。
5. **trace schema 先定**：JSONL 事件 `{seq, ts, kind, payload}`；至少覆盖 tool_call、command、exit_code、diagnostics、sorries、axioms、compile_ms、model_ms、budget_left。参考 LeanDojo 的 proof-state/tactic/premise 字段与 REPL 的 `sorries` 结构。
6. **预算化**：每 attempt wall-clock（建议 300–900s，可配置）、内存、token/工具调用次数上限；超时=失败；pass@k 明确 k 与采样参数，不允许多次重试后挑最好。
7. **负向测试内置到 CI**：准备 sorry / 自定义 axiom / native_decide / 改 statement / 弱化 statement / 篡改 import 的样例，要求检查器**全部拒绝**（本调研 §3.2 的 comparator 表可直接作为期望输出）。
8. **证书化输出**：每题一个 JSON 证书（problem_id、toolchain、mathlib、statement_digest、verdict、axioms、耗时、日志 hash、checker 版本）+ 人类可读摘要；便于回归、审计与 leaderboard。
9. **沙箱与用户**：正式评测跑在 Linux（bwrap/容器）、非特权用户、禁网；macOS 本地开发可用 `--inadvisably-no-sandbox`，但结果不得用于正式榜单。
10. **「类 Lean」自研语法**：如果 `lean_eval` 面向自研语言而非真实 Lean，则按同构实现三层：① 语法/类型检查退出码与结构化诊断；② **statement 锁定**（提交编译单元的声明类型与题目模板做规范化比较/hash）；③ **公理/占位符白名单**（显式记录所有「未证明假设」类别，拒绝未授权项）+ 确定性重放。语义上与 comparator 的「同一命题、只允许标准公理、内核接受」一一对应。

---

## 6. 可直接复用的组件与代码

| 组件 | 用途 | 成熟度 / 注意 | 链接 |
|---|---|---|---|
| `lake comparator` / `lake check` | 判定 statement 一致 + 公理白名单 + 内核重放；沙箱 | **首选**；Lean ≥4.35.0；沙箱需 Linux bwrap；本地实测可用（no-sandbox） | [Lean 4.35.0 内置]（`lake comparator --help`）；[comparator 旧仓](https://github.com/leanprover/comparator) ✅ |
| `leanprover-community/repl` | JSON REPL：命令/tactic 模式、messages、sorries、环境回退 | 成熟、轻量；需自管进程 | [repo](https://github.com/leanprover-community/repl) ✅ |
| `lean --json` | 机器可读诊断 | Lean 4.35.0 本地实测支持 | [Lean 文档](https://lean-lang.org/doc/reference/latest/) ✅（参考手册） |
| LeanInteract | Python 封装 Lean：临时项目、Mathlib、sorry/诊断 | 活跃维护；PyPI `lean-interact` | [repo](https://github.com/augustepoiroux/leaninteract) ✅ |
| Kimina Lean Server | 批量 REST 验证、并行 REPL、LRU import 缓存 | 生产可用（Docker 镜像） | [repo](https://github.com/project-numina/kimina-lean-server) ✅ |
| nanoda | Rust 独立内核；可做第二检查器/公理白名单 | 与 Lean 版本需匹配；构建需 Rust | [repo](https://github.com/ammkrn/nanoda_lib) ✅ |
| lean4lean | 用 Lean 写的 Lean 内核/外部检查器 | 研究项目 | [repo](https://github.com/digama0/lean4lean) ✅ |
| LeanDojo-v2 | trace 抽取、数据集、agent、Pantograph | 适合训练/agent 评估底座 | [repo](https://github.com/lean-dojo/LeanDojo-v2) ✅ |
| miniCTX eval | Lean REPL 驱动的 repo 级评测 | 可借鉴 harness 结构 | [repo](https://github.com/cmu-l3/minictx-eval) ✅ |
| ntp-toolkit | Lean 4 数据抽取工具 | 可借鉴 trace 抽取 | [repo](https://github.com/cmu-l3/ntp-toolkit) ✅ |
| PutnamBench | 多语言题库 + 评测脚本/leaderboard | 竞赛题，含 factored solution | [repo](https://github.com/trishullab/PutnamBench) ✅ |
| LeanEval | comparator 题库、manifest、提交/归档/leaderboard 全流程 | 设计参考价值最高 | [repo](https://github.com/leanprover/lean-eval) ✅；[site](https://lean-lang.org/eval/) ✅ |
| Palomar registry | Lean 验证结果注册表：固定 statement + 依赖库 + 评审意见 | 可作为「证书/注册」产品形态参考 | [palomar-registry.org](https://palomar-registry.org) ✅ |
| Inspect AI | 通用评测框架（solver/scorer/sandbox/log） | 工程参考 | [repo](https://github.com/UKGovernmentBEIS/inspect_ai) ✅ |

---

## 7. 未核验 / 存疑 / 失效链接（请勿直接引用为事实）

| 项 | 状态 | 说明 |
|---|---|---|
| Meta 与 Lean 的关系 | 🚧 未核验 | 未找到一手材料；不要写「Meta 使用 Lean」 |
| Jane Street 生产使用 Lean | 🚧 未核验 | 仅有 2026-06 官方博客「开始重视形式化方法」的表态 |
| 「lean-server」单一仓库 | 🚧 不存在/歧义 | 按 REPL / Kimina / LeanInteract 三者理解 |
| AlphaProof Nature 页面 | ⚠️ 受限 | Nature 页面登录重定向；标题/日期经 Semantic Scholar 元数据核验（2025-11-12, DOI 10.1038/s41586-025-09833-y） |
| λert / LeanMachines 的 ACM 页面 | ⚠️ 403 | Cloudflare 反爬；仅用 arXiv 2311.13995 与检索摘要，DOI 待人工核验 |
| τ²/τ³-bench GitHub HTML | ⚠️ 偶发 502 | raw README 可读；引用的是仓库存在性而非页面稳定性 |
| ABEL 的代码/数据 | 🚧 未公开 | NanoProof（2026）称其未发布代码/数据；不要写成「public benchmark with harness」 |
| LeanEval 当前题量 | ⚠️ 动态 | PLAN.md 写 235（2026-08），v1 审计写 299（2026-08-20）；以仓库当前 manifest 为准 |
| `native_decide` 生成公理名 | ⚠️ 版本相关 | 4.35.0 实测为 `<thm>._native.native_decide.ax_1_1`；旧版本为 `Lean.ofReduceBool`，勿硬编码 |
| CVE-2026-72711 | ⚠️ 第三方披露 | 官方 release notes 确认 4.33.1 有 kernel soundness 修复（#14806/#14807）；CVE 编号来自第三方 PoC 仓库，待官方确认 |
| ATLAS / AutoformBot | ⚠️ 仅摘要 | 未逐页阅读论文；数字（26 教材/45k 声明）来自检索摘要 |
| LeanWorkbook 代码仓 | 🚧 未核验 | 论文称代码开源于 InternLM-Math；HF 数据集页面未逐页核验 |
| 数学形式化项目的精确完成月份 | ⚠️ | PFR 的完成日期、flt-regular 的完成时间等以各项目官方发布为准；本文只用「已完成/进行中」+ 可核验版本信息 |

---

## 8. 核验状态说明与主要来源

- **✅ 2026-11 已核验**：`web_fetch` 返回 HTTP 200，且页面标题/内容与引用一致（GitHub 仓库页 200 即视为可访问，不保证章节能渲染）。
- **⚠️ 受限**：页面返回登录/反爬/502，但通过其他一手渠道（Semantic Scholar、raw README、官方 release notes 等）交叉核验。
- **🚧 待核验**：未取得一手证据，或名称/数字存在歧义；文中已显式标注。

主要来源（按主题）：
- mathlib / Lean 工具链：[mathlib4](https://github.com/leanprover-community/mathlib4)、[build.yml](https://raw.githubusercontent.com/leanprover-community/mathlib4/master/.github/workflows/build.yml)、[lean-toolchain](https://raw.githubusercontent.com/leanprover-community/mathlib4/master/lean-toolchain)、[2M 行统计](https://leanprover-community.github.io/archive/stream/287929-mathlib4/topic/2.20million.html)、[Lean 4.33.1 release notes](https://lean-lang.org/doc/reference/stable/releases/v4.33.1/)、[Lean 参考手册](https://lean-lang.org/doc/reference/latest/)。
- 重大形式化：[PFR](https://github.com/teorth/pfr)、[LTE](https://github.com/leanprover-community/lean-liquid)、[sphere eversion](https://github.com/leanprover-community/sphere-eversion)、[FLT 工件](https://github.com/anthropics/fermats-last-theorem)、[FLT Reservoir](https://reservoir.lean-lang.org/@anthropics/flt_e2e)、[lean4.dev 报道](https://lean4.dev/proofs/fermats-last-theorem)、[Imperial FLT](https://github.com/ImperialCollegeLondon/FLT)、[分圆路线预印本](https://zenodo.org/records/22901028)。
- 软件/系统验证：[CSLib](https://www.cslib.io/about/)、[leanprover/cslib](https://github.com/leanprover/cslib)、[Cedar 安全文档](https://docs.cedarpolicy.com/other/security.html)、[cedar-spec](https://github.com/cedar-policy/cedar-spec)、[λert arXiv](https://arxiv.org/abs/2311.13995)、[QEDIA arXiv](https://arxiv.org/abs/2610.17708)、[Lean4Lean](https://github.com/digama0/lean4lean)、[nanoda](https://github.com/ammkrn/nanoda_lib)、[comparator](https://github.com/leanprover/comparator)。
- LLM/Agent：[DeepSeek-Prover-V1](https://arxiv.org/abs/2405.14333)、[V1.5](https://arxiv.org/abs/2408.08152)、[V2](https://arxiv.org/abs/2504.21801)、[Goedel-Prover](https://arxiv.org/abs/2502.07640) / [V2](https://arxiv.org/abs/2508.03613)、[Kimina-Prover](https://arxiv.org/abs/2504.11354)、[AlphaProof Nature DOI](https://doi.org/10.1038/s41586-025-09833-y)、[LeanDojo](https://arxiv.org/abs/2306.15626)、[LeanDojo-v2](https://github.com/lean-dojo/LeanDojo-v2)、[LeanCopilot](https://arxiv.org/abs/2404.12534)、[LeanSearch](https://arxiv.org/abs/2403.13310) / [v2](https://arxiv.org/abs/2605.13137)、[LeanExplore](https://arxiv.org/abs/2506.11085)、[Kimina Lean Server](https://arxiv.org/abs/2504.21230)、[REPL](https://github.com/leanprover-community/repl)、[LeanInteract](https://github.com/augustepoiroux/leaninteract)、[h1](https://arxiv.org/abs/2610.35962)、[NanoProof](https://arxiv.org/abs/2610.11605)。
- Benchmark / harness：[miniF2F](https://github.com/openai/miniF2F)、[miniF2F-lean4](https://github.com/rahul3613/miniF2F-lean4)、[ProofNet](https://github.com/zhangir-azerbayev/ProofNet)、[ProofNet-lean4](https://github.com/rahul3613/proofNet-lean4)、[PutnamBench](https://github.com/trishullab/PutnamBench)、[LeanWorkbook](https://arxiv.org/abs/2406.03847)、[FormalMATH](https://github.com/Sphere-AI-Lab/FormalMATH-Bench)、[miniCTX](https://arxiv.org/abs/2408.03350) / [eval](https://github.com/cmu-l3/minictx-eval)、[LeanEval](https://github.com/leanprover/lean-eval)、[LeanEval site](https://lean-lang.org/eval/)、[ABEL](https://openreview.net/pdf?id=kk3mSjVCUO)。
- 轨迹级评估：[SWE-bench](https://github.com/SWE-bench/SWE-bench)、[τ-bench](https://github.com/sierra-research/tau-bench)、[Terminal-Bench](https://www.tbench.ai/)、[Inspect AI](https://github.com/UKGovernmentBEIS/inspect_ai)。
- 产业：[Lean FRO](https://lean-lang.org/fro/about/)、[Simons 报道（MSR）](https://www.simonsfoundation.org/news/quanta-books-releases-the-proof-in-the-code/)、[Jane Street 博客](https://blog.janestreet.com/formal-methods-at-jane-street-index/)、[Palomar](https://palomar-registry.org)。

---

*本文为调研文档，不修改 `lean_eval/`、`README.md`、`examples/`、`tests/`、`docs/00`、`docs/01`、`docs/02`、`docs/04` 等其他文件。所有「本地实测」结论来自 Lean 4.35.0 / macOS arm64；跨版本行为请以复测为准。*
