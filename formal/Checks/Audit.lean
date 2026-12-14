import Lean
import DomainUnderReview

/- Inspect the compiled module in a fresh process, independently of its own output. -/
open Lean in
run_cmd do
  let env ← getEnv
  let some idx := env.getModuleIdx? `DomainUnderReview | throwError "missing domain"
  let mut facts : Array (String × Array String) := #[]
  for c in env.header.moduleData[idx.toNat]!.constants do
    if c.isTheorem || c.isAxiom then
      let deps ← collectAxioms c.name
      facts := facts.push (c.name.toString, deps.map toString)
  IO.println ("DOMAIN_AUDIT " ++ (toJson facts).compress)
