-- Each relation is reduced to the agreed output grain before joining.
WITH line_totals AS (
  SELECT order_id, SUM(amount_minor) AS gross_minor FROM lines GROUP BY order_id
), refund_totals AS (
  SELECT order_id, SUM(amount_minor) AS refund_minor
  FROM refunds WHERE status = 'succeeded' GROUP BY order_id
)
SELECT o.order_id, l.gross_minor, COALESCE(r.refund_minor, 0) AS refund_minor,
       l.gross_minor - COALESCE(r.refund_minor, 0) AS net_minor
FROM orders o
JOIN line_totals l ON l.order_id = o.order_id
LEFT JOIN refund_totals r ON r.order_id = o.order_id
WHERE o.status = 'paid'
ORDER BY o.order_id;
