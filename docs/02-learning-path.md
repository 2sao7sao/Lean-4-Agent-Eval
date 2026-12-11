# Lean 4 学习路径（6 周，从零到小型形式化验证）

> **配套文档**：[docs/01-lean4-primer.md](01-lean4-primer.md)（语法与工具链入门）。
> **时间基准**：2026-11；Lean 4.35.0 / Lake 5.0.0 实测环境。
> **外链核验**：表中链接均于 2026-11 用 HTTP 请求核验为 200（标注「2026-11 已核验」）；无法核验的会明确标出。

## 目录

1. [路径总览](#1-路径总览)
2. [六周详细计划](#2-六周详细计划)
3. [资源清单](#3-资源清单)
4. [两条路线：工程师速成 / 数学背景](#4-两条路线工程师速成--数学背景)
5. [验收自测题（附思路）](#5-验收自测题附思路)
6. [Mathlib 下载、体积与国内网络方案](#6-mathlib-下载体积与国内网络方案)
7. [如何用本仓库的评估脚本检验自己的证明](#7-如何用本仓库的评估脚本检验自己的证明)
8. [链接核验汇总](#8-链接核验汇总)

---

## 1. 路径总览

**前提**：会至少一门编程语言（Python/JS 即可），不要求数学专业背景；每天 1-1.5 小时或周末集中学习。
**总量**：6 周、约 55-65 小时；每周一个可验收的产出。
**总目标**：结课时能独立完成一个小型 Lean 4 项目——定义数据结构、写规格、证明 10+ 条定理、**无 `sorry`**、公理审计通过。

| 周 | 主题 | 关键能力 | 主要材料 | 耗时 |
| --- | --- | --- | --- | --- |
| W1 | 工具链 + 函数式编程 | 安装 elan/lake，写递归/模式匹配函数 | FPL、Lean 中文文档、leanlings | 8h |
| W2 | 命题与证明 | 命题即类型、term/tactic、命题逻辑 | TPIL 前 3 章、NNG4、Logic and Proof | 10h |
| W3 | 归纳法与数据结构 | induction、列表引理、结构归纳 | TPIL 4-6 章、Mechanics of Proof | 10h |
| W4 | 自动化 tactic 与 Mathlib | decide/simp/omega/linarith/norm_num/ring | MIL 第 1-2 章、tactic 手册 | 12h |
| W5 | 程序验证 | 规格、前置/后置条件、函数正确性 | Logical Verification (Lean 4) | 10h |
| W6 | 小型项目 | 独立形式化 + 公理审计 + 文档 | MIL 后续章节 / Formalising Mathematics | 12h |

> 每周结束时都有一个「自测检查点」：不通过就不要进下一周，回补比硬推进便宜。

---

## 2. 六周详细计划

### W1：工具链 + 函数式编程（8h）

**目标**：装好 Lean 4 工具链与 VS Code 扩展；能写 `def`/`match`/递归函数；理解 `#eval`、`lake build`、出错时如何读诊断。

**材料**
- 安装：[Lean 中文文档 · 安装指南](https://www.leanprover.cn/install/)（2026-11 已核验）；[Lean 官方安装页](https://lean-lang.org/install/)（2026-11 已核验）
- 工具链：[Lean4 工具链（elan/lake 中文教程）](https://www.leanprover.cn/tutorial/elan-lake/)（2026-11 已核验）
- 教材：[Functional Programming in Lean](https://lean-lang.org/functional_programming_in_lean/) 第 1-3 章（2026-11 已核验）；中文：[Lean 函数式编程](https://www.leanprover.cn/fp-lean-zh/)（2026-11 已核验）
- 练习：[leanlings（70 个小练习）](https://github.com/SamuelSchlesinger/leanlings)（2026-11 已核验）

**练习**：`lake new hello` → `lake build`；用 `#eval` 验证斐波那契、列表求和、字符串处理；把 FPL 前 3 章课后题做完。

**自测检查点**
- [ ] `lean --version`、`lake --version` 正常；`lake build` 退出码 0
- [ ] 能解释 `lean-toolchain`、`lakefile.toml` 各自作用
- [ ] 能写递归函数并用 `#eval` 验证至少 3 个
- [ ] 看到错误时能说出「文件:行:列 + 错误消息」并能定位

### W2：命题与证明（10h）

**目标**：理解 Curry–Howard（命题即类型）；熟练使用 `exact`/`intro`/`apply`/`rw`/`rfl`；能完成命题逻辑证明。

**材料**
- [Theorem Proving in Lean 4](https://lean-lang.org/theorem_proving_in_lean4/) 第 1-3 章（2026-11 已核验）；中文：[Lean 4 定理证明](https://www.leanprover.cn/tp-lean-zh/Intro/)（2026-11 已核验）
- 在线游戏：[Natural Number Game 4](https://adam.math.hhu.de/#/g/leanprover-community/nng4)（2026-11 已核验，浏览器内运行）
- 逻辑教材：[Logic and Proof](https://leanprover-community.github.io/logic_and_proof/) 前 3 章（2026-11 已核验）
- 入门回顾：[docs/01-lean4-primer.md](01-lean4-primer.md) §2-§4

**练习**：用 term 和 tactic 两种写法各证一遍三段论；证明 `P → ¬¬P`、`(P → Q) → (¬Q → ¬P)`、`P ∧ Q ↔ Q ∧ P`；NNG4 通关前两个世界。

**自测检查点**
- [ ] 能不看资料写出 `(P → Q) → (Q → R) → (P → R)` 的两种证明
- [ ] 能解释「证明是通过类型检查的项」并用 `#print` 查看生成的项
- [ ] 知道 `rfl` 只证定义相等，`simp` 才能用重写引理
- [ ] 自己写的定理 `#print axioms` 不含 `sorryAx`

### W3：归纳法与数据结构（10h）

**目标**：掌握 `induction`/`cases`；能对列表、自然数、自定义归纳类型做结构归纳；学会先证辅助引理。

**材料**
- TPIL 第 4-6 章（归纳命题、策略组合）
- [The Mechanics of Proof](https://hrmacbeth.github.io/math2001/) 前 3 章（2026-11 已核验，Lean 4 教材，适合数学风格证明）
- [docs/01](01-lean4-primer.md) 示例 3/7

**练习**：手写 `length_append`、`map_length`、`sum_append`、`reverse_length`；证明 `0 + n = n`（注意：`rfl` 不行，要归纳/simp）。给自定义 `Tree` 类型写 `size`/`depth` 并证明关系。

**自测检查点**
- [ ] 能独立写出 `(xs ++ ys).length = xs.length + ys.length` 且不查答案
- [ ] 能解释为什么 `nil` 分支需要 `simp` 而 `rfl` 不够
- [ ] 遇到证不出的目标时，会先尝试引入辅助引理（`have`/`theorem`）
- [ ] 能对自定义 `inductive` 类型做归纳证明

### W4：自动化 tactic 与 Mathlib 入门（12h）

**目标**：掌握 `decide`/`simp`/`omega`（核心）与 `linarith`/`norm_num`/`ring`（Mathlib）；学会在 Mathlib 中检索引理。

**材料**
- [Mathematics in Lean](https://leanprover-community.github.io/mathematics_in_lean/) 第 1-2 章（2026-11 已核验；**需 Mathlib**）；中文：[Lean 形式化数学](https://www.leanprover.cn/math-in-lean-zh/)（2026-11 已核验）
- [tactic 中文手册](https://www.leanprover.cn/mathlib4_help/tactics/)（2026-11 已核验）
- [Mathlib4 文档](https://leanprover-community.github.io/mathlib4_docs/)（2026-11 已核验，用于检索引理）
- 本仓库 [docs/01](01-lean4-primer.md) §3.2 速查表

**练习**：用 `omega` 证明 5 条线性算术；用 `linarith`/`norm_num`/`ring` 各证 3 条；`lake new proj math` 建带 Mathlib 的项目并完成 MIL 第 1 章练习。

**自测检查点**
- [ ] 能判断一个目标该用 `decide`、`omega` 还是 `linarith`（是否可判定/是否线性）
- [ ] 能在 Mathlib4 文档里按名字/类型找到需要的引理
- [ ] 能解释 `#print axioms` 中 `propext`/`Classical.choice`/`Quot.sound` 的含义
- [ ] 能解释为什么 `simp only [...]` 比裸 `simp` 更可控

### W5：程序验证（10h）

**目标**：给函数写规格（spec），证明函数满足规格；理解前置条件、后置条件、不变式。

**材料**
- [The Hitchhiker's Guide to Logical Verification（2026 版，Lean 4）](https://github.com/lean-forward/logical_verification_2026)（2026-11 已核验）
- [Logical Verification 课程主页](https://lean-forward.github.io/logical-verification/)（2026-11 已核验，含历年版本）
- FPL 中「函数式程序验证」相关章节；本仓库 [docs/01](01-lean4-primer.md) 示例 7

**练习**：为 `sum`/`reverse`/`map` 写规格并证明；证明 `reverse (reverse xs) = xs`（需辅助引理）；证明尾递归/累加器版本与原函数等价。

**自测检查点**
- [ ] 能说明「规格」与「实现」的区别，并给出至少 2 个规格
- [ ] 能独立证明 `reverse (reverse xs) = xs`（允许查阅辅助引理思路）
- [ ] 理解为什么定理语句比测试更难写但更强
- [ ] 能给证明写简短注释，说明每一步依赖哪条引理

### W6：小型项目（12h）

**目标**：独立完成一个小型形式化项目并通过公理审计。

**选题（任选其一）**
1. 形式化一种数据结构（栈/队列/二叉搜索树）的插入、查找、不变式；
2. 形式化基础算术恒等式库（交换/结合/分配律，映射到 `Nat` 与 `Int`）；
3. 数学路线：MIL 某章练习 + [Formalising Mathematics 2024](https://www.ma.imperial.ac.uk/~buzzard/xena/formalising-mathematics-2024/)（2026-11 已核验）中的一个小节。

**材料**：[Mathematics in Lean](https://leanprover-community.github.io/mathematics_in_lean/) 后续章节（需 Mathlib）；[Lean Zulip](https://leanprover.zulipchat.com/)（2026-11 已核验，卡住时提问）。

**交付物**
- 一个 Lake 项目（`lake build` 通过）；
- 10+ 条定理，**无 `sorry`**；
- `#print axioms` 审计结果（仅白名单公理）；
- 一页 README，说明形式化了什么、哪些没做、为什么。

**自测检查点**
- [ ] `lake build` 退出码 0 且无 warning
- [ ] 全文无 `sorry`（`lean -DwarningAsError=true` 通过）
- [ ] 每条主定理的 `#print axioms` 可解释
- [ ] 能向他人 10 分钟讲清项目的规格与证明结构

---

## 3. 资源清单

| # | 资源 | 类型 | 适用阶段 | 需 Mathlib | 免费 | 链接（核验状态） |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Theorem Proving in Lean 4 | 官方教材 | W2-W4 | 否 | 是 | [lean-lang.org](https://lean-lang.org/theorem_proving_in_lean4/) · 2026-11 已核验 |
| 2 | Functional Programming in Lean | 官方教材 | W1-W2 | 否 | 是 | [lean-lang.org](https://lean-lang.org/functional_programming_in_lean/) · 2026-11 已核验 |
| 3 | Mathematics in Lean | 教材（习题为主） | W4-W6 | **是** | 是 | [leanprover-community](https://leanprover-community.github.io/mathematics_in_lean/) · 2026-11 已核验 |
| 4 | Natural Number Game 4 | 在线游戏 | W1-W2 | 否 | 是 | [adam.math.hhu.de](https://adam.math.hhu.de/#/g/leanprover-community/nng4) · 2026-11 已核验 |
| 5 | Lean 官方文档 | 文档门户 | 全程 | 否 | 是 | [lean-lang.org/documentation](https://lean-lang.org/documentation/) · 2026-11 已核验 |
| 6 | Lean Language Reference | 参考手册 | W3+ | 否 | 是 | [lean-lang.org/doc/reference](https://lean-lang.org/doc/reference/latest/) · 2026-11 已核验 |
| 7 | Lean FAQ | 排障 | 全程 | 否 | 是 | [lean-lang.org/faq](https://lean-lang.org/faq/) · 2026-11 已核验 |
| 8 | Lean Zulip | 社区问答 | 全程 | — | 是 | [leanprover.zulipchat.com](https://leanprover.zulipchat.com/) · 2026-11 已核验 |
| 9 | Mathlib4 文档 | API 检索 | W4+ | — | 是 | [mathlib4_docs](https://leanprover-community.github.io/mathlib4_docs/) · 2026-11 已核验 |
| 10 | Mathlib4 仓库 | 源码 | W5+ | — | 是 | [github.com/leanprover-community/mathlib4](https://github.com/leanprover-community/mathlib4) · 2026-11 已核验 |
| 11 | Lean 4 仓库 / Releases | 源码/版本 | 全程 | — | 是 | [github.com/leanprover/lean4](https://github.com/leanprover/lean4) · 2026-11 已核验 |
| 12 | Lean 社区学习页 | 索引 | 全程 | — | 是 | [leanprover-community learn](https://leanprover-community.github.io/learn.html) · 2026-11 已核验 |
| 13 | elan | 工具 | W1 | — | 是 | [github.com/leanprover/elan](https://github.com/leanprover/elan) · 2026-11 已核验 |
| 14 | VS Code Lean 4 扩展 | 工具 | W1 | — | 是 | [Marketplace](https://marketplace.visualstudio.com/items?itemName=leanprover.lean4) · 2026-11 已核验 |
| 15 | Logic and Proof | 逻辑教材 | W2-W3 | 否 | 是 | [leanprover-community](https://leanprover-community.github.io/logic_and_proof/) · 2026-11 已核验 |
| 16 | The Mechanics of Proof | 教材（数学证明） | W3-W5 | **是** | 是 | [hrmacbeth.github.io](https://hrmacbeth.github.io/math2001/) · 2026-11 已核验 |
| 17 | Formalising Mathematics 2024 | 课程资料 | 数学路线/W6 | **是** | 是 | [Imperial](https://www.ma.imperial.ac.uk/~buzzard/xena/formalising-mathematics-2024/) · 2026-11 已核验 |
| 18 | Hitchhiker's Guide to Logical Verification 2026 | 课程/书（Lean 4） | W5 | 部分 | 是 | [github.com/lean-forward](https://github.com/lean-forward/logical_verification_2026) · 2026-11 已核验 |
| 19 | leanlings | 练习集（70 题） | W1 | 否 | 是 | [github.com/SamuelSchlesinger/leanlings](https://github.com/SamuelSchlesinger/leanlings) · 2026-11 已核验 |
| 20 | Lean Web（在线编辑器） | 在线环境 | 全程 | 视页面而定 | 是 | [live.lean-lang.org](https://live.lean-lang.org/) · 2026-11 已核验 |
| 21 | Lean 中文文档 | 中文门户 | 全程 | — | 是 | [leanprover.cn](https://www.leanprover.cn) · 2026-11 已核验 |
| 22 | Lean 4 定理证明（中文） | 中文教材 | W2-W4 | 否 | 是 | [leanprover.cn/tp-lean-zh](https://www.leanprover.cn/tp-lean-zh/Intro/) · 2026-11 已核验 |
| 23 | Lean 函数式编程（中文） | 中文教材 | W1-W2 | 否 | 是 | [leanprover.cn/fp-lean-zh](https://www.leanprover.cn/fp-lean-zh/) · 2026-11 已核验 |
| 24 | Lean 形式化数学（中文） | 中文教材 | W4-W6 | **是** | 是 | [leanprover.cn/math-in-lean-zh](https://www.leanprover.cn/math-in-lean-zh/) · 2026-11 已核验 |
| 25 | tactics 中文手册 | 参考 | W4+ | 部分 | 是 | [leanprover.cn/mathlib4_help/tactics](https://www.leanprover.cn/mathlib4_help/tactics/) · 2026-11 已核验 |
| 26 | TPIL 中文翻译仓库 | 翻译源码 | 可选 | 否 | 是 | [github.com/subfish-zhou](https://github.com/subfish-zhou/theorem_proving_in_lean4_zh_CN) · 2026-11 已核验 |
| 27 | B 站 Lean 4 数学证明视频课 | 视频课程（B 站课堂） | 可选 | 部分 | **否**（B 站课堂付费，价格以页面为准） | [bilibili 课程页](https://www.bilibili.com/cheese/play/ep635305) · 2026-11 已核验（标题可见；课程内容质量请自行判断） |

> 视频课程说明：英文公开课可检索 Zulip 归档与各课程主页；本表只收录已核验的页面。**未收录的链接不代表不存在，只是本文未核验**。

**习题集来源**：TPIL 各章习题、MIL 各章习题、NNG4 关卡、Mechanics of Proof 习题、leanlings（70 题）、Logical Verification 2026 的 exercises。

---

## 4. 两条路线：工程师速成 / 数学背景

### 路线 A：工程师速成（4 周，约 40h）

适合：有编程经验、目标是「能读懂论文/评测里的 Lean 证明，能给程序写简单规格」。

| 周 | 内容 | 跳过 |
| --- | --- | --- |
| 1 | 工具链 + FPL 1-3 章 + leanlings | 数学教材 |
| 2 | TPIL 1-3 章 + NNG4（加速通关）+ 命题逻辑 | 分析/代数内容 |
| 3 | 归纳与列表引理 + 程序性质（`sum_append` 等） | 复杂数学形式化 |
| 4 | 核心 tactic（decide/simp/omega）+ 一个小项目 | MIL 大部头 |

特点：直接冲着「程序正确性证明」去，Mathlib 只学 `omega-adjacent` 必需部分；第 4 周即可完成 10 条定理的小项目。

### 路线 B：数学背景（6-8 周，约 60-80h）

适合：数学/物理背景，目标是形式化数学命题或参与 Mathlib。

| 阶段 | 内容 | 重点材料 |
| --- | --- | --- |
| 1 | NNG4 通关（自然数运算） | NNG4 |
| 2 | TPIL 1-4 章（语法与逻辑） | TPIL |
| 3 | MIL 第 1-4 章（需 Mathlib） | MIL / 中文 MIL |
| 4 | Mechanics of Proof / Formalising Mathematics | 对应课程主页 |
| 5 | 选一个数学命题做小型形式化 | MIL 后续章节 + Mathlib 文档 |
| 6 | 参与社区（提问/贡献 Mathlib 文档） | Zulip、Mathlib4 仓库 |

特点：数学味更重，需要更多 Mathlib 依赖与检索能力；`linarith`/`norm_num`/`ring` 是主力 tactic。

---

## 5. 验收自测题（附思路）

> 只给思路，不给完整答案；能在不看答案的情况下写出证明即通过。

1. **加法结合律**：`∀ a b c : Nat, a + b + c = a + (b + c)`。
   思路：两种方式各写一遍——`omega` 一行；或 `induction c` + `simp`。体会「自动 vs 手写」。
2. **列表长度**：`∀ xs : List Nat, xs.reverse.length = xs.length`。
   思路：对 `xs` 归纳；先想清楚 `reverse` 的定义是「cons + 递归」还是「尾递归」。
3. **命题逻辑**：`(P → Q) → (¬Q → ¬P)`。
   思路：`intro` 三次；`¬Q` 是 `Q → False`，用 `apply`/`exact` 组合。
4. **存在量词**：`∃ k : Nat, 2 * k = 10`。
   思路：`exact ⟨5, rfl⟩`（或 `⟨5, by decide⟩`）；注意 `⟨⟩` 是构造子语法糖。
5. **线性算术**：`∀ a b : Nat, a ≤ b → a ≤ b + 1`。
   思路：`omega`；再想如果不许用 `omega`，该用哪条库引理。
6. **`decide` 的边界**：为什么 `example (n : Nat) : n = n := by decide` 会报错？
   思路：`decide` 要求目标封闭（无自由变量）；有变量时目标不是可判定的封闭命题。
7. **`sorry` 审计**：把某定理用 `sorry` 完成，运行 `#print axioms`，解释输出；再开启 `-DwarningAsError=true` 观察退出码变化。
   思路：`sorryAx` 是公理；编译默认仍成功，只是 warning。
8. **程序性质**：证明 `reverse (reverse xs) = xs`。
   思路：直接归纳会卡在 `reverse (xs ++ [x])`；先证辅助引理 `reverse_append`。
9. **审计通过**：给你一份 5 条定理的文件，如何判断它「真的证明了」？
   思路：编译 + warning 审计 + `#print axioms` + statement 比对（见 §7）。
10. **版本意识**：为什么 `lake new` 会生成 `lean-toolchain`？
    思路：Lean 4 迭代快；固定版本保证项目与 Mathlib 兼容、结果可复现。

---

## 6. Mathlib 下载、体积与国内网络方案

**哪些资源依赖 Mathlib**（见 §3 表格「需 Mathlib」列）：Mathematics in Lean、Mechanics of Proof、Formalising Mathematics、MIL 中文版、Mathlib4 文档（API 检索本身不依赖，但示例依赖）、以及任何使用 `linarith`/`norm_num`/`ring`/`aesop` 的练习。

**成本特征（定性描述，不编造具体数字）**
- Mathlib 是超大仓库：源码 + 编译缓存（`.olean`）体积可观，首次获取与「预编译缓存下载」都可能耗费数十分钟到数小时，取决于网络与机器；
- 官方工作流一般包含 `lake update`（拉取依赖源码）与 `lake exe cache get`（下载预编译缓存）——具体步骤与体积以 [MIL 安装说明](https://leanprover-community.github.io/mathematics_in_lean/) 和 [Mathlib4 仓库](https://github.com/leanprover-community/mathlib4) 的文档为准；
- 没有缓存时首次 `lake build` 会自行编译，可能非常慢，不建议在低配机器上全量编译。

**国内网络环境的替代方案（按推荐顺序）**
1. **先做无 Mathlib 的练习**：W1-W3 全部内容（FPL、TPIL 前 6 章、NNG4、leanlings）都不需要 Mathlib。把「必须 Mathlib」的内容推到 W4 之后。
2. **用在线环境**：[Lean Web](https://live.lean-lang.org/)（2026-11 已核验）可在线运行核心库代码；[NNG4](https://adam.math.hhu.de/#/g/leanprover-community/nng4) 完全浏览器内运行，适合零安装入门。
3. **只用核心库 tactic**：`decide`/`simp`/`omega` 已覆盖大量练习，`linarith`/`ring` 等可延后。
4. **网络层方案**：为 `lake` 配置 HTTP(S) 代理（环境变量 `HTTPS_PROXY` 等）；或使用可访问的镜像/缓存服务——**具体镜像地址本文未核验，不在此列出，请以社区文档为准**（标注：待核验）。
5. **elan/toolchain 下载慢**：可预先下载 toolchain 压缩包离线安装（elan 支持本地 toolchain 机制）；具体镜像 URL 待核验。

> 原则：**先跑通无依赖路径，再解决下载问题**；不要在第 1 周就被 Mathlib 卡住。

---

## 7. 如何用本仓库的评估脚本检验自己的证明

> 状态说明：`lean_eval/` 评估器已就绪（v0.1，Lean 4.35.0 实测，125 个测试通过）。本节命令均已在本仓库验证；完整设计见 [docs/04-eval-blueprint.md](04-eval-blueprint.md)，需求形式化见 [docs/08-formalization-pipeline.md](08-formalization-pipeline.md)。

**评估器的预期工作流（概念层）**
1. 接收待检 `.lean` 文件（以及原始题目的 statement）；
2. 在隔离的临时目录中调用 Lean 编译（`lean` 或 `lake env lean`），捕获 stdout 与退出码；
3. 解析诊断（`file:line:col: error/warning: message`）；
4. 审计 `sorry` / 公理（`#print axioms` 白/黑名单）；
5. 校验 statement 未被篡改；
6. 输出结构化结果（是否通过、证据、失败原因分类）。

**手工检查（理解原理用；自动评估器做的就是同一套检查）**：

```bash
# 1) 编译：必须 exit 0 且输出里没有 error:
lean MyProof.lean; echo "exit=$?"

# 2) 无 warning（把 sorry 等 warning 升级为 error）：必须 exit 0
lean -DwarningAsError=true MyProof.lean; echo "exit=$?"

# 3) 公理审计：把定理名换成你自己的
cat >> MyProof.lean <<'EOF'
#print axioms my_main_theorem
EOF
lean MyProof.lean | grep -E "sorryAx|native_decide" && echo "审计失败" || echo "审计通过"
```

**通过标准（与 §5 的机制对应）**
- 编译退出码 0，且无 error/warning；
- `#print axioms` 输出不含 `sorryAx`、不含 `_native.native_decide` 生成的公理；
- 定理语句与题目原文一致（未改题）；
- 记录 `lean-toolchain` 版本，保证可复现。

**用本仓库评估器一键检查**（在 lean4agent 仓库根目录执行）：

```bash
# 单文件检查：静态审计 + 真实 Lean 编译 + #print axioms 公理审计
python -m lean_eval check --file MyProof.lean --theorem-name my_main_theorem

# 批量评估：task（命题）+ trace（你的证明尝试轨迹）
python -m lean_eval run --tasks examples/tasks/lean_tasks.jsonl \
  --traces examples/traces/lean --out reports/my-check

# 只想秒级预检（不跑 Lean）
python -m lean_eval run --tasks my_tasks.jsonl --traces my_traces --mode static
```

报告会给出硬门禁判定、`#print axioms` 结果、失败原因分类与修复建议；通过后生成 `certificate.json`（含 Lean 版本与输入哈希）。详见 [README.md](../README.md) 与 [docs/04-eval-blueprint.md](04-eval-blueprint.md)。

---

## 8. 链接核验汇总

**核验方式**：2026-11-16 对每个 URL 发起 HTTP 请求，确认返回 200 且页面标题与资源匹配。所有表中链接均已核验；唯一「内容质量未评估」的是 B 站付费视频课（页面存在、标题明确，但课程质量需自行判断）。

**未核验 / 待核验项（如实标注）**
- 国内可用的 elan/Mathlib 镜像地址：**待核验**（本文未列具体 URL）；
- 英文视频课程的具体播放列表/YouTube 链接：**未核验**（本机网络无法访问部分视频站点）；
- Mathlib 具体体积与下载耗时：未给出数字，以官方文档为准。

---

> 建议阅读顺序：[docs/01-lean4-primer.md](01-lean4-primer.md)（先跑通示例）→ 本文 W1-W6 → [docs/04-eval-blueprint.md](04-eval-blueprint.md)（用评估器验收）。
