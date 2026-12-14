# 一笔退款，怎么考出 FDE 到底做对了什么？

[项目首页](../README.zh.md) · [第二批数据实验](experiment-log.zh.md#next-batch) · [判分代码与本地复现](../benchmarks/README.md)

想看这些方法如何用在本项目，可以先读[出题 Skill](../.agents/skills/fde-benchmark/SKILL.md)，再跑[从确认需求到交付程序](18-fde-delivery.zh.md)。

店主想每天核对净额。订单 0004 收了 40 元，有一笔 5 元退款还在处理中。第二天退款成功。**假如系统连续两天都报 40 元，问题出在哪儿？** 我们借三个项目的判分办法，把它拆成三道可以分别验证的题。

下方源码链接都固定到这次读过的版本。零售题是我们自己的迁移示例。上游实际跑过的范围见文末。

## 1. FDE-Bench · 它问到了吗？又照做了吗？

**先打开[任务条件表](https://github.com/baidubce/FM-Agent/blob/f3d8d7ab8e1847243aecf7b2f48cc37d9d81391a/FDE-Bench/README.md#L38-L57)。** 同一个模型做同一道题，先只给初始需求和数据（Hidden），再允许它向客户追问且要求先澄清（Interact-Req），最后一开始就给完整需求（Full）。各组独立运行。完整需求组仍答错，继续追查执行和交付。能追问的一组答对了，也要看它实际问了什么。

1. [模拟客户](https://github.com/baidubce/FM-Agent/blob/f3d8d7ab8e1847243aecf7b2f48cc37d9d81391a/FDE-Bench/harness/clarify/answerer.py#L95-L111)读初始需求和完整业务说明。[澄清评委](https://github.com/baidubce/FM-Agent/blob/f3d8d7ab8e1847243aecf7b2f48cc37d9d81391a/FDE-Bench/harness/clarify/score.py#L788-L831)另读私有考点与问答记录。先检查客户能否回答每个考点，避免出一道谁都问不出来的题。
2. [问题计分](https://github.com/baidubce/FM-Agent/blob/f3d8d7ab8e1847243aecf7b2f48cc37d9d81391a/FDE-Bench/harness/clarify/score.py#L178-L207)看两个分母。覆盖率看问到的关键点占全部关键点多少，精确率看相关问题占所提问题多少。判题全部失败时这两项未定义。交付另判，案例 040 先验[完整性和约束](https://github.com/baidubce/FM-Agent/blob/f3d8d7ab8e1847243aecf7b2f48cc37d9d81391a/FDE-Bench/case/040_frailty_cohort_analysis/tests/evaluator.py#L91-L145)，再按[参考表现评质量](https://github.com/baidubce/FM-Agent/blob/f3d8d7ab8e1847243aecf7b2f48cc37d9d81391a/FDE-Bench/case/040_frailty_cohort_analysis/tests/evaluator.py#L153-L174)。

**换成退款题。** 把“待处理退款扣不扣”留给客户回答。另设一个反例，系统问到了、客户说只扣成功退款、程序却把两种状态都扣了。澄清可以得分，第一天的交付仍然失败。要查清规则有没有用上，可以只换客户的答案、保持数据不变，看结果会不会跟着变。

**试着考考判卷程序。** 我们在临时目录单独调用案例 040 的文件评分器。参考文件 1,365 行，删掉末行后有效性从 1 变成 0。另从原文件出发，增加一个全新 ID，沿用首行组别，有效性和质量分仍都是 1。源码按原名单取数。对账时要预先约定“至少覆盖名单”还是“只允许名单内的订单”。若约定后者，缺行和多行都要测。这次附加探针未更改冻结的校准集。

## 2. FDE-Gym · 交付之后，比原来好多少？

**打开[工作区生成](https://github.com/deeplethe/fde-gym/blob/1d9ed027af7c8312bacb1abad1467c87a91c004b/harness/run.py#L348-L385)和[交付回放](https://github.com/deeplethe/fde-gym/blob/1d9ed027af7c8312bacb1abad1467c87a91c004b/harness/run.py#L494-L538)。** 开发者拿到任务说明、工作区和提问工具。评委复制交付物，另起模拟服务和独立状态。看[校园预约评分器](https://huggingface.co/datasets/DeepLethe/FDE-Gym-examples/blob/10fee70cdb7e4010ea9b301359550d930b0de267/cases/campus_booking/grader.py#L403-L440)，用户完成对话后，评委读取后端记录，逐个场景计分。

原样保留后台数据，82 个场景里就有 9 个达到目标，43 个未达成，30 个应办未办。按[该案例的分值](https://huggingface.co/datasets/DeepLethe/FDE-Gym-examples/blob/10fee70cdb7e4010ea9b301359550d930b0de267/cases/campus_booking/grader.py#L33-L43)合计为 −21，参考解锚点是 82。举例说，若一个无事故方案拿到 30 分，它补上了 51/103 的差距，约 49.5%。[计分代码](https://github.com/deeplethe/fde-gym/blob/1d9ed027af7c8312bacb1abad1467c87a91c004b/harness/run.py#L552-L572)把事故发生时的 `uplift` 限制在零或以下。有交互记录时还会扣除沟通成本，另报 `uplift_net`。

**换成退款题。** 用同一批订单比较旧 SQL、只记住第一天结果的程序和新交付。公开例子里的旧 SQL 从 230 元变成 225 元，正确总额从 160 元变成 155 元。**只查“少了 5 元”，错误查询也能过。** 再按订单核对金额，单列多算、漏算和人工复核次数。这批题已经公开，最终验收要换独立保留的订单。

## 3. WorkArena · 它说完成了，后台留下了什么？

**打开[硬件采购任务](https://github.com/ServiceNow/WorkArena/blob/e885130962f61fb64ac305497996a46cfc7d18f0/src/browsergym/workarena/tasks/service_catalog.py#L336-L361)。** 用户能看到需要购买的物品、数量和选项。[验收器](https://github.com/ServiceNow/WorkArena/blob/e885130962f61fb64ac305497996a46cfc7d18f0/src/browsergym/workarena/tasks/service_catalog.py#L531-L605)从页面地址取请求编号，然后到后台检查订单明细、数量和选项。未看到请求时可以暂时得到零奖励、任务仍继续。这与明确下错单的终局不同。

- [环境示例](https://github.com/ServiceNow/WorkArena/blob/e885130962f61fb64ac305497996a46cfc7d18f0/README.md#L106-L144)用 `reset()` 开始。演示里的 `cheat()` 是已知解，测 Agent 要让它通过 `env.step()` 行动。[清理函数](https://github.com/ServiceNow/WorkArena/blob/e885130962f61fb64ac305497996a46cfc7d18f0/src/browsergym/workarena/tasks/service_catalog.py#L520-L529)删除记录到的请求。下一轮应另查初始状态，尤其是超时或重复提交后。
- 对照[知识库任务](https://github.com/ServiceNow/WorkArena/blob/e885130962f61fb64ac305497996a46cfc7d18f0/src/browsergym/workarena/tasks/knowledge.py#L216-L243)，它只在最后一条助手消息里找可接受的答案片段。我们回放 1,000 条配置，肯定句和否定句各被接受 1,000 次。不同任务能提供的证据差别很大。

**换成退款题。** 在干净目录运行交付程序，记录实际读取的输入和本次产物，重新打开明细检查 0004 的 35 元。再故意留一份昨天的报表，今天让程序不写文件。若验收仍通过，说明它把上一次的产物算到了本次。

## 亲手复核

在仓库根目录运行。第一条复查模拟退款状态变化，第二条用本地已冻结的观察比较两个裁决核心，需要保留旧提交。

```bash
python3 -m unittest tests.test_data_contract.DataContractTest.test_settled_refund_requires_fresh_evidence
python3 -m benchmarks.replay --baseline historical
```

[原始评分入口的重跑方法](../benchmarks/README.md#recompute-the-source-observations)与[观测汇总](../benchmarks/panel.json)覆盖案例 040 文件评分、校园预约静止状态和知识库消息。在该文档的 `benchmarks/freeze.py` 命令后加 `--extra-probe` 可复现新增 ID 的对照，原评分面板保持不变。上游模拟客户对话、服务部署、浏览器采购和清理仅做源码阅读。这些数据不能推断实际 Agent 的成功率。
