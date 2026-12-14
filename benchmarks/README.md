# Did the evaluator improve?

[中文实验结果](../docs/experiment-log.zh.md#iteration) · [English results](../docs/experiment-log.md#iteration) · [项目手记](../docs/journey/04-same-score.md)

A scorer gave full credit for both “The answer is X” and “The answer is **not** X”. Requiring an exact answer caught the second case and sent the first one to review. **Both policies matched 6 of 7 WorkArena controls.** The changed decisions matter more than the total.

## Run the offline comparison

Use Python 3.10+ from the repository root. The default command reads only local aggregates. It does not need credentials, upstream code, Lean or a model.

```bash
python3 -m benchmarks.replay
python3 -m benchmarks.replay --baseline historical
python3 -m benchmarks.replay --out reports/v1.json
# After changing the evaluator, use a new path for the new snapshot.
python3 -m benchmarks.replay --baseline reports/v1.json --out reports/v2.json
python3 -m benchmarks.trend reports/v1.json reports/v2.json
```

The historical comparison needs Git history containing [bb562c8](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/bb562c8). It loads that revision's hash-checked `verdict.py` with today's adapter, inputs and targets. One old negative receipt and two receipts assigned to the wrong check now give `unknown`. These three controls cover two fixes. They are correlated and were designed after inspection.

| Local control family | Old core | Current core | Question the control asks |
| --- | ---: | ---: | --- |
| FDE-Bench | 5/7 | 7/7 | Does a valid or invalid file affect the right requirement and contract? |
| FDE-Gym | 5/6 | 6/6 | Does final state satisfy the goal? If a trace is required, is it present? |
| WorkArena | 6/7 | 6/7 | Is there enough evidence for the short answer? |

The [20 labels](controls.json) are local calibration targets. The same outcome class counts once regardless of how many source rows produced it. `@` marks a local intervention on evidence. An absent trace cannot validate a required action. A nonterminal reward of zero leaves the answer open. The optional `--policy reward` ablation trusts positive rewards. The default `exact` also requires the whole assistant response to match a listed answer after case and whitespace normalization. It abstains on both sentence forms. It cannot interpret negation.

A regression takes precedence over gains, including a newly unsafe pass on an unresolved item. The command exits 1 if a regression appears in the latest transition. A stable known gap stays visible in `unresolved`. Comparing different panels, dropping a row, duplicating an ID or changing a target raises an error. Inspect `transitions` for every changed verdict. Keep old results for audit. Review changes to [current.json](current.json) separately from the code being evaluated.

CI runs the frozen comparison and saves the snapshot and summary as `calibration-<commit>`. To trace a sequence, download successive snapshots, give them distinct paths and pass them to `benchmarks.trend` in release order. CI does not fetch upstream tasks.

## Recompute the source observations

[Source pins and file hashes](sources.json) · [Aggregate panel](panel.json) · [Local replay code](freeze.py)

| Source | Exact slice and execution | Excluded |
| --- | --- | --- |
| [Baidu FM-Agent / FDE-Bench](https://github.com/baidubce/FM-Agent/tree/f3d8d7ab8e1847243aecf7b2f48cc37d9d81391a/FDE-Bench) | Case 040, official file evaluator, reference CSV and four temporary edits. Only validity feeds the controls. | Customer dialogue, hidden clarification coverage, other cases |
| [DeepLethe FDE-Gym](https://github.com/deeplethe/fde-gym) · [public example](https://huggingface.co/datasets/DeepLethe/FDE-Gym-examples) | `campus_booking`, official `judge` on unchanged seeded state. The 82 scenarios share one environment. | Live services, conversations, generated application and deployment |
| [ServiceNow WorkArena](https://github.com/ServiceNow/WorkArena/blob/e885130962f61fb64ac305497996a46cfc7d18f0/src/browsergym/workarena/tasks/knowledge.py) | Unmodified `KnowledgeBaseSearchTask.validate` method extracted by AST. Five message forms on 1,000 configurations. | Browser, navigation, live [ServiceNow instance](https://huggingface.co/datasets/ServiceNow/WorkArena-Instances) |

Review upstream terms including [FDE-Bench case data](https://github.com/baidubce/FM-Agent/blob/f3d8d7ab8e1847243aecf7b2f48cc37d9d81391a/FDE-Bench/LICENSE-DATA) and [FDE-Gym examples](https://huggingface.co/datasets/DeepLethe/FDE-Gym-examples). Keep source data, answer keys, and temporary variants local and outside the agent workspace. Only aggregate observations and hashes are committed. The opt-in rebuild executes third-party code. Use a disposable environment without credentials. A Python venv isolates dependencies only.

```bash
python3.12 -m venv reports/calibration-env
P=reports/calibration-env/bin/python
"$P" -m pip install numpy==1.26.4 pandas==2.3.2
"$P" -I -B benchmarks/freeze.py --fetch
"$P" -I -B benchmarks/freeze.py
```

The first invocation downloads missing files and checks their SHA-256 before loading any scorer. The second uses the cache only. Both check the result against `panel.json`. A mismatch stops the run. Use `--out reports/proposed-panel.json` for a separate review. Never compare releases across a changed panel without replaying both on it.

## Compare independently scored runs

Use this path when real trials exist. It only compares submitted records. It cannot acquire a ServiceNow instance, run a model, verify claimed hashes against private systems, or turn an aggregate reward into a trusted label.

1. Freeze a UTF-8 protocol before running. Choose `evaluator` to replay the same independently captured outputs through different judges. Choose `agent` to change the agent under a frozen `grader` instead of `agent_outputs`. Store 64-character lowercase SHA-256 values for every pin. The task manifest should include source revisions, task IDs and seeds. The budget includes tool, model and time limits.
2. Assign entire tasks to development or holdout before inspecting results. Reserve new holdouts after viewing failures. Keep all attempted seeds, including missing evidence (`unknown`) and execution errors (`error`). Assign one expected verdict to each task, seed and stage. For agent success use `pass` as the target. Keep native quality and KPI values separately.
3. Use the SHA-256 of the exact protocol file bytes as `panel` in each snapshot. Supply the same row IDs and labels with each version. `version` should identify the component that changed. The ordered comparison reports fixes, losses and reopened defects by suite, split and stage. Repeated seeds are paired observations of the same task.

Protocol shape with abbreviated hashes below. Stages are `clarification`, `trace`, `delivery` and `outcome`.

```json
{
  "track": "evaluator",
  "pins": {
    "tasks": "…", "environment": "…", "budget": "…",
    "rubric": "…", "agent_outputs": "…"
  },
  "attempts": {
    "a1": {"source": "fde-bench", "task": "example", "seed": 1,
           "split": "holdout", "stage": "delivery", "expected": "fail"}
  }
}
```

One illustrative snapshot with an incorrectly accepted delivery.

```json
{
  "schema": "paired-trials-v1", "panel": "…", "version": "v0",
  "rows": {"a1": {"expected": "fail", "actual": "pass"}}
}
```

```bash
python3 -m benchmarks.trend --protocol reports/plan.json reports/r0.json reports/r1.json reports/r2.json
python3 -m unittest tests.test_benchmarks
```

[Tests](../tests/test_benchmarks.py) use synthetic histories to verify that a fix can reopen and a gain on development tasks cannot hide a loss on held-out tasks. No real-agent history has been collected yet.
