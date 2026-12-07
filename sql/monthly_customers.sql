-- A buyer counts once per purchase month, even with multiple delivered orders.
WITH customer_months AS (
    SELECT DISTINCT customer_id, substr(ordered_at, 1, 7) AS month
    FROM orders
    WHERE status = 'delivered'
), purchase_history AS (
    SELECT month,
           strftime('%Y-%m', month || '-01', '-1 month') AS previous_month,
           LAG(month) OVER (PARTITION BY customer_id ORDER BY month) AS last_purchase_month
    FROM customer_months
), monthly AS (
    SELECT month, previous_month,
           COUNT(*) AS purchasing_customers,
           COUNT(CASE WHEN last_purchase_month IS NULL THEN 1 END) AS first_observed_customers,
           COUNT(last_purchase_month) AS returning_customers,
           COUNT(CASE WHEN last_purchase_month = previous_month THEN 1 END) AS retained_customers
    FROM purchase_history
    GROUP BY month, previous_month
)
SELECT m.month, m.purchasing_customers, m.first_observed_customers, m.returning_customers,
       p.purchasing_customers AS previous_month_customers,
       CASE WHEN p.month IS NOT NULL THEN m.retained_customers END AS retained_customers,
       ROUND(100.0 * m.retained_customers / p.purchasing_customers, 2) AS previous_month_retention_pct
FROM monthly m
-- Leave the comparison blank across gaps instead of using the last observed month.
LEFT JOIN monthly p ON p.month = m.previous_month
ORDER BY m.month;
