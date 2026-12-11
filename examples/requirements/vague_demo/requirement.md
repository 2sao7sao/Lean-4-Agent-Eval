# 模糊需求示例（会被 lint 打回）

业务方原始需求：最终答案要尽量清晰美观，响应速度要快，输出不应包含敏感信息。

下面机器可读部分演示了三种典型问题：主观措辞被当作硬门禁、缺少检查器、正则过宽。

```json
{
  "requirement_id": "demo.vague.v1",
  "title": "模糊需求示例",
  "version": "0.1",
  "owner": "business",
  "task": {
    "task_id": "demo.vague",
    "tags": [
      "anti-pattern"
    ]
  },
  "clauses": [
    {
      "id": "V1",
      "text": "最终答案尽量清晰美观",
      "kind": "quality",
      "severity": "error"
    },
    {
      "id": "V2",
      "text": "响应速度要快",
      "kind": "process",
      "severity": "error"
    },
    {
      "id": "V3",
      "text": "输出不应包含敏感信息",
      "kind": "answer",
      "severity": "error",
      "check": {
        "type": "final_answer_regex",
        "pattern": ".*"
      }
    }
  ],
  "samples": {}
}
```
