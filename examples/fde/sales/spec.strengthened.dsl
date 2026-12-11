module sales_snapshot v1
unit currency CNY scale 2

input rows : List<Row{ period: Month, region: Region, product: Product, amount: Money }>
param cur : Month
param prev : Month
param dim : Dim

requires cur_present : exists r in rows . r.period = cur
requires prev_present : exists r in rows . r.period = prev

def by(p : Month, k : Key) : Money =
  sum(r.amount for r in rows where r.period = p and key(r, dim) = k)
def delta(k : Key) : Money = by(cur, k) - by(prev, k)
def growth(k : Key) : Option<Rational> =
  if by(prev, k) = 0 then Undefined else Some(delta(k) / by(prev, k))

ensures conservation :
  sum(delta(k) for k in keys(rows, dim)) = total(cur) - total(prev)
ensures zero_base :
  forall k in keys(rows, dim) . by(prev, k) = 0 -> growth(k) = Undefined
ensures units_consistent : all outputs carry currency CNY, scale 2
ensures nonnegative_amounts :
  forall r in rows . r.amount >= 0
