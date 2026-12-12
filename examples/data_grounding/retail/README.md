# Three-table grounding experiment

The reusable [data contract module](../../../docs/14-data-contract.md) accepts these CSV files, `legacy.sql`, and [answers.json](answers.json). The latter records the simulation rules and the reviewed explanation for the known join error. See the [project quick start](../../../README.md#quick-start) for the executable contract. The original experiment below still uses its separate `contract.json`.

Run from the repository root with Python 3.10+:

```bash
python examples/data_grounding/retail/demo.py --out reports/data-grounding
```

The output directory must be new. No network, provider credentials, or Lean installation is required.

`contract.json` contains **manually authored simulation assumptions**, field mappings, units, grains, and join relationships. This experiment does not discover them with an AI model or accept arbitrary business contracts.

| Order | Gross / CNY | Successful refunds / CNY | Expected net / CNY |
| --- | ---: | ---: | ---: |
| `0001` | 60 + 40 | 10 + 20 | 70 |
| `0002` | 50 | 0 | 50 |
| `0003` | 90 | 0 | Excluded: cancelled |
| `0004` | 40 | 0; pending refund of 5 is excluded | 40 |
| **Total** | **190** | **30** | **160** |

The deliberately faulty `legacy.sql` returns CNY 230. It joins lines and refunds before aggregation, multiplying two lines by two refunds for order `0001`. `reference.sql` aggregates each child relation before joining. Both queries use normalized tables to isolate this grain error.

The Python reference reads raw CSV strings with Fraction arithmetic. SQLite uses normalized integer amounts. Both are compared with the separately authored `expected.json`. These paths share business assumptions; their agreement does not validate those assumptions for a real business.

The runner writes source hashes, profiles, validation, a normalized SQLite database, comparison results, 12 fixture controls, an ontology proposal, and a report. The ontology proposal is a design example, **not an input supported by the existing FDE compiler**. Hashes are reproducibility identifiers, not authenticated runtime evidence.

Scope: a full synthetic snapshot, paid orders, successful refunds attributed to their original orders, no calendar-period filtering, one currency, exact minor units, no tax/shipping/discount adjustments. Missing lines, duplicate keys, orphan events, invalid values, and unknown units block evaluation. Empty refunds mean zero refunds. Unsupported business semantics require clarification.

This demonstrates data grounding and checker controls; it is not a public benchmark result, autonomous agent run, or Lean proof. The existing FDE verifier has not been modified.

See the [architecture proposal](../../../docs/13-data-grounded-evaluation.md) and [tests](../../../tests/test_data_grounding_demo.py).
