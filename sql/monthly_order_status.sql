-- Count each order once, using its purchase month and status in the input.
WITH monthly AS (
    SELECT substr(ordered_at, 1, 7) AS month,
           COUNT(*) AS total_orders,
           COUNT(CASE WHEN status = 'delivered' THEN 1 END) AS delivered_orders,
           COUNT(CASE WHEN status = 'shipped' THEN 1 END) AS shipped_orders,
           COUNT(CASE WHEN status = 'cancelled' THEN 1 END) AS cancelled_orders
    FROM orders
    GROUP BY substr(ordered_at, 1, 7)
)
SELECT month, total_orders, delivered_orders, shipped_orders, cancelled_orders,
       ROUND(100.0 * cancelled_orders / total_orders, 2) AS cancellation_pct
FROM monthly
ORDER BY month;
