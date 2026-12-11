/-!
# LeanEnv.Smoke

Lean 4 stable 工具链冒烟用例集（不引入 Mathlib）。

运行方式：

```
cd leanenv && lake env lean LeanEnv/Smoke.lean
```

预期：退出码 0；stdout 含各条 `#print axioms` 的结论与
`t7` 的 `declaration uses 'sorry'` 警告（stderr 为空）。
-/

namespace LeanEnv.Smoke

/-! ## 用例 1：by decide -/
theorem t1 : 1 + 1 = 2 := by decide
#print axioms t1

/-! ## 用例 2：直接引用核心定理 -/
theorem t2 (a b : Nat) : a + b = b + a := Nat.add_comm a b
#print axioms t2

/-! ## 用例 3：omega（Nat 线性算术） -/
theorem t3 (a b c : Nat) (h1 : a ≤ b) (h2 : b ≤ c) : a ≤ c := by omega
#print axioms t3

/-! ## 用例 4：蕴含消去（项风格证明） -/
theorem t4 (p q : Prop) (hp : p) (h : p → q) : q := h hp
#print axioms t4

/-! ## 用例 5：simp -/
theorem t5 (a b : Nat) : a + b - b = a := by simp
#print axioms t5

/-! ## 用例 6：依赖 Classical.choice / propext / Quot.sound -/
theorem t6 (p : Prop) : p ∨ ¬p := Classical.em p
#print axioms t6

/-! ## 用例 7：带 sorry 的“定理”（应出现 sorryAx） -/
theorem t7 : 1 + 1 = 3 := by sorry
#print axioms t7

/-! ## 用例 8：native_decide（依赖编译器可信扩展） -/
theorem t8 : 2 + 2 = 4 := by native_decide
#print axioms t8

/-! ## 用例 9：无公理依赖定理 -/
theorem t9 (n : Nat) : n + 0 = n := Nat.add_zero n
#print axioms t9

end LeanEnv.Smoke
