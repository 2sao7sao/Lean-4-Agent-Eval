import Init

/-!
# TaskLib.Algebra.Conservation
守恒 / 单调 / 职责分离的通用抽象与 T3 定理。
-/

namespace TaskLib.Core

class Conservable (State Action : Type) where
  measure : State → Int
  delta : Action → Int
  step : State → Action → State
  step_conserves : ∀ (s : State) (a : Action),
    measure (step s a) = measure s + delta a

def runActions {State Action : Type} (C : Conservable State Action) :
    State → List Action → State
  | s, [] => s
  | s, a :: rest => runActions C (C.step s a) rest

/-- 任意多步的总变化量 = 各步 delta 之和。 -/
theorem trace_conserves {State Action : Type} (C : Conservable State Action)
    (s : State) (actions : List Action) :
    C.measure (runActions C s actions) = C.measure s + (actions.map C.delta).sum := by
  induction actions generalizing s with
  | nil => simp [runActions]
  | cons a rest ih =>
      simp only [runActions, List.map_cons, List.sum_cons]
      rw [ih (C.step s a), C.step_conserves s a]
      omega

class MonotonicTransition (State Action : Type) where
  measure : State → Int
  step : State → Action → State
  step_monotonic : ∀ (s : State) (a : Action), measure s ≤ measure (step s a)

def runMono {State Action : Type} (M : MonotonicTransition State Action) :
    State → List Action → State
  | s, [] => s
  | s, a :: rest => runMono M (M.step s a) rest

theorem trace_monotonic {State Action : Type} (M : MonotonicTransition State Action)
    (s : State) (actions : List Action) :
    M.measure s ≤ M.measure (runMono M s actions) := by
  induction actions generalizing s with
  | nil => simp [runMono]
  | cons a rest ih =>
      simp only [runMono]
      have h1 := M.step_monotonic s a
      have h2 := ih (M.step s a)
      omega

structure Approval where
  approver : String
  submitter : String
deriving Repr, DecidableEq

def SoDEnforced (a : Approval) : Prop := a.approver ≠ a.submitter

theorem sod_blocks_self_approval (a : Approval) (h : a.approver = a.submitter) :
    ¬ SoDEnforced a := by
  intro hsod
  exact hsod h

end TaskLib.Core
