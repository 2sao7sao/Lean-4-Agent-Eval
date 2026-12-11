# Lean 4 形式化验证入门（面向工程师）

> **读者画像**：有 Python / JavaScript 经验、没有 Lean 或任何定理证明器经验。
> **目标**：读完能读懂基础 Lean 4 证明、能给简单命题写证明，并理解「编译器凭什么判定证明成立」。
>
> **版本基准**：本文示例在 **Lean 4.35.0**（2026-10-12 发布，commit `eb6cafb`）、**Lake 5.0.0**、**elan 4.2.4**、macOS arm64 上于 2026-11-16 逐一编译通过；示例只用 Lean 核心库，不依赖 Mathlib。
> 外链均于 2026-11 用 HTTP 请求核验为 200（核验汇总见 [docs/02](02-learning-path.md) §8）。

## 目录

1. [安装与工具链](#1-安装与工具链) · 2. [心智模型：命题即类型](#2-心智模型命题即类型) · 3. [语法与 tactic 速查表](#3-语法与-tactic-速查表) · 4. [可运行示例](#4-可运行示例8-个) · 5. [关键概念：sorry、公理审计与 kernel](#5-关键概念sorry公理审计与-kernel) · 6. [常见坑](#6-常见坑) · 7. [下一步](#7-下一步)

---

## 1. 安装与工具链

| 工具 | 作用 | 类比 |
| --- | --- | --- |
| **elan** | Lean 版本管理器（按 `lean-toolchain` 自动切换版本） | `nvm` / `rustup` / `pyenv` |
| **lake** | 官方构建工具 + 包管理器 | `cargo` / `npm` / `poetry` |
| **VS Code Lean 4 扩展** | 编辑 + 实时证明状态（Infoview） | 语言服务器 |

### 1.1 安装 elan（macOS / Linux）

```bash
curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | sh -s -- -y
source "$HOME/.elan/env"   # 或重开终端
lean --version && lake --version
```

本机实测输出（2026-11-16）：

```text
Lean (version 4.35.0, arm64-apple-darwin24.6.0, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
Lake version 5.0.0-src+eb6cafb (Lean version 4.35.0)
elan 4.2.4 (227caca13 2026-08-25)
```

Windows 使用官方 `elan-init.ps1`；安装说明见 [lean-lang.org/install](https://lean-lang.org/install/)（2026-11 已核验）。

### 1.2 VS Code 扩展

安装 [Lean 4 扩展（leanprover.lean4）](https://marketplace.visualstudio.com/items?itemName=leanprover.lean4)（2026-11 已核验）。打开含 `lean-toolchain` 的目录时扩展会经 elan 拉取对应版本，并在 Infoview 实时显示目标（goal）与错误——**这是学习 Lean 最重要的反馈回路**：光标停在 tactic 上即可看到当前目标状态。

### 1.3 创建第一个项目

```bash
lake new hello     # 默认 std 模板（库 + 可执行文件）
cd hello && lake build
```

本机实测：首次构建 8 个 job，全部成功，退出码 0。生成文件：`lean-toolchain`（固定为 `leanprover/lean4:v4.35.0`）、`lakefile.toml`（库/可执行文件/依赖声明）、`Hello/Basic.lean`、`Main.lean`。

`lake new` 模板（`lake new --help` 实测）：`std`（默认）、`exe`、`lib`、`math-lax`、`math`；后两者引入 Mathlib 依赖（成本见 [docs/02](02-learning-path.md)）。加 `.lean` 后缀可生成 `lakefile.lean`。

### 1.4 编译单文件与 `#eval`

```bash
lean Test.lean           # 无依赖单文件：只能 import 核心库
lake env lean Test.lean  # 项目内：可 import 项目依赖（如 Mathlib）
```

```lean
#eval 1 + 1                                 -- 2
#eval List.map (fun x => x * 2) [1, 2, 3]   -- [2, 4, 6]
#check Nat.add_comm                          -- Nat.add_comm (n m : Nat) : n + m = m + n
```

`#eval` 是**编译期求值**，用于快速试验；它不检查命题——命题是否成立由类型检查决定。

---

## 2. 心智模型：命题即类型

### 2.1 Curry–Howard 对应

Lean 里**没有独立的"证明对象"**：命题是类型，证明是该类型的项（term），编译器就是类型检查器。

| 逻辑 | 类型论 | Lean 写法 |
| --- | --- | --- |
| 命题 `P` | 类型 `P : Prop` | `(P : Prop)` |
| `P` 的证明 | 项 `h : P` | `(h : P)` |
| `P → Q` | 函数类型 | `P → Q` |
| `P ∧ Q` | 积类型 | `⟨hp, hq⟩`（`And.intro`） |
| `P ∨ Q` | 和类型 | `Or.inl hp` / `Or.inr hq` |
| `¬P` | `P → False` | `Not P` |
| `True` / `False` | 单元类型 / 空类型 | `True.intro` / `False.elim` |
| `∀ x, P x` / `∃ x, P x` | 依赖函数 / 依赖对 | `∀ x, P x` / `Exists` |

一句话：**"证明通过编译" = "存在一个类型正确的项"**。这比测试强的地方在于覆盖所有输入，而不是抽样。

### 2.2 `Prop`、`Type`、`Sort`

```lean
#check Prop    -- Prop : Type
#check Type    -- Type : Type 1
#check Sort 1  -- Type : Type 1
```

`Sort 0 = Prop`，`Sort 1 = Type`，`Sort (n+1) = Type n`：这是避免 `Type : Type` 悖论的宇宙层级。计算相关的类型（`Nat`、`List`、`Bool`）住在 `Type`，命题住在 `Prop`。`Prop` 是 proof-irrelevant（证明无关）——同一命题的任意两个证明被视作相等，`example (P : Prop) (h1 h2 : P) : h1 = h2 := rfl` 可直接通过（实测）。

### 2.3 依赖类型与隐式参数

类型可以依赖值：

```lean
-- Fin n 表示「小于 n 的自然数」，其界来自类型参数 n
example (n : Nat) (i : Fin n) : i.val < n := i.isLt
```

隐式参数用花括号，类型类实例用方括号；显式查看全部参数用 `@`：

```lean
#check @List.map
-- @List.map : {α : Type u_1} → {β : Type u_2} → (α → β) → List α → List β
```

### 2.4 程序员映射表

| Lean 概念 | Python / JS 类比 |
| --- | --- |
| `def f (x : Nat) : Nat := ...` | 普通函数定义 |
| `theorem t : P := by ...` | 编译期强制检查的断言（比 TS / mypy 严格得多） |
| `inductive T where ...` | 代数数据类型（Rust enum / TS 可辨识联合） |
| `structure S where x : Nat` | dataclass / record |
| `match x with ...` / `Option α` | 模式匹配 / `Optional` |
| `by decide` | 让编译器对可判定命题穷举/计算 |
| `sorry` | `throw new Error("TODO")`——但它**不会**让编译失败（见 §5） |
| `#eval` | REPL 求值 |

### 2.5 term 模式 vs tactic 模式

同一证明的两种写法，编译产物完全一样（都是 proof term）：

```lean
-- term 模式：直接写项
example (P Q R : Prop) (h1 : P → Q) (h2 : Q → R) (hp : P) : R :=
  h2 (h1 hp)

-- tactic 模式：用 by 进入目标状态，逐步变换
example (P Q R : Prop) (h1 : P → Q) (h2 : Q → R) (hp : P) : R := by
  apply h2
  apply h1
  exact hp
```

建议：**先用 tactic 写通，再用 `#print 定理名` 观察它生成的项**——这是理解 Curry–Howard 最快的路径。两种模式可混用（`have h : ... := by ...`）。

---

## 3. 语法与 tactic 速查表

### 3.1 声明关键字

| 关键字 | 用途 | 示例 |
| --- | --- | --- |
| `theorem` / `lemma` | 证明命题（同义） | `theorem t (n : Nat) : n + 0 = n := rfl` |
| `example` | 匿名证明，不生成名字 | `example : 1 + 1 = 2 := by decide` |
| `def` | 定义函数/值 | `def double (n : Nat) : Nat := 2 * n` |
| `inductive` | 定义归纳类型 | `inductive Color where`，构造子 `red`/`green`/`blue` |
| `structure` | 定义记录类型 | `structure Point where x : Int; y : Int` |
| `by` / `where` | 进入 tactic 模式 / 递归定义 | `:= by simp` / 各分支写 `\| 0 => 0` |
| `namespace` / `open` | 命名空间 | `namespace Demo ... end Demo` |

### 3.2 tactic 速查（★ 核心库即可用；☆ 需 Mathlib）

| tactic | 作用 | 依赖 |
| --- | --- | --- |
| `exact e` / `apply h` / `intro h` | 用项关闭目标 / 反向应用引理 / 引入前提 | ★ |
| `rw [h]` / `rw [← h]` | 用等式重写目标或假设 | ★ |
| `simp` / `simp [h]` / `simp only [h]` | 用 simp 集化简（可指定引理） | ★ |
| `decide` | 对可判定、封闭的命题做计算/穷举 | ★ |
| `omega` | 线性整数/自然数算术（Presburger） | ★ |
| `cases x` / `induction xs with` | 分情况/解构 / 归纳法 | ★ |
| `have h : P := ...` / `calc` / `rfl` | 中间引理 / 等式链 / 定义相等 | ★ |
| `linarith` / `norm_num` / `ring` | 线性算术 / 数值规范化 / 环等式规范化 | ☆ Mathlib |
| `aesop` / `field_simp` / `polyrith` | 自动搜索 / 分式化简 / 多项式算术 | ☆ Mathlib（Aesop 为独立包） |

> 实测：无 Lake 依赖时 `import Aesop`、`import Mathlib` 都报 `unknown module prefix`。学习前期**只用 ★ 组即可**（`decide`/`omega`/`simp` 覆盖大量练习），Mathlib 留到中后期。

---

## 4. 可运行示例（8 个）

将代码存成 `.lean` 文件，用 `lean 文件名` 运行；以下均为 2026-11-16 在 Lean 4.35.0 实测通过。

### 示例 1：`by decide` —— 1 + 1 = 2

```lean
-- 01_decide.lean
example : 1 + 1 = 2 := by decide
example : 17 % 5 = 2 := by decide
#eval 1 + 1   -- 2
```

`decide` 要求命题**可判定且封闭**；用自由变量会失败，如 `example (n : Nat) : n = n := by decide` 报 `Expected type must not contain free variables`。

### 示例 2：引用库引理 —— 加法交换律

```lean
-- 02_add_comm.lean
example (a b : Nat) : a + b = b + a := Nat.add_comm a b
```

写证明前先想「库里是不是已经有了」：`#check Nat.add_comm` 可看签名。

### 示例 3：列表归纳 —— `map` 与 `append` 的长度

```lean
-- 03_list.lean
theorem map_length (f : Nat → Nat) (xs : List Nat) :
    (xs.map f).length = xs.length := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp [ih]

theorem length_append (xs ys : List Nat) :
    (xs ++ ys).length = xs.length + ys.length := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    simp [ih]
    omega
```

> **教学要点（来自真实踩坑）**：`nil` 分支不能写 `rfl`——`([] ++ ys).length` 与 `[].length + ys.length` 不是定义相等（`0 + n` 对变量 `n` 不会自动归约）。`cons` 分支 `simp [ih]` 后剩余目标形如 `xs.length + ys.length + 1 = xs.length + 1 + ys.length`，需交换律，用 `omega` 收尾。

### 示例 4：`omega` —— 线性算术

```lean
-- 04_omega.lean
example (a b : Nat) (h : a + 2 ≤ b) : a < b := by omega
example (x : Int) (h : x > 3) : x + 1 > 4 := by omega
example (n : Nat) : 2 * n = n + n := by omega
```

`omega` 只处理线性算术；非线性目标（如 `a * b = b * a`）会报 `omega could not prove the goal` 并给出疑似反例。其证明可能依赖 `propext`、`Quot.sound`（实测），属 Lean 基础公理。

### 示例 5：命题逻辑三段论

```lean
-- 05_logic.lean
example (P Q R : Prop) (h1 : P → Q) (h2 : Q → R) (hp : P) : R :=
  h2 (h1 hp)

example (P Q R : Prop) (h1 : P → Q) (h2 : Q → R) (hp : P) : R := by
  apply h2
  apply h1
  exact hp

example (P Q : Prop) (hp : P) (hq : Q) : P ∧ Q := ⟨hp, hq⟩
example (P Q : Prop) (h : P ∧ Q) : Q := h.2
```

### 示例 6：函数性质 + `structure` + `calc`

```lean
-- 06_def_structure.lean
def double (n : Nat) : Nat := 2 * n
theorem double_eq (n : Nat) : double n = n + n := by
  simp [double]   -- 展开定义
  omega

structure Point where
  x : Int
  y : Int
def origin : Point := ⟨0, 0⟩
example : origin.x = 0 := rfl

example (a b c : Nat) (h1 : a = b) (h2 : b = c) : a = c := by
  calc a = b := h1
    _ = c := h2
```

### 示例 7：程序性质 —— `sum` 与 `append` 同态

```lean
-- 07_program_property.lean
def sum : List Nat → Nat
  | [] => 0
  | x :: xs => x + sum xs

theorem sum_append (xs ys : List Nat) :
    sum (xs ++ ys) = sum xs + sum ys := by
  induction xs with
  | nil => simp [sum]
  | cons x xs ih => simp [sum, ih, Nat.add_assoc]
```

这是**程序验证的雏形**：为纯函数写规格（spec），再证明它对所有输入成立。`simp [sum, ...]` 中的 `sum` 表示展开定义。

### 示例 8：公理审计 —— `#print axioms`

```lean
-- 08_axioms.lean
theorem t1 : 1 + 1 = 2 := by decide
#print axioms t1
theorem t2 (P : Prop) : P ∨ ¬P := Classical.em P
#print axioms t2
theorem t3 : 1 + 1 = 2 := by native_decide
#print axioms t3
theorem t4 : 1 + 1 = 3 := by sorry
#print axioms t4
theorem t5 (a b : Nat) : a + b = b + a := Nat.add_comm a b
#print axioms t5
```

本机实测输出（Lean 4.35.0，退出码 0）：

```text
't1' does not depend on any axioms
't2' depends on axioms: [propext, Classical.choice, Quot.sound]
't3' depends on axioms: [t3._native.native_decide.ax_1_1]
08_axioms.lean:11:8: warning: declaration uses `sorry`
't4' depends on axioms: [sorryAx]
't5' does not depend on any axioms
```

---

## 5. 关键概念：sorry、公理审计与 kernel

### 5.1 `sorry` 与 `sorryAx`

`sorry` 为任意目标插入占位项，并依赖公理 `sorryAx`。**危险之处：Lean 默认只给 warning，编译仍成功（退出码 0）。**

```bash
$ lean sorry_case.lean; echo "[exit=$?]"
sorry_case.lean:2:8: warning: declaration uses `sorry`
[exit=0]
$ lean -DwarningAsError=true sorry_case.lean; echo "[exit=$?]"
sorry_case.lean:2:8: error: declaration uses `sorry`
[exit=1]
```

因此「编译通过」**不等于**「证明完成」，必须额外审计 `sorryAx`，或开启 warning-as-error。

### 5.2 公理审计 `#print axioms`

`#print axioms <名字>` 输出该定理依赖的全部公理。实测分类：

| 证明方式 | 输出 | 解读 |
| --- | --- | --- |
| `decide` / `rfl` / 核心引理 | `does not depend on any axioms` | 最干净 |
| 逻辑推理（含 `omega`） | `[propext, Quot.sound]` | Lean 基础逻辑公理 |
| `Classical.em` / `Classical.choice` | `[propext, Classical.choice, Quot.sound]` | 非构造性，经典数学必需 |
| `native_decide` | `[t3._native.native_decide.ax_1_1]` | **额外信任**（名字随声明/版本变化） |
| `sorry` | `[sorryAx]` | **证明未完成** |

评估规则可据此设计：**白名单** `propext`/`Quot.sound`/`Classical.choice`（或按任务决定是否允许 `Classical.choice`），**黑名单** `sorryAx` 与 native_decide 生成的公理。

### 5.3 kernel 可信性与 `native_decide`

Lean 的信任链很短：**kernel（C++ 实现）逐行重检证明项** → 少量公理 → 编译器。只要 kernel 接受，定理就在其逻辑体系内成立。注意：

- 工具链自带 `leanchecker`（见 `~/.elan/bin`），可独立复核编译产物；不要信任未经审计的 `.olean`，对第三方证明应重新编译并审计公理。`#print axioms` 只是元信息，真正兜底的是 kernel，两者都要看。
- `native_decide` 把命题编译成可执行代码再运行，**绕过 kernel 的逐项检查**，因此引入「信任编译器 + 硬件」的额外假设（实测 `#print axioms` 会列出自动生成的公理）。高可信场景与自动化评估中建议默认禁止或至少标记。

### 5.4 编译退出码与诊断格式

实测（Lean 4.35.0）：

| 情形 | 退出码 | 诊断去向 |
| --- | --- | --- |
| 全部通过 | 0 | — |
| 语法/类型/tactic 错误 | 1 | **stdout**（stderr 为空） |
| 含 `sorry`（默认） | 0 | stdout 的 warning |
| 含 `sorry` + `-DwarningAsError=true` | 1 | stdout 的 error |

诊断格式为 `file:line:col: error: message`，部分错误带错误码，如 `error(lean.unknownIdentifier): Unknown identifier 'foo'`，可正则解析为 `(文件, 行, 列, 级别, 消息)`。

### 5.5 这些机制如何支撑自动化评估

一个最小但可靠的证明检查器应包含四层（每层对应上面某个机制）：①**编译**——隔离临时目录运行 `lean`/`lake env lean`，记录退出码与 stdout（别只看退出码）；②**sorry/warning 审计**——扫描 stdout 中的「declaration uses sorry」警告，或统一加 `-DwarningAsError=true`；③**公理审计**——对目标定理执行 `#print axioms`，按白/黑名单判定；④**statement 保护**——比对提交文件的命题与原始题干，防"改题作弊"。

这也是本仓库 `lean_eval/` 与 [docs/04-eval-blueprint.md](04-eval-blueprint.md) 的设计基础；本文只讲原理，具体命令以仓库 README 与评估文档为准。

---

## 6. 常见坑

| # | 坑 | 表现 / 对策 |
| --- | --- | --- |
| 1 | **隐式参数看不见** | 参数对不上时用 `#check @f` 查看全部显式+隐式参数 |
| 2 | **autoImplicit 自动绑定** | 默认开启：拼错的变量名会被当成隐式变量（实测：`theorem t (x : Nat) : x = y` 中 `y` 被自动绑定为 `Nat`），报错很怪。建议 `set_option autoImplicit false`，报错变成明确的 `Unknown identifier` |
| 3 | **类型转换不隐式** | `Nat`/`Int`/`Rat`/`Real` 不会自动转换；用 `(n : Int)`、`↑n`，先 `#check` 确认类型 |
| 4 | **`simp` 循环/爆炸** | 别往 simp 集加交换律（如 `Nat.add_comm`）会成环；用 `simp only [...]` 精确控制，或改用 `omega` |
| 5 | **`rfl` 不是万能相等** | `rfl` 只证定义相等；`0 + n = n` 对变量 `n` 不是 `rfl`（实测），需 `simp`/归纳 |
| 6 | **Mathlib 导入开销** | `import Mathlib` 需项目依赖与预编译缓存，首次准备耗时较长；学习前期用核心库即可 |
| 7 | **`set_option` 用法** | `set_option maxHeartbeats 1000000 in` 只作用于下一条声明；调大心跳是权宜，先怀疑证明策略 |
| 8 | **版本差异** | Lean 4 迭代快，tactic/语法会变；`lean-toolchain` 固定版本，Mathlib 与之绑定；本文基准 4.35.0 |
| 9 | **`sorry` 静默通过** | 见 §5.1；CI/评估务必开启 warning-as-error 或审计公理 |
| 10 | **命名空间** | 引理找不到时先 `open Nat`/`open List` 或写全名 `Nat.add_comm` |

---

## 7. 下一步

- 系统学习：[docs/02-learning-path.md](02-learning-path.md)（6 周路径、资源清单、自测题）。
- 主教材：[TPIL4](https://lean-lang.org/theorem_proving_in_lean4/) · [FPL](https://lean-lang.org/functional_programming_in_lean/)；在线练习：[NNG4](https://adam.math.hhu.de/#/g/leanprover-community/nng4)；中文：[Lean 中文文档](https://www.leanprover.cn)；社区：[Lean Zulip](https://leanprover.zulipchat.com/)（均 2026-11 已核验）。

> 版本事实：GitHub Releases API 显示 Lean 最新发布 **v4.35.0**（2026-10-12），与本机 elan 安装版本一致。