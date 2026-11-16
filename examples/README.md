# examples 目录说明

- tasks/lean_tasks.jsonl：5 个 Lean 证明任务（"命题"）。
- tasks/business_tasks.jsonl：2 个业务 skill 验收任务（用声明式 rules 表达验收条件）。
- traces/lean/：每个 task 一个 trace 文件，包含 good / trap / alt 三种轨迹；trap 覆盖 sorry、改题、加 axiom、编译错误、错误 tactic。
- traces/lean/openai_style.json：OpenAI messages + tool_calls 风格的 trace（演示适配器）。
- traces/business/：业务 skill 的 good / bad 轨迹。
- artifacts/：业务规则的 artifact fixture（storyboard.json、final.mp4 占位文件）。
- configs/：default（auto）、strict（重复编译 + 严格作弊检查）、business（规则任务 + artifacts_root）。

运行方式见仓库 README.md。
