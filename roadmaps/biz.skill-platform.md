# 影视 Skill 路由与验收平台

> 业务线 biz.skill-platform · 负责人 平台/评测 · 加权就绪度 83.6%

维护四个影视 skill 的 description/触发词、模拟 query 验收、v1-v3 测试矩阵、跑批与看板、交付打包；目标是让 skill 升级可回归、可比较。

## 业务事实（证据）

- 策略验收/skills-v2/四个skill-description.md 与 风格路由对照表.md
- 策略验收/skills-v2/模拟用户query-验收.md：24 条剧情版验收 query
- 测试集/：v1-v3 测试矩阵构建脚本、manifest、runs、dashboard
- 测试集/测试集_data_v3.jsonl：20 条 query 的 v3 测试数据

## 交付物

- skill frontmatter/desc
- 验收测试矩阵
- 跑批结果与看板
- 交付包

## 1. 能力拆解

| capability | 名称 | 包含任务 |
| --- | --- | --- |
| cap.contract | skill 描述契约 | skill_contract |
| cap.routing | 路由回归 | routing |
| cap.matrix | 测试矩阵与 manifest | matrix |
| cap.regression | 回归判定与阈值 | regression |
| cap.package | 交付打包 | delivery |

## 2. 任务拆解（可评估任务）

| task | 名称 | 层级 | 优先级 | 状态 | 条款数 | 关联 Lean |
| --- | --- | --- | --- | --- | --- | --- |
| skill_contract | skill frontmatter 契约 | T1 | P0 | ready | 3 |  |
| routing | 四风格路由回归 | T1 | P0 | ready | 2 |  |
| matrix | 测试矩阵 v3 manifest | T1 | P1 | ready | 2 |  |
| regression | 回归判定与阈值 | T2 | P1 | scaffold | 2 |  |
| delivery | 交付包完整性 | T1 | P2 | planned | 3 |  |

## 3. 条款明细

### biz.skill-platform.skill_contract · skill frontmatter 契约

交付物：SKILL.md（name/description/触发词/适用任务/不选用）

说明：四个 skill 的 description 结构一致性与触发词覆盖是路由正确率的上游。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 SKILL.md | file_exists |
| C2 | artifact | error | frontmatter 必须含 name | file_contains |
| C3 | artifact | error | frontmatter 必须含 description | file_contains |

### biz.skill-platform.routing · 四风格路由回归

交付物：final.answer 中的 skill 名

说明：与 biz.film-pro.route 同源；平台侧看批量的路由准确率（T2）。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 每个 query 必须命中一个 movie-pro-* skill | final_answer_regex |
| C2 | answer | error | 不得输出无法判断 | final_answer_not_contains |

### biz.skill-platform.matrix · 测试矩阵 v3 manifest

交付物：out/test_matrix.json

说明：把 v1-v3 测试集固化为 manifest（id/query/expectedSkill/checks），让每次跑批有唯一事实源。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/test_matrix.json | file_exists |
| C2 | artifact | error | 矩阵至少 4 条用例 | json_schema |

### biz.skill-platform.regression · 回归判定与阈值

交付物：out/regression.json

说明：T1 先保证结果结构；T2 校验 total/passed/failed 与准确率阈值（≥0.95）并对比历史。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | answer | error | 回归结果含 total/passed/failed | final_valid_json |
| C2 | answer | error | failed 必须为 0（P0 回归） | final_answer_regex |

### biz.skill-platform.delivery · 交付包完整性

交付物：out/package.zip

说明：交付包需要 skill、测试矩阵、报告与版本说明。

| 条款 | kind | 级别 | 要求 | 检查器 |
| --- | --- | --- | --- | --- |
| C1 | artifact | error | 必须产出 out/package.zip | file_exists |
| C2 | artifact | error | 交付包大小合理（>1KB） | file_size_between |
| C3 | answer | warning | 最终答案说明交付内容 | final_answer_contains |

## 4. Lean / T2 不变量

| 不变量 | 名称 | 层级 | 优先级 | 状态 | 定理 | Lean 文件 |
| --- | --- | --- | --- | --- | --- | --- |
| inv.platform.trigger_disjoint | 四风格触发词互斥性 | T1 | P1 | scaffold | - | - |

### inv.platform.trigger_disjoint

- 形式化草图：触发词集合两两不相交（多风格冲突按最后点名规则处理）；可由规则/manifest 检查。
- 为什么值得形式化：路由错分的第一大来源是触发词重叠。

## 5. 路线图

| 阶段 | 时间 | 目标 | 产出 | 退出标准 |
| --- | --- | --- | --- | --- |
| P0 | 第 1-2 周 | skill 契约 + 路由 + matrix 的 T1 基线 | 3 个 valid spec；v3 matrix 固化 | 24 条模拟 query 全部可评估 |
| P1 | 第 3-5 周 | T2 回归阈值与历史对比 | regression checker；看板字段 | 阈值/成本/延迟自动判定 |
| P2 | 第 6-8 周 | 交付打包与 CI | package 检查；CI 门禁 | 一次提交自动出 spec/run 双证书 |

## 6. 下一步

- 用生成的 requirement 骨架补 good/bad 样本，跑 formalize 得到 valid spec 与证书。
- 按路线图从 T1 → T2 → T3 推进；每个阶段都要留下 spec 证书与回归记录。
