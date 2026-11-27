# 互动剧 / 互动叙事

> 业务线 biz.interactive · 负责人 互动剧业务 · 加权就绪度 58.6%

45 章、184 节点、225 条边、4 个结局的 DAG 互动剧；每个选择点严格二元分支；边上标注尾帧衔接关系（yes/no/unknown）。交付物是结构 JSON、剧本、逐片段视频与成片。

## 业务事实（证据）

- 剧本1/节点拓扑分析报告.md：184 节点/225 边/45 章/4 结局，DAG、单起点、45 个二元选择点
- 策略验收/evidence.md：尾帧标注 155 yes / 67 no / 3 unknown；收敛节点与场景键统计
- 策略验收/尾帧判定逻辑.md：三道闸 + 7 项打分卡（90.5% 准确率，24 条测试）
- 剧本1/互动剧-结构 (2).json：revision 401 真实图数据

## 交付物

- 互动剧结构 JSON
- 分章剧本
- 逐片段视频
- 成片
- 尾帧判定结果

## 1. 能力拆解

| capability | 名称 | 包含任务 |
| --- | --- | --- |
| cap.structure | 结构 schema 与图数据 | schema |
| cap.graph | 图不变量（可达/无环/分支/结局） | graph_guard |
| cap.tailframe | 尾帧衔接判定 | tailframe |
| cap.chapter | 章节覆盖与路径 | chapter |
| cap.video | 逐片段视频与装配 | video |
| cap.version | 版本 diff 与回归 | version_diff |

## 2. 任务拆解（可评估任务）

| task | 名称 | 层级 | 优先级 | 状态 | 条款数 | 关联 Lean |
| --- | --- | --- | --- | --- | --- | --- |
| schema | 互动剧结构 JSON schema | T1 | P0 | ready | 3 |  |
| graph_guard | 图不变量门禁（Lean 任务的 T1 守卫） | T3 | P0 | planned | 2 | 是 |
| tailframe | 尾帧衔接判定（边级 yes/no） | T1 | P0 | ready | 3 |  |
| chapter | 章节覆盖与路径完整性 | T2 | P1 | scaffold | 2 |  |
| video | 逐片段视频与尾帧装配 | T2 | P1 | planned | 2 |  |
| version_diff | 结构版本 diff 与回归 | T2 | P2 | planned | 2 |  |

## 3. 条款明细

### biz.interactive.schema · 互动剧结构 JSON schema

交付物：out/drama.json

说明：结构 JSON 是后续图不变量/视频装配的唯一事实源；schema 门禁必须先过。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/drama.json | file_exists |
| C2 | artifact | error | 结构含 schemaVersion/projectId/graph(nodes/edges) | json_schema |
| C3 | answer | error | 最终答案必须说明是互动剧结构 | final_answer_contains |

### biz.interactive.graph_guard · 图不变量门禁（Lean 任务的 T1 守卫）

交付物：out/graph.json + Lean 证明（roadmaps/lean/InteractionGraph.lean）

说明：目标定理：单源可达、所有结局可达、无环、选择点出度=2、story 出度=1、ending 出度=0、relation 值域闭合。先用真实 revision 401 数据做证明义务。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/graph.json | file_exists |
| C2 | artifact | error | 图 JSON 含 start/nodes/edges | json_schema |

### biz.interactive.tailframe · 尾帧衔接判定（边级 yes/no）

交付物：out/tailframe.json / final.answer

说明：T1 保证值域（不出 unknown）；T2 用 24 条测试与 225 条标注做回归；T3 证明评分卡性质。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 判定结果是合法 JSON 且含 edgeId/decision/score | final_valid_json |
| C2 | answer | error | 不得输出 unknown | final_answer_not_regex |
| C3 | answer | error | decision ∈ {yes,no} | final_answer_regex |

### biz.interactive.chapter · 章节覆盖与路径完整性

交付物：out/chapter_report.json

说明：45 章全部在链上、无孤立章节；T2 用图算法验证；T3 证明所有章节点在起点→结局路径上。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 章节报告是合法 JSON 且含 chaptersOnPath/missingChapters | final_valid_json |
| C2 | answer | error | missingChapters 必须为空 | final_answer_regex |

### biz.interactive.video · 逐片段视频与尾帧装配

交付物：out/videos/*.mp4

说明：yes 边复用前一片段尾帧；no 边需要转场。T2 检查引用/时长/存在性；T3 用时间轴代数与图路径一致性。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出逐片段视频 | file_exists |
| C2 | artifact | error | 片段视频数量至少 1 | artifact_count |

### biz.interactive.version_diff · 结构版本 diff 与回归

交付物：out/diff.json

说明：revision 升级后必须能回答新增/删除/改写了哪些节点与边，且不引入孤儿节点。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | diff 结果是合法 JSON 且含 added/removed/changed | final_valid_json |
| C2 | answer | error | 不得用 orphan 表示未处理差异 | final_answer_not_contains |

## 4. Lean / T2 不变量

| 不变量 | 名称 | 层级 | 优先级 | 状态 | 定理 | Lean 文件 |
| --- | --- | --- | --- | --- | --- | --- |
| inv.int.graph | 互动剧图结构不变量 | T3 | P0 | skeleton | start_reaches_all, endings_reachable, acyclic, choice_binary, story_single, ending_terminal | roadmaps/lean/InteractionGraph.lean |
| inv.int.chapter | 章节路径覆盖 | T3 | P1 | planned | chapter_on_path, chapter_monotone | - |
| inv.int.pathcount | 路径计数与预算 | T2 | P1 | scaffold | - | - |
| inv.int.tailframe | 尾帧关系值域与版本一致性 | T2 | P1 | scaffold | - | - |

### inv.int.graph

- 形式化草图：真实 revision 401 数据：单起点；所有节点/结局从起点可达；无环（正长度路径）；选择点出度 2、story 出度 1、ending 出度 0；relation 值域。
- 为什么值得形式化：1099579015296 条路径无法穷举，图不变量必须靠证明而不是采样；这是本业务最值得上 Lean 的地方。

### inv.int.chapter

- 形式化草图：每章节点都位于某条 start→ending 路径上；沿路径章节序号单调（需先验证数据事实）。
- 为什么值得形式化：防止新增章节变成孤立内容。

### inv.int.pathcount

- 形式化草图：用 DP 计算路径数 1,099,579,015,296；与 Lean 递归定义互相对拍（T2）。
- 为什么值得形式化：路径数决定测试采样/成本上限。

### inv.int.tailframe

- 形式化草图：每条边 relation ∈ {yes,no}；目标版本 unknown=0；revision 升级不改变已冻结边的标注（除非显式变更）。
- 为什么值得形式化：现有 3 条 unknown 是已知缺口；版本一致性是回归核心。

## 5. 路线图

| 阶段 | 时间 | 目标 | 产出 | 退出标准 |
| --- | --- | --- | --- | --- |
| P0 | 第 1-2 周 | 结构 schema + 尾帧值域门禁 | schema/tailframe 两个 valid spec；unknown=0 检查 | 新结构 JSON 全部过 T1 |
| P1 | 第 3-6 周 | T2 图算法检查 + 225 边尾帧回归 | 可达/出度/章节覆盖检查器；回归报告 | 注入 10 类结构缺陷全部捕获 |
| P2 | 第 7-10 周 | T3 Lean 图不变量 | InteractionGraph.lean 证明；证明策略文档 | 核心定理无 sorry；与 T2 检查结果一致 |
| P3 | 第 11-14 周 | 版本 diff + 视频装配一致性 | diff 检查；时间轴/尾帧装配检查 | revision 升级自动回归 |

## 6. 下一步

- 用生成的 requirement 骨架补 good/bad 样本，跑 formalize 得到 valid spec 与证书。
- 按路线图从 T1 → T2 → T3 推进；每个阶段都要留下 spec 证书与回归记录。
