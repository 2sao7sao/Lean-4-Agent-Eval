# 模型 / 供应商评测与内容质量

> 业务线 biz.model-eval · 负责人 评测/采购 · 加权就绪度 70.0%

对模型与供应商做 benchmark：质量、成本、延迟、稳定性；现有 2025-2026 模型 Benchmark 研究报告、批量请求脚本与多轮跑批。

## 业务事实（证据）

- 2025-2026_模型Benchmark研究报告.pdf（外部路径）
- batch_request_solo.py / data_glm5.3_left.jsonl：批量评测请求
- 测试集/runs、runs_v3、videos_v3：跑批结果与看板

## 交付物

- benchmark 矩阵
- 跑批结果
- 对比报告
- 成本/延迟结论

## 1. 能力拆解

| capability | 名称 | 包含任务 |
| --- | --- | --- |
| cap.matrix | 评测矩阵 | matrix |
| cap.repro | 可复现性 | repro |
| cap.report | 报告与结论 | report |
| cap.cost | 成本/延迟 | cost |

## 2. 任务拆解（可评估任务）

| task | 名称 | 层级 | 优先级 | 状态 | 条款数 | 关联 Lean |
| --- | --- | --- | --- | --- | --- | --- |
| matrix | benchmark 矩阵 | T1 | P1 | ready | 2 |  |
| repro | 评测可复现性 | T2 | P1 | scaffold | 2 |  |
| report | 评测报告结构 | T1 | P2 | ready | 3 |  |
| cost | 成本与延迟指标 | T2 | P2 | planned | 2 |  |

## 3. 条款明细

### biz.model-eval.matrix · benchmark 矩阵

交付物：out/benchmark_matrix.json

说明：模型 × prompt × 指标矩阵必须唯一、可复现。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/benchmark_matrix.json | file_exists |
| C2 | artifact | error | 矩阵含至少 2 个模型与 10 条 prompt | json_schema |

### biz.model-eval.repro · 评测可复现性

交付物：out/repro.json

说明：seed/toolchain/datasetVersion 缺失时结果不可比；T2 检查并锁定。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 复现信息含 seed/toolchain/datasetVersion | final_valid_json |
| C2 | answer | error | seed 必须是数字 | final_answer_regex |

### biz.model-eval.report · 评测报告结构

交付物：out/report.md

说明：报告必须回答结论、样本量、方法；防止只给漂亮截图。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/report.md | file_exists |
| C2 | artifact | error | 报告包含结论段 | file_contains |
| C3 | artifact | error | 报告包含样本量 | file_contains |

### biz.model-eval.cost · 成本与延迟指标

交付物：out/cost.json

说明：每个模型/供应商至少报告 costUsd/latencyMs/samples；T2 加阈值与显著性。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 成本结果是合法 JSON 且含 costUsd/latencyMs/samples | final_valid_json |
| C2 | answer | error | 样本量必须是数字 | final_answer_regex |

## 4. Lean / T2 不变量

| 不变量 | 名称 | 层级 | 优先级 | 状态 | 定理 | Lean 文件 |
| --- | --- | --- | --- | --- | --- | --- |
| inv.eval.repro | 评测输入与工具链冻结 | T2 | P1 | scaffold | - | - |

### inv.eval.repro

- 形式化草图：manifest 哈希 + 工具链版本 + seed 固定；两次跑批结果的差异可归因。
- 为什么值得形式化：没有冻结输入，跨模型对比没有意义。

## 5. 路线图

| 阶段 | 时间 | 目标 | 产出 | 退出标准 |
| --- | --- | --- | --- | --- |
| P0 | 第 1-2 周 | 矩阵/报告/复现信息 T1 | 2 个 valid spec | 任意一次跑批可追溯到矩阵与工具链 |
| P1 | 第 3-5 周 | T2 成本/延迟/显著性 | 统计检查器；对比报告模板 | 模型对比结论可复现 |

## 6. 下一步

- 用生成的 requirement 骨架补 good/bad 样本，跑 formalize 得到 valid spec 与证书。
- 按路线图从 T1 → T2 → T3 推进；每个阶段都要留下 spec 证书与回归记录。
