import Init

namespace Delivery

/-- A receipt is a claim about one particular release. The caller must
    independently establish which executable and inputs produced the claim. -/
structure Receipt where
  caseId : String
  contractHash : String
  candidateHash : String
  verdict : String
deriving DecidableEq

def passing (contract candidate id : String) : Receipt :=
  ⟨id, contract, candidate, "pass"⟩

/-- Ordered equality excludes extra, reordered, repeated and stale receipts. -/
def accepts (contract candidate : String) (planned : List String) (receipts : List Receipt) : Bool :=
  !contract.trimAscii.isEmpty && !candidate.trimAscii.isEmpty &&
  !planned.isEmpty && decide planned.Nodup &&
  (planned.all fun id => !id.trimAscii.isEmpty) &&
  decide (receipts = planned.map (passing contract candidate))

variable {contract candidate id : String} {planned : List String} {receipts : List Receipt}

theorem exact_receipts (h : accepts contract candidate planned receipts = true) :
    receipts = planned.map (passing contract candidate) := by
  simp only [accepts, Bool.and_eq_true, decide_eq_true_eq] at h
  exact h.2

theorem plan_required (h : accepts contract candidate planned receipts = true) :
    planned ≠ [] ∧ planned.Nodup := by
  simp only [accepts, Bool.and_eq_true, decide_eq_true_eq] at h
  exact ⟨by intro e; simp [e] at h, h.1.1.2⟩

theorem every_case_passed (h : accepts contract candidate planned receipts = true)
    (requested : id ∈ planned) : passing contract candidate id ∈ receipts := by
  rw [exact_receipts h]
  exact List.mem_map_of_mem requested

theorem missing_receipt_blocks (requested : id ∈ planned)
    (missing : passing contract candidate id ∉ receipts) :
    accepts contract candidate planned receipts = false := by
  cases h : accepts contract candidate planned receipts with
  | false => rfl
  | true => exact (missing (every_case_passed h requested)).elim

#print axioms exact_receipts
#print axioms plan_required
#print axioms every_case_passed
#print axioms missing_receipt_blocks

end Delivery
