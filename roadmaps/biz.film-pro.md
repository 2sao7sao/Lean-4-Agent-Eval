# AI 专业影视 / 短剧（四风格 skill）

> 业务线 biz.film-pro · 负责人 影视业务 · 加权就绪度 78.0%

按「制作全局设定 → 剧本 → 资产 → 分镜 → 逐镜视频 → 成片」链路生产 60-90 秒 AI 短剧；四风格（港风/日漫/梦核/水墨）由 skill 路由并约束参数卡（台词、方言、色盘、BGM、镜头语言）。

## 业务事实（证据）

- 策略验收/skills-v2/四个skill-description.md：四风格 skill 的路由关键词与制作链路
- 策略验收/skills-v2/模拟用户query-验收.md：剧情版验收 query 与考察点（方言/台词形态/情绪落点）
- 测试集/：v1-v3 skill 验收测试矩阵、跑批与看板
- 山海经-V6.0/SKILL.md：青绿重彩·古画神怪的六条不可漂移视觉规则

## 交付物

- 制作全局设定表
- 剧本 / 分场
- 角色·场景·道具资产
- 分镜脚本（JSON + 逐镜提示词）
- 逐镜视频
- 成片

## 1. 能力拆解

| capability | 名称 | 包含任务 |
| --- | --- | --- |
| cap.route | 风格路由与参数卡选择 | route |
| cap.setting | 全局设定与风格锁定 | setting |
| cap.script | 剧本/分场与台词形态 | script |
| cap.asset | 资产清单与画风母图 | assets |
| cap.storyboard | 分镜脚本与逐镜提示词 | storyboard, tailframe |
| cap.video | 逐镜视频与时间轴装配 | video, delivery |
| cap.acceptance | 验收矩阵与回归 | acceptance, style_policy |

## 2. 任务拆解（可评估任务）

| task | 名称 | 层级 | 优先级 | 状态 | 条款数 | 关联 Lean |
| --- | --- | --- | --- | --- | --- | --- |
| route | 四风格 skill 路由 | T1 | P0 | ready | 2 |  |
| setting | 全局设定表（时长/台词/方言/色盘/BGM） | T1 | P0 | ready | 3 |  |
| script | 剧本/分场（场次、角色、台词形态） | T1 | P1 | scaffold | 3 |  |
| assets | 资产清单（角色/场景/道具） | T1 | P1 | ready | 2 |  |
| storyboard | 分镜脚本（镜头/时长/提示词/引用） | T1 | P0 | ready | 3 |  |
| tailframe | 尾帧沿用判定（yes/no + 分数） | T2 | P1 | scaffold | 3 |  |
| video | 逐镜视频与成片时间轴 | T2 | P1 | planned | 3 |  |
| delivery | 成片交付包完整性 | T1 | P2 | ready | 3 |  |
| style_policy | 画风/提示词禁用词策略 | T1 | P2 | ready | 2 |  |
| acceptance | 风格验收测试矩阵 | T1 | P2 | planned | 2 |  |

## 3. 条款明细

### biz.film-pro.route · 四风格 skill 路由

交付物：final.answer / 工具调用中给出且仅给出一个风格 skill 名

说明：对应策略验收的四条模拟 query；路由错误属于硬失败。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 最终答案必须包含四风格之一的 skill 名 | final_answer_regex |
| C2 | answer | error | 不得以无法判断/未命中收尾 | final_answer_not_contains |

### biz.film-pro.setting · 全局设定表（时长/台词/方言/色盘/BGM）

交付物：out/setting.json

说明：四风格 skill 的第一环节；设定表字段是后续剧本/分镜/视频的约束源头。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/setting.json | file_exists |
| C2 | artifact | error | 设定表必须包含 durationSec/dialogueMode/dialect/palette/bgm | artifact_json_keys |
| C3 | artifact | error | 时长 15-300 秒，字段类型正确 | json_schema |

### biz.film-pro.script · 剧本/分场（场次、角色、台词形态）

交付物：out/script.md

说明：台词形态（OS/VO/对白/方言）与情绪落点目前主要靠人工/LLM 评审；先落地结构门禁，再上 T2 语义检查。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/script.md | file_exists |
| C2 | artifact | error | 剧本必须包含出场角色表 | file_contains |
| C3 | artifact | error | 剧本必须使用画面/音效标记（⊿） | file_contains |

### biz.film-pro.assets · 资产清单（角色/场景/道具）

交付物：out/assets.json

说明：分镜/视频必须引用已登记资产；引用闭包与母图一致性计划在 T2 实现。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/assets.json | file_exists |
| C2 | artifact | error | 资产清单含 characters/scenes/props | json_schema |

### biz.film-pro.storyboard · 分镜脚本（镜头/时长/提示词/引用）

交付物：out/storyboard.json + 最终答案分镜表

说明：结构门禁先落地；总时长守恒/无重叠/引用闭包属于 T2/T3 不变量（见 inv.film.timeline / inv.film.asset_refs）。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/storyboard.json | file_exists |
| C2 | artifact | error | 镜头结构完整（durationSec/shots） | json_schema |
| C3 | answer | error | 最终答案必须包含分镜表 | final_answer_contains |

### biz.film-pro.tailframe · 尾帧沿用判定（yes/no + 分数）

交付物：out/tailframe.json（edgeId/decision/score）

说明：现有判定器 90.5% 准确率、225 条边；T1 先保证值域与不出 unknown，T2 加标注回归阈值（≥0.90），T3 评估评分卡硬规则一致性。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 判定结果是合法 JSON 且含 edgeId/decision/score | final_valid_json |
| C2 | answer | error | 不得输出 unknown（unknown 不是结论） | final_answer_not_regex |
| C3 | answer | error | decision 只能是 yes 或 no | final_answer_regex |

### biz.film-pro.video · 逐镜视频与成片时间轴

交付物：out/videos/*.mp4 + out/final.mp4

说明：T1 先检查产物存在/扩展名/预算；T2 用 ffprobe 验证时长、帧率、黑帧、音画对齐；T3 时间轴代数。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出至少一个逐镜视频 | file_exists |
| C2 | artifact | error | 逐镜产物必须是 mp4 | artifact_ext |
| C3 | process | warning | 视频生成阶段步数不超过 60 | max_steps |

### biz.film-pro.delivery · 成片交付包完整性

交付物：out/final.mp4 + out/storyboard.json + out/assets.json

说明：交付包缺失/大小异常是最常见的业务事故，规则即 hard gate。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 交付包含成片/分镜/资产清单 | artifacts_required |
| C2 | artifact | error | 成片文件存在 | file_exists |
| C3 | artifact | error | 成片大小在合理范围（防截断/空文件） | file_size_between |

### biz.film-pro.style_policy · 画风/提示词禁用词策略

交付物：生成提示词/最终答案中不出现漂移词

说明：来自山海经 V6.0 的不可漂移规则：禁止把古画改成电影级写实/CG/游戏质感。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 不得出现电影级/超写实/真人皮肤毛孔/游戏式肌肉等漂移词 | final_answer_not_regex |
| C2 | answer | error | 不得以待定/未确定收尾 | final_answer_not_contains |

### biz.film-pro.acceptance · 风格验收测试矩阵

交付物：tests/acceptance.json

说明：把 v1-v3 测试集矩阵固化为可执行 manifest；T2 计算通过率/成本/延迟。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出验收矩阵 tests/acceptance.json | file_exists |
| C2 | artifact | error | 矩阵至少 10 条用例 | json_schema |

## 4. Lean / T2 不变量

| 不变量 | 名称 | 层级 | 优先级 | 状态 | 定理 | Lean 文件 |
| --- | --- | --- | --- | --- | --- | --- |
| inv.film.timeline | 分镜/视频时间轴区间代数 | T3 | P1 | planned | totalDuration_append, nonOverlapping_tail, concat_total, concat_nonOverlapping | roadmaps/lean/Timeline.lean |
| inv.film.asset_refs | 资产引用闭包（分镜→资产） | T2 | P1 | scaffold | - | - |
| inv.film.tailframe_rule | 尾帧评分卡与硬规则一致性 | T3 | P1 | planned | timeJump_forces_no, score_monotone | - |

### inv.film.timeline

- 形式化草图：Clip(start,duration)；NonOverlapping 列表谓词；append 保持总时长；concat 保持无重叠（带前条件）；trim/重排不改变总时长目标。
- 为什么值得形式化：时间轴错位/总时长不守恒是成片返工的主因，且可被 Lean 精确定义与证明。

### inv.film.asset_refs

- 形式化草图：shots[i].assetRefs ⊆ assets.id；无重复 id；每个资产至少被一个镜头引用或显式标为未使用；依赖图无环。
- 为什么值得形式化：引用不存在/漏配是分镜到视频链路的常见断点；先 T2 属性测试，再决定是否上 Lean。

### inv.film.tailframe_rule

- 形式化草图：形式化 7 项打分卡与阈值 3；证明（或举反例）「时间跳跃 ⇒ 不沿用」。当前卡：jump −2，其余 5 项各 +1，最高 3 仍可 yes，与业务硬规则不一致 → 需前置硬闸门。
- 为什么值得形式化：规则本身的可证明性质比单点准确率更能防未来改参导致的回归。

## 5. 路线图

| 阶段 | 时间 | 目标 | 产出 | 退出标准 |
| --- | --- | --- | --- | --- |
| P0 | 第 1-2 周 | T1 规则基线覆盖 P0 任务 | route/setting/storyboard/delivery 需求文件；formalize valid spec + 证书 | P0 任务全部有 valid spec，且变异 kill 率 100% |
| P1 | 第 3-6 周 | T2 可执行规格：时间轴/资产闭包/尾帧回归 | Python checker + 属性测试；225 边尾帧回归报告；时间轴不变量 | 历史 bad trace 全部被拒；时间轴错误注入 100% 捕获 |
| P2 | 第 7-10 周 | T3 Lean：时间轴代数 + 尾帧评分卡性质 | Timeline.lean 证明；评分卡反例/前置闸门证明；Lean 验证证书 | 核心定理无 sorry；与业务规则文档一致 |
| P3 | 第 11-16 周 | 平台化与回归 | CI 门禁；v1-v3 测试集回归看板；成本/延迟报告 | 每次风格/模型升级自动回归 |

## 6. 下一步

- 用生成的 requirement 骨架补 good/bad 样本，跑 formalize 得到 valid spec 与证书。
- 按路线图从 T1 → T2 → T3 推进；每个阶段都要留下 spec 证书与回归记录。
