import Init

namespace DataContract

/-- Keys and fields come from unique, ordered JSON objects. Amounts are integers. -/
abbrev Row := List (String × Int)
abbrev Rows := List (String × Row)

structure Rule where
  target : String
  left : String
  add : Bool
  right : String

def holds (r : Rule) (row : Row) : Bool :=
  match row.lookup r.target, row.lookup r.left, row.lookup r.right with
  | some z, some x, some y => decide (z = if r.add then x + y else x - y)
  | _, _, _ => false

def valid (rules : List Rule) (rows : Rows) : Bool :=
  !rows.isEmpty && rows.all fun entry => rules.all fun r => holds r entry.2

def accepts (rules : List Rule) (expected candidate : Rows) : Bool :=
  valid rules expected && decide (candidate = expected)

/-- A passing result must include every reference row, with all fields intact. -/
theorem coverage {rules : List Rule} {expected candidate : Rows}
    (h : accepts rules expected candidate = true) (k : String) (row : Row) :
    (k, row) ∈ candidate ↔ (k, row) ∈ expected := by
  simp [accepts] at h
  rw [h.2]

/-- Every accepted row satisfies every declared derivation.
    A missing operand never gets interpreted as zero. -/
theorem sound {rules : List Rule} {expected candidate : Rows}
    (h : accepts rules expected candidate = true)
    {entry : String × Row} (present : entry ∈ candidate) {r : Rule} (declared : r ∈ rules) :
    holds r entry.2 = true := by
  simp only [accepts, valid, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true] at h
  rw [h.2] at present
  exact h.1.2 entry present r declared

/-- If two matching records each repeat the entire child list, equality of
    its old and new sums is possible exactly when its original sum was zero. -/
theorem duplicated_sum_eq_iff_zero (child : List Int) :
    (child ++ child).sum = child.sum ↔ child.sum = 0 := by
  rw [List.sum_append]
  omega

#print axioms coverage
#print axioms sound
#print axioms duplicated_sum_eq_iff_zero

end DataContract
