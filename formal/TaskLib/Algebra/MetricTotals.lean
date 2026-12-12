import Init

/-! Arithmetic over already aligned integer metrics. Input selection and joins
    are assumptions of the caller, outside the scope of these statements. -/
namespace TaskLib.MetricTotals

theorem sum_add (rows : List (Int × Int)) :
    (rows.map fun p => p.1 + p.2).sum =
      (rows.map Prod.fst).sum + (rows.map Prod.snd).sum := by
  induction rows with
  | nil => simp
  | cons row rest ih =>
    simp only [List.map_cons, List.sum_cons]
    omega

theorem sum_sub (rows : List (Int × Int)) :
    (rows.map fun p => p.1 - p.2).sum =
      (rows.map Prod.fst).sum - (rows.map Prod.snd).sum := by
  induction rows with
  | nil => simp
  | cons row rest ih =>
    simp only [List.map_cons, List.sum_cons]
    omega

#print axioms sum_add
#print axioms sum_sub

end TaskLib.MetricTotals
