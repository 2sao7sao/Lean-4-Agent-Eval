import Lean.Data.Json
import Lean4AgentEval.DataContract

open Lean DataContract

def decodeRows (value : Json) : Except String Rows := do
  (← value.getObj?).toList.mapM fun (key, row) => do
    let cells ← (← row.getObj?).toList.mapM fun (name, cell) => do
      return (name, ← cell.getInt?)
    return (key, cells)

def decodeRule (pair : String × Json) : Except String Rule := do
  let (target, raw) := pair
  let [left, op, right] ← fromJson? (α := List String) raw | throw "invalid rule"
  unless op == "+" || op == "-" do throw "unsupported operator"
  return ⟨target, left, op == "+", right⟩

def evaluateInput (raw : String) : Except String Json := do
  let job ← Json.parse raw
  let rules ← (← (← job.getObjVal? "derived").getObj?).toList.mapM decodeRule
  let expected ← decodeRows (← job.getObjVal? "reference")
  let candidate ← decodeRows (← job.getObjVal? "candidate")
  return Json.mkObj [
    ("reference_valid", toJson (valid rules expected)),
    ("accepted", toJson (accepts rules expected candidate)),
    ("missing_row_rejected", toJson (!accepts rules expected expected.tail))]

def main : IO Unit := do
  let raw ← (← IO.getStdin).getLine
  match evaluateInput raw with
  | .ok result => IO.println result.compress
  | .error msg => throw (IO.userError msg)
