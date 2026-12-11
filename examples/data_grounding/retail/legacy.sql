-- Deliberately faulty existing query: two child relations multiply each other.
-- Uses the normalized tables so the experiment isolates the join-grain error.
SELECT o.order_id,
       SUM(l.amount_minor) AS gross_minor,
       SUM(COALESCE(r.amount_minor, 0)) AS refund_minor,
       SUM(l.amount_minor) - SUM(COALESCE(r.amount_minor, 0)) AS net_minor
FROM orders o
JOIN lines l ON l.order_id = o.order_id
LEFT JOIN refunds r ON r.order_id = o.order_id AND r.status = 'succeeded'
WHERE o.status = 'paid'
GROUP BY o.order_id
ORDER BY o.order_id;
