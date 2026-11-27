# 业务拆解与 Lean 形式化路线总览

> portfolio: company-ai-content.v1 · as_of 2026-11-27 · hash 5eeaf173518369db
>
> 业务事实来自现有工作区：专业影视四风格 skill、互动剧项目（184 节点/225 边）、影视 skill 验收测试集 v1-v3、模型 benchmark 与山海经 V6.0 画风规范。所有任务/不变量都对应真实交付物与现有验收材料。

## 1. 业务组合总览

| 业务线 | 名称 | 任务数 | P0 | 可立即形式化(T1/T2 ready) | T3 不变量 | 加权就绪度 |
| --- | --- | --- | --- | --- | --- | --- |
| biz.film-pro | AI 专业影视 / 短剧（四风格 skill） | 10 | 3 | 6 | 2 | 78.0% |
| biz.interactive | 互动剧 / 互动叙事 | 6 | 3 | 2 | 2 | 58.6% |
| biz.skill-platform | 影视 Skill 路由与验收平台 | 5 | 2 | 3 | 0 | 83.6% |
| biz.model-eval | 模型 / 供应商评测与内容质量 | 4 | 0 | 2 | 0 | 70.0% |

## 2. 形式化层级矩阵

| 业务线 | T1 规则 | T2 可执行规格 | T3 Lean | T4 人工/LLM |
| --- | --- | --- | --- | --- |
| biz.film-pro | 8 | 2 | 0 | 0 |
| biz.interactive | 2 | 3 | 1 | 0 |
| biz.skill-platform | 4 | 1 | 0 | 0 |
| biz.model-eval | 2 | 2 | 0 | 0 |

## 3. 任务矩阵

| task | 名称 | 层级 | 优先级 | 状态 | 条款数 | 关联 Lean |
| --- | --- | --- | --- | --- | --- | --- |
| biz.film-pro.route | 四风格 skill 路由 | T1 | P0 | ready | 2 |  |
| biz.film-pro.setting | 全局设定表（时长/台词/方言/色盘/BGM） | T1 | P0 | ready | 3 |  |
| biz.film-pro.script | 剧本/分场（场次、角色、台词形态） | T1 | P1 | scaffold | 3 |  |
| biz.film-pro.assets | 资产清单（角色/场景/道具） | T1 | P1 | ready | 2 |  |
| biz.film-pro.storyboard | 分镜脚本（镜头/时长/提示词/引用） | T1 | P0 | ready | 3 |  |
| biz.film-pro.tailframe | 尾帧沿用判定（yes/no + 分数） | T2 | P1 | scaffold | 3 |  |
| biz.film-pro.video | 逐镜视频与成片时间轴 | T2 | P1 | planned | 3 |  |
| biz.film-pro.delivery | 成片交付包完整性 | T1 | P2 | ready | 3 |  |
| biz.film-pro.style_policy | 画风/提示词禁用词策略 | T1 | P2 | ready | 2 |  |
| biz.film-pro.acceptance | 风格验收测试矩阵 | T1 | P2 | planned | 2 |  |
| biz.interactive.schema | 互动剧结构 JSON schema | T1 | P0 | ready | 3 |  |
| biz.interactive.graph_guard | 图不变量门禁（Lean 任务的 T1 守卫） | T3 | P0 | planned | 2 | 是 |
| biz.interactive.tailframe | 尾帧衔接判定（边级 yes/no） | T1 | P0 | ready | 3 |  |
| biz.interactive.chapter | 章节覆盖与路径完整性 | T2 | P1 | scaffold | 2 |  |
| biz.interactive.video | 逐片段视频与尾帧装配 | T2 | P1 | planned | 2 |  |
| biz.interactive.version_diff | 结构版本 diff 与回归 | T2 | P2 | planned | 2 |  |
| biz.skill-platform.skill_contract | skill frontmatter 契约 | T1 | P0 | ready | 3 |  |
| biz.skill-platform.routing | 四风格路由回归 | T1 | P0 | ready | 2 |  |
| biz.skill-platform.matrix | 测试矩阵 v3 manifest | T1 | P1 | ready | 2 |  |
| biz.skill-platform.regression | 回归判定与阈值 | T2 | P1 | scaffold | 2 |  |
| biz.skill-platform.delivery | 交付包完整性 | T1 | P2 | planned | 3 |  |
| biz.model-eval.matrix | benchmark 矩阵 | T1 | P1 | ready | 2 |  |
| biz.model-eval.repro | 评测可复现性 | T2 | P1 | scaffold | 2 |  |
| biz.model-eval.report | 评测报告结构 | T1 | P2 | ready | 3 |  |
| biz.model-eval.cost | 成本与延迟指标 | T2 | P2 | planned | 2 |  |

## 4. Lean 证明项目

| id | 名称 | 业务线 | 优先级 | 状态 | 定理 | Lean 文件 |
| --- | --- | --- | --- | --- | --- | --- |
| lean.interaction-graph | 互动剧图结构不变量（真实 revision 401 数据） | biz.interactive | P0 | skeleton | start_reaches_all, endings_reachable, acyclic, choice_binary, story_single, ending_terminal | roadmaps/lean/InteractionGraph.lean |
| lean.timeline | 分镜/视频时间轴区间代数 | biz.film-pro | P1 | skeleton | totalDuration_append, nonOverlapping_tail, concat_total, concat_nonOverlapping | roadmaps/lean/Timeline.lean |

## 5. 全局路线图

| 阶段 | 时间 | 目标 | 产出 | 退出标准 |
| --- | --- | --- | --- | --- |
| Phase 0 | 第 1-2 周 | 业务盘点 + T1 规则基线 | portfolio/roadmaps（本交付）；P0 任务 spec + 证书；run CI 门禁 | P0 业务任务可自动判定 |
| Phase 1 | 第 3-6 周 | T2 可执行规格 | 时间轴/引用闭包/回归 checker；属性测试；历史 bad trace 回放 | 注入式缺陷 100% 捕获 |
| Phase 2 | 第 7-10 周 | T3 Lean 首批证明 | InteractionGraph.lean；Timeline.lean；尾帧评分卡性质/反例 | 核心定理无 sorry，与 T2 检查一致 |
| Phase 3 | 第 11-16 周 | 平台化与回归 | 统一证书/看板；模型评测接入；成本/延迟优化 | 版本升级自动回归 |

## 6. 怎么使用

```bash
# 生成路线图与 requirement 骨架（本命令）
python3 -m lean_eval roadmap --portfolio business/portfolio.json --out roadmaps

# 逐个任务补样本后，用 formalize 生成 valid spec 与证书
python3 -m lean_eval formalize --requirements roadmaps/requirements/<biz>.<task>.json \
  --config examples/configs/business.json --out formalized/<task>

# Lean 任务按 roadmaps/lean/*.lean 的证明义务推进
```

每个业务线的详细拆解见同目录 <business>.md；requirement 骨架在 requirements/。
