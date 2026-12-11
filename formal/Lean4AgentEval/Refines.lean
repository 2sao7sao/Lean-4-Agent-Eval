import Init

/-!
# Refines：合同强弱比较的 Lean 定义（MVP）
s₂ refines s₁ 表示 s₂ 允许的输出都被 s₁ 允许，即 s₂ 更强或相等。
合同变更分类 equivalent / strengthen / weaken / incomparable / unknown 的语义基础。
-/

def Refines {I O : Type} (s₂ s₁ : I → O → Prop) : Prop :=
  ∀ i o, s₂ i o → s₁ i o

theorem refines_refl {I O : Type} (s : I → O → Prop) : Refines s s := by
  intro i o h
  exact h

theorem refines_trans {I O : Type} {s₁ s₂ s₃ : I → O → Prop}
    (h₂₁ : Refines s₂ s₁) (h₃₂ : Refines s₃ s₂) : Refines s₃ s₁ := by
  intro i o h
  exact h₂₁ i o (h₃₂ i o h)

/-- 若 s₂ 强于 s₁，则任何满足 s₂ 的输出的错误集合不会变大。 -/
theorem strengthen_safe {I O : Type} {s₁ s₂ : I → O → Prop}
    (h : Refines s₂ s₁) {i : I} {o : O} (ho : s₂ i o) : s₁ i o :=
  h i o ho
