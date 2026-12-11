/-!
# LeanEnv.Basic

Lean 工具链验证用的最小 Lake 库模块。不依赖 Mathlib，仅使用 Lean 4 核心库。
-/

namespace LeanEnv

/-- 供冒烟测试使用的最小定义。 -/
def greeting : String := "hello, lean"

end LeanEnv
