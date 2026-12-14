import Init

/-!
# Verdict Core v2（MVP）
T0–T3 保证等级 + 回执判定。仅依赖 Init。
对应用于 Python 参考实现 lean_eval/fde/verdict.py。
-/

inductive Verdict where
  | pass | fail | error | unknown
deriving DecidableEq, Repr

/-- An empty requirement list cannot pass. Any confirmed failure dominates. -/
def aggregateVerdicts (vs : List Verdict) : Verdict :=
  if vs.isEmpty then .unknown
  else if .fail ∈ vs then .fail
  else if .error ∈ vs then .error
  else if .unknown ∈ vs then .unknown
  else .pass

theorem pass_requires_nonempty {vs : List Verdict} (h : aggregateVerdicts vs = .pass) :
    vs ≠ [] := by
  intro eq
  simp [eq, aggregateVerdicts] at h

theorem any_failure_blocks {vs : List Verdict} (h : .fail ∈ vs) :
    aggregateVerdicts vs = .fail := by
  cases vs <;> simp_all [aggregateVerdicts]

inductive Tier where
  | t0 | t1 | t2 | t3
deriving DecidableEq, Repr

def Tier.rank : Tier → Nat
  | .t0 => 0 | .t1 => 1 | .t2 => 2 | .t3 => 3

structure Receipt where
  verdict : Verdict
  tier : Tier
  contractHash : String
deriving Repr

structure Req where
  id : Nat
  minTier : Tier

/-- 缺失回执 / 哈希不符 / PASS 等级不足 → unknown；FAIL/ERROR 按回执上报。 -/
def judge (h : String) (r : Req) : Option Receipt → Verdict
  | none => .unknown
  | some x =>
    if x.contractHash ≠ h then .unknown
    else if x.verdict = .pass ∧ x.tier.rank < r.minTier.rank then .unknown
    else x.verdict

theorem stale_receipt_blocks {h : String} {r : Req} {x : Receipt}
    (hmis : x.contractHash ≠ h) : judge h r (some x) = .unknown := by
  simp [judge, hmis]

theorem low_tier_pass_blocks {h : String} {r : Req} {x : Receipt}
    (hmatch : x.contractHash = h) (hpass : x.verdict = .pass)
    (hlow : x.tier.rank < r.minTier.rank) : judge h r (some x) = .unknown := by
  simp [judge, hmatch, hpass, hlow]

theorem pass_needs_tier {h : String} {r : Req} {x : Receipt}
    (hpass : judge h r (some x) = .pass) :
    x.contractHash = h ∧ x.tier.rank ≥ r.minTier.rank := by
  by_cases hmatch : x.contractHash = h
  · by_cases hlow : x.tier.rank < r.minTier.rank
    · cases hv : x.verdict
      all_goals simp [judge, hmatch, hv, hlow] at hpass
    · exact ⟨hmatch, Nat.le_of_not_gt hlow⟩
  · simp [judge, hmatch] at hpass

theorem fail_any_tier_dominates {h : String} {r : Req} {x : Receipt}
    (hmatch : x.contractHash = h) (hfail : x.verdict = .fail) :
    judge h r (some x) = .fail := by
  simp [judge, hmatch, hfail]
