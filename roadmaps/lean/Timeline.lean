import Init

/-!
# 分镜/视频时间轴区间代数（T3 路线骨架）

来源业务：biz.film-pro / inv.film.timeline
目标：用 Lean 精确定义「片段序列、无重叠、总时长」，
并证明拼接/重排保持业务要求的总时长与无重叠性质。

状态：部分引理已证明；标有 sorry 的是待证明义务（路线第二阶段）。
-/

structure Clip where
  start : Nat
  duration : Nat
deriving Repr, DecidableEq

/-- 片段的结束时刻（半开区间 [start, finish)）。 -/
def Clip.finish (c : Clip) : Nat := c.start + c.duration

/-- 两个片段兼容：前一个结束不晚于后一个开始。 -/
def Compatible (a b : Clip) : Prop := a.finish ≤ b.start

/-- 列表内相邻片段两两兼容（无重叠）。 -/
def NonOverlapping : List Clip → Prop
  | [] => True
  | [_] => True
  | c1 :: c2 :: rest => Compatible c1 c2 ∧ NonOverlapping (c2 :: rest)

/-- 片段总时长（递归定义，便于归纳证明）。 -/
def totalDuration : List Clip → Nat
  | [] => 0
  | c :: cs => c.duration + totalDuration cs

/-- 已证明：去掉首片段后仍无重叠。 -/
theorem nonOverlapping_tail (c : Clip) (cs : List Clip) :
    NonOverlapping (c :: cs) → NonOverlapping cs := by
  intro h
  cases cs with
  | nil => trivial
  | cons c' rest => exact h.2

/-- 已证明：拼接列表的总时长等于两者之和。 -/
theorem totalDuration_append (xs ys : List Clip) :
    totalDuration (xs ++ ys) = totalDuration xs + totalDuration ys := by
  induction xs with
  | nil => simp [totalDuration]
  | cons x xs ih => simp [totalDuration, ih, Nat.add_assoc]

/-- 待证明：若两个片段列表各自无重叠，且前者的所有片段都兼容后者的所有片段，
    则拼接后无重叠。这是「分镜拼接 / 视频装配」的核心正确性条件。 -/
theorem concat_nonOverlapping (xs ys : List Clip) (hx : NonOverlapping xs)
    (hy : NonOverlapping ys)
    (hboundary : ∀ a ∈ xs, ∀ b ∈ ys, Compatible a b) :
    NonOverlapping (xs ++ ys) := by
  sorry

/-- 已证明：拼接保持总时长。业务上对应「分镜总时长 = 各段时长之和」。 -/
theorem concat_total (xs ys : List Clip) :
    totalDuration (xs ++ ys) = totalDuration xs + totalDuration ys := by
  exact totalDuration_append xs ys

/-- 待证明：若逐片段变换不改变时长（如转码/裁剪到同一时长），总时长不变。 -/
theorem map_preserves_total (cs : List Clip) (f : Clip → Clip)
    (hf : ∀ c, (f c).duration = c.duration) :
    totalDuration (cs.map f) = totalDuration cs := by
  sorry
