import Init
import TaskLib.Core.Provenance
import TaskLib.Core.GuardedFSM
import TaskLib.Algebra.Conservation

/-!
# Domain/Sales.lean — 销售对比的 T3 金标准 + TaskLib 实例化（v0.2）

保留既有 KeyAmount / SalesSpec / conservation / zero_base 符号，向后兼容
verify_run.py 与 proof.py；新增 SalesState/SalesAction 对 TaskLib 的实例化：
* GuardedFSM：非负余额 invariant + guard + auditSnapshots；
* Conservable：balance 守恒，直接导出多步 sales_trace_conserves。
-/

namespace Sales

structure KeyAmount where
  key : String
  cur : Int
  prev : Int
deriving Repr, DecidableEq

def SalesSpec (xs : List KeyAmount) (out : List Int) : Prop :=
  out = xs.map (fun x => x.cur - x.prev)

def model (xs : List KeyAmount) : List Int :=
  xs.map (fun x => x.cur - x.prev)

theorem model_satisfies_spec (xs : List KeyAmount) : SalesSpec xs (model xs) := rfl

theorem spec_satisfiable : ∃ xs out, SalesSpec xs out :=
  ⟨[], [], rfl⟩

def deltas (xs : List KeyAmount) : List Int := model xs
def sumCur (xs : List KeyAmount) : Int := (xs.map (fun x => x.cur)).sum
def sumPrev (xs : List KeyAmount) : Int := (xs.map (fun x => x.prev)).sum
def sumDelta (xs : List KeyAmount) : Int := (deltas xs).sum

theorem conservation (xs : List KeyAmount) :
    sumDelta xs = sumCur xs - sumPrev xs := by
  induction xs with
  | nil => simp [sumDelta, sumCur, sumPrev, deltas, model]
  | cons x rest ih =>
      simp only [sumDelta, sumCur, sumPrev, deltas, model, List.map_cons, List.sum_cons] at *
      rw [ih]
      omega

/-- A previously unseen zero row changes coverage without changing any total. -/
theorem totals_do_not_determine_coverage (xs : List KeyAmount) (k : String)
    (fresh : k ∉ xs.map KeyAmount.key) :
    let ys := (⟨k, 0, 0⟩ : KeyAmount) :: xs
    sumCur ys = sumCur xs ∧ sumPrev ys = sumPrev xs ∧ sumDelta ys = sumDelta xs ∧
      k ∈ ys.map KeyAmount.key ∧ k ∉ xs.map KeyAmount.key := by
  simp [sumCur, sumPrev, sumDelta, deltas, model, fresh]

def growth (prev cur : Int) : Option (Int × Int) :=
  if prev = 0 then none else some (cur - prev, prev)

theorem zero_base {prev cur : Int} (h : prev = 0) : growth prev cur = none := by
  simp [growth, h]

theorem zero_base_key (x : KeyAmount) (h : x.prev = 0) : growth x.prev x.cur = none :=
  zero_base h

theorem growth_defined {prev cur : Int} (h : prev ≠ 0) :
    ∃ num den, growth prev cur = some (num, den) := by
  refine ⟨cur - prev, prev, ?_⟩
  simp [growth, h]

theorem model_length (xs : List KeyAmount) : (model xs).length = xs.length := by
  simp [model]

example : growth 0 5000 = none := zero_base rfl
example : growth 150000 160000 = some (10000, 150000) := by decide

/-! ## TaskLib 实例化：受控销售状态机 -/

open TaskLib.Core

structure SalesState where
  balance : Int
  version : Nat
deriving Repr, DecidableEq

inductive SalesAction where
  | adjust (delta : Int)
  | approve (actor : String)
  | submit (actor : String)
deriving Repr, DecidableEq

def salesInvariant (s : SalesState) : Prop := 0 ≤ s.balance

instance : DecidablePred salesInvariant := fun s => by
  unfold salesInvariant
  infer_instance

def salesGuard : SalesState → SalesAction → ActorCtx → Except BizError Unit
  | s, .adjust d, _ =>
      if 0 ≤ s.balance + d then .ok () else .error (.guardRejected "negative balance")
  | _, .approve actor, _ =>
      if actor ≠ "" then .ok () else .error .missingPermission
  | _, .submit actor, _ =>
      if actor ≠ "" then .ok () else .error .missingPermission

def salesApply : SalesState → SalesAction → SalesState
  | s, .adjust d => { balance := s.balance + d, version := s.version + 1 }
  | s, .approve _ => { balance := s.balance, version := s.version + 1 }
  | s, .submit _ => { balance := s.balance, version := s.version + 1 }

@[instance_reducible] def salesFSM : GuardedFSM SalesState SalesAction where
  guard := salesGuard
  apply := salesApply
  invariant := salesInvariant
  decInv := inferInstance

theorem sales_invariant_preserved : InvariantPreserved salesFSM := by
  intro s a ctx s' hstep hinv
  have hs' : s' = salesApply s a := step_ok_apply salesFSM hstep
  subst hs'
  cases a with
  | adjust d =>
      by_cases h : 0 ≤ s.balance + d
      · change 0 ≤ (salesApply s (SalesAction.adjust d)).balance
        simp [salesApply]
        omega
      · exfalso
        change (match salesGuard s (SalesAction.adjust d) ctx with
          | Except.error e => Except.error e
          | Except.ok _ => Except.ok (salesApply s (SalesAction.adjust d)))
          = Except.ok (salesApply s (SalesAction.adjust d)) at hstep
        simp [salesGuard, h] at hstep
  | approve actor =>
      by_cases h : actor ≠ ""
      · change 0 ≤ (salesApply s (SalesAction.approve actor)).balance
        simp [salesApply]
        change 0 ≤ s.balance at hinv
        exact hinv
      · exfalso
        change (match salesGuard s (SalesAction.approve actor) ctx with
          | Except.error e => Except.error e
          | Except.ok _ => Except.ok (salesApply s (SalesAction.approve actor)))
          = Except.ok (salesApply s (SalesAction.approve actor)) at hstep
        simp [salesGuard, h] at hstep
  | submit actor =>
      by_cases h : actor ≠ ""
      · change 0 ≤ (salesApply s (SalesAction.submit actor)).balance
        simp [salesApply]
        change 0 ≤ s.balance at hinv
        exact hinv
      · exfalso
        change (match salesGuard s (SalesAction.submit actor) ctx with
          | Except.error e => Except.error e
          | Except.ok _ => Except.ok (salesApply s (SalesAction.submit actor)))
          = Except.ok (salesApply s (SalesAction.submit actor)) at hstep
        simp [salesGuard, h] at hstep

def salesDelta : SalesAction → Int
  | .adjust d => d
  | .approve _ => 0
  | .submit _ => 0

@[instance_reducible] def salesConservable : Conservable SalesState SalesAction where
  measure := fun s => s.balance
  delta := salesDelta
  step := salesApply
  step_conserves := by
    intro s a
    cases a <;> simp [salesApply, salesDelta] <;> omega

theorem sales_step_conserves (s : SalesState) (a : SalesAction) :
    salesConservable.measure (salesConservable.step s a)
      = salesConservable.measure s + salesConservable.delta a :=
  salesConservable.step_conserves s a

/-- 多步守恒：直接调用 TaskLib.Algebra.trace_conserves。 -/
theorem sales_trace_conserves (s : SalesState) (actions : List SalesAction) :
    salesConservable.measure (runActions salesConservable s actions)
      = salesConservable.measure s + (actions.map salesConservable.delta).sum :=
  trace_conserves salesConservable s actions

/-- L2 历史快照实证探针。 -/
def auditSalesSnapshots (states : List SalesState) : List SalesState :=
  auditSnapshots salesFSM states

/-- TaskLib Provenance 实例：销售数据的可信源元数据。 -/
def salesSourceMeta : TaskLib.Core.SourceMeta :=
  { sourceUri := "sot://sales/2026", authorityRank := 2, owner := "finance" }

def salesSourceRank : Nat := salesSourceMeta.authorityRank

end Sales
