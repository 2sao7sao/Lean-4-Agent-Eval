import Lean4AgentEval.VerdictV2

-- Print an independently enumerated, keyed truth table for the Python test.
def outcomes : List Verdict := [.pass, .fail, .error, .unknown]
def tiers : List Tier := [.t0, .t1, .t2, .t3]
def tag : Verdict → String
  | .pass => "pass" | .fail => "fail" | .error => "error" | .unknown => "unknown"

def listsOfSize : Nat → List (List Verdict)
  | 0 => [[]]
  | n + 1 => outcomes.flatMap fun v => (listsOfSize n).map (v :: ·)

def main : IO Unit := do
  for n in List.range 6 do
    for vs in listsOfSize n do
      IO.println s!"aggregate,{String.intercalate "+" (vs.map tag)}={tag (aggregateVerdicts vs)}"
  for minimum in tiers do
    let r : Req := ⟨1, minimum⟩
    IO.println s!"missing,{minimum.rank}={tag (judge "current" r none)}"
    for hash in ["current", "old"] do
      for tier in tiers do
        for verdict in outcomes do
          let outcome := judge "current" r (some ⟨verdict, tier, hash⟩)
          IO.println s!"receipt,{minimum.rank},{hash},{tier.rank},{tag verdict}={tag outcome}"
