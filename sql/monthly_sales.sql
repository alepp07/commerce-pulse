-- Delivered merchandise value by purchase month, not recognised accounting revenue.
WITH monthly AS (
    SELECT substr(ordered_at, 1, 7) AS month,
           COUNT(*) AS delivered_orders,
           SUM(item_units) AS delivered_units,
           SUM(item_value_cents) / 100.0 AS merchandise_value,
           SUM(item_value_cents) AS value_cents
    FROM order_summary WHERE status = 'delivered'
    GROUP BY substr(ordered_at, 1, 7)
), previous AS (
    SELECT *, LAG(merchandise_value) OVER (ORDER BY month) AS previous_value,
           LAG(month) OVER (ORDER BY month) AS previous_month
    FROM monthly
)
SELECT month, delivered_orders, merchandise_value,
       -- Round half cents up before converting to currency units.
       (value_cents / delivered_orders
        + CASE WHEN 2 * (value_cents % delivered_orders) >= delivered_orders THEN 1 ELSE 0 END)
       / 100.0 AS average_order_value,
       CASE WHEN previous_month = strftime('%Y-%m', date(month || '-01', '-1 month'))
            THEN ROUND(100.0 * (merchandise_value - previous_value) / NULLIF(previous_value, 0), 2)
       END AS month_over_month_pct,
       delivered_units,
       -- Split off whole units so only the remainder needs scaling before division.
       -- Round half up in integer hundredths, then convert once for the CSV.
       (100 * (delivered_units / delivered_orders)
        + (100 * (delivered_units % delivered_orders) + delivered_orders / 2) / delivered_orders)
       / 100.0 AS units_per_order
FROM previous ORDER BY month;
