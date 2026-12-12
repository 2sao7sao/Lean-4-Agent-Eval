# Inventory receipts

Each item has an opening count in pieces. Only posted receipts add stock, with 12 pieces per box. The fixture assumes no outbound movements. The legacy query reads raw columns. The contract converts boxes to pieces and aggregates receipts by item.

| SKU | Opening | Posted boxes | Closing |
| --- | ---: | ---: | ---: |
| A001 | 15 | 3 | 51 |
| B008 | 6 | 0 | 6 |
| C010 | 0 | 0 | 0 |

B008 has a pending receipt. C010 has none. Both must appear in the output.

Run from the repository root with a new output directory.

```bash
python -m lean_eval data-contract build \
  --csv-dir examples/data_grounding/inventory \
  --legacy-sql examples/data_grounding/inventory/legacy.sql \
  --answers examples/data_grounding/inventory/answers.json \
  --out reports/inventory-ready

python -m lean_eval data-contract check \
  --bundle reports/inventory-ready \
  --candidate examples/data_grounding/inventory/expected.json
```

Omit `--answers` and choose a separate output directory to inspect proposed relationships and questions. Expect exit 2 until the business rules are supplied. [Guide](../../../docs/14-data-contract.md)
