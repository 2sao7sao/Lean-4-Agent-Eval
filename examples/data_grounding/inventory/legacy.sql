-- Stock after posted inbound deliveries. A box contains 12 pieces.
SELECT i.sku, CAST(i.opening AS INTEGER) AS opening_qty,
       COALESCE(SUM(r.boxes * 12), 0) AS received_qty,
       i.opening + COALESCE(SUM(r.boxes * 12), 0) AS closing_qty
FROM items i
LEFT JOIN receipts r ON r.sku_ref = i.sku AND r.state = 'posted'
GROUP BY i.sku, i.opening;
