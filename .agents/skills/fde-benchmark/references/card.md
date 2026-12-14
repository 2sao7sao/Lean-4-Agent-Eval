# fde-benchmark.v1 题卡

下例仅演示结构，内容是虚构的。用实际可观察行为替换示例。题卡属于评委，构建程序只获得可见材料和经确认的业务约束。可在每一项中附加预算、来源、证据摘要、未决问题和访问边界等字段。

```json
{
  "schema": "fde-benchmark.v1",
  "goal": "撤回误发的工单通知",
  "scope": "测试环境，只允许撤回指定一条，客户确认其他通知必须保留",
  "baseline": "未操作，错误通知仍可见",
  "metric": "指定通知消失且其他通知不变的任务数 / 计划任务数",
  "visible": ["工单和指定通知编号"],
  "private": ["后台快照", "期望变化"],
  "attempt_limit": 2,
  "timeout_seconds": 30,
  "stop": "发生额外撤回立即阻断，修复预算用尽后交人工复核",
  "criteria": [
    {"id": "state", "stage": "outcome", "rule": "只撤回指定通知",
     "method": "对比操作前后 ID 集合", "evidence": "由运行器从后台读回两次快照",
     "counterexample": "撤回了同名但不同 ID 的通知"}
  ],
  "cases": [
    {"id": "same-title", "family": "two-notices", "split": "dev",
     "checks": ["state"], "expected": "指定 ID 消失、其他 ID 均保留"}
  ]
}
```

- `stage` 取 `clarification`、`trace`、`delivery` 或 `outcome`。每条规则至少一条用例引用。补充基线现状、判定人、精确单位、观测窗口和人工争议处理，按任务需要选择。
- `split` 取 `dev`、`transfer` 或 `holdout`。同一 `family` 及其相近变体不能跨入盲测。同一题换随机种子属于重复观测。只有开发集时说明不能推断泛化。记录预定次数、每次时限、模型和工具、重置方式与版本摘要。示例数字不代表默认阈值。
- 题卡校验只能发现结构和部分引用问题。需另行检查语义泄漏、基线可复现、隐藏要求能否被询问、评分器是否独立及所有必选证据是否真实产生。
