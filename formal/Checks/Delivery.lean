import Lean.Data.Json
import Lean4AgentEval.Delivery

open Lean Delivery

def decodeReceipt (value : Json) : Except String Receipt := do
  unless (← value.getObj?).size == 4 do throw "invalid receipt fields"
  let verdict ← value.getObjValAs? String "verdict"
  unless ["pass", "fail", "error", "unknown"].contains verdict do throw "invalid verdict"
  return ⟨← value.getObjValAs? String "case_id",
          ← value.getObjValAs? String "contract_hash",
          ← value.getObjValAs? String "candidate_hash", verdict⟩

def evaluateInput (raw : String) : Except String Json := do
  let job ← Json.parse raw
  let contract ← job.getObjValAs? String "contract_hash"
  let candidate ← job.getObjValAs? String "candidate_hash"
  let planned ← job.getObjValAs? (List String) "planned"
  let receipts ← (← job.getObjValAs? (List Json) "receipts").mapM decodeReceipt
  return Json.mkObj [("accepted", toJson (accepts contract candidate planned receipts))]

def main : IO Unit := do
  let raw ← (← IO.getStdin).getLine
  match evaluateInput raw with
  | .ok result => IO.println result.compress
  | .error msg => throw (IO.userError msg)
