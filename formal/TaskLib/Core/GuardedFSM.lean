import Init

/-!
# TaskLib.Core.GuardedFSM
受控状态机：guard/apply/invariant + DecidablePred 实证探针。
-/

namespace TaskLib.Core

structure ActorCtx where
  actor : String
  roles : List String
deriving Repr, DecidableEq

inductive BizError where
  | guardRejected (reason : String)
  | missingPermission
  | invalidAction
deriving Repr, DecidableEq

class GuardedFSM (State Action : Type) where
  guard : State → Action → ActorCtx → Except BizError Unit
  apply : State → Action → State
  invariant : State → Prop
  decInv : DecidablePred invariant

attribute [instance_reducible, instance] GuardedFSM.decInv

/-- 统一生产运行时状态转移入口。 -/
def step {State Action : Type} (fsm : GuardedFSM State Action)
    (s : State) (a : Action) (ctx : ActorCtx) : Except BizError State :=
  match fsm.guard s a ctx with
  | .error e => .error e
  | .ok _ => .ok (fsm.apply s a)

/-- T3 证明义务：guard 通过后的状态转移保持 invariant。 -/
def InvariantPreserved {State Action : Type} (fsm : GuardedFSM State Action) : Prop :=
  ∀ (s : State) (a : Action) (ctx : ActorCtx) (s' : State),
    step fsm s a ctx = .ok s' → fsm.invariant s → fsm.invariant s'

/-- T3 证明义务：每个状态至少有一个 guard 放行的动作（无死锁）。 -/
def NoDeadlock {State Action : Type} (fsm : GuardedFSM State Action) : Prop :=
  ∀ s : State, ∃ a : Action, ∃ ctx : ActorCtx, fsm.guard s a ctx = .ok ()

/-- L2 历史数据实证探针：筛出违反不变量的快照。 -/
def auditSnapshots {State Action : Type} (fsm : GuardedFSM State Action)
    (states : List State) : List State :=
  let _ : DecidablePred fsm.invariant := fsm.decInv
  states.filter (fun s => !decide (fsm.invariant s))

theorem step_ok_apply {State Action : Type} (fsm : GuardedFSM State Action)
    {s : State} {a : Action} {ctx : ActorCtx} {s' : State}
    (h : step fsm s a ctx = .ok s') : s' = fsm.apply s a := by
  simp [step] at h
  split at h
  · cases h
  · injection h with h'
    exact h'.symm

theorem auditSnapshots_sound {State Action : Type} (fsm : GuardedFSM State Action)
    (states : List State) (s : State) (h : s ∈ auditSnapshots fsm states) :
    ¬ fsm.invariant s := by
  simp [auditSnapshots] at h
  let _ : DecidablePred fsm.invariant := fsm.decInv
  have hbad : decide (fsm.invariant s) = false := by
    simpa using h.2
  exact of_decide_eq_false hbad

end TaskLib.Core
