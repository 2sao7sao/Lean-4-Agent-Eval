import Lean

namespace TaskLib.Core

structure SourceMeta where
  sourceUri : String
  authorityRank : Nat
  owner : String
deriving Repr, DecidableEq, Inhabited

structure SoTEntry where
  decl : Lean.Name
  sourceMeta : SourceMeta
deriving Repr

initialize sotExt : Lean.SimplePersistentEnvExtension SoTEntry (Lean.NameMap SourceMeta) ←
  Lean.registerSimplePersistentEnvExtension {
    name := `TaskLib.sotExt
    addEntryFn := fun s e => s.insert e.decl e.sourceMeta
    addImportedFn := fun ass =>
      ass.foldl (fun s entries => entries.foldl (fun s e => s.insert e.decl e.sourceMeta) s) {}
  }

def registerSource (env : Lean.Environment) (decl : Lean.Name) (sourceMeta : SourceMeta) : Lean.Environment :=
  sotExt.addEntry env ⟨decl, sourceMeta⟩

def lookupSource (env : Lean.Environment) (decl : Lean.Name) : Option SourceMeta :=
  (sotExt.getState env).find? decl

def allSources (env : Lean.Environment) : List (Lean.Name × SourceMeta) :=
  (sotExt.getState env).toList

def resolveSoTConflict (sources : List SourceMeta) : Option SourceMeta :=
  sources.foldl (fun best s =>
    match best with
    | none => some s
    | some b =>
      if s.authorityRank > b.authorityRank then some s
      else if s.authorityRank = b.authorityRank && s.owner < b.owner then some s
      else best) none

def traceDirectSources (env : Lean.Environment) (decl : Lean.Name) : List (Lean.Name × SourceMeta) :=
  match env.find? decl with
  | none => []
  | some ci =>
    let used := ci.getUsedConstantsAsSet.toList
    used.filterMap fun n =>
      match lookupSource env n with
      | some sourceMeta => some (n, sourceMeta)
      | none => none

partial def traceLineage (env : Lean.Environment) (decl : Lean.Name) (depth : Nat := 4) :
    List (Lean.Name × SourceMeta) :=
  match depth with
  | 0 => []
  | n + 1 =>
    let direct := traceDirectSources env decl
    direct ++ direct.foldl (fun acc (d, _) => acc ++ traceLineage env d n) []

end TaskLib.Core
