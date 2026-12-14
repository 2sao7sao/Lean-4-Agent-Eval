"""lean_eval — trace 驱动的「类 Lean」自动化评估器。

设计原则（与 Lean 形式化验证一一对应）：
1. 任务 = 命题（task spec）；产物 = 证明项（trace 里抽取的候选证明/产物）。
2. 检查器 = 内核（确定性、可复现、最小可信基）；不接受"看起来对"。
3. 所有通过项都必须带证据（文件哈希、命令、原始输出），可被第三方重放。
4. 信任分层：kernel-verified > static-only > unverified，报告里绝不混淆。
"""

__version__ = "0.4.0.dev0"
__all__ = ["__version__"]
