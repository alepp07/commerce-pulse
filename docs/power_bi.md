# Power BI starter guide

This is a dashboard specification, not a finished report. Use the generated
sample CSVs first to verify the workflow; label the report **SYNTHETIC DEMO**.

1. Run the Python pipeline.
2. In Power BI Desktop, choose Get data → Text/CSV and import
   `artifacts/order_summary.csv`. Name the table `Orders`.
3. Set ID, region, and status fields to Text; date fields to Date;
   item_value_cents, item_units, and is_late to Whole number; delivery_days to Decimal number.
4. Add the following measures. Format Late Delivery Rate as Percentage.

```dax
Delivered Orders =
CALCULATE(COUNTROWS(Orders), Orders[status] = "delivered")

Delivered Merchandise Value =
DIVIDE(
    CALCULATE(SUM(Orders[item_value_cents]), Orders[status] = "delivered"),
    100
)

Average Order Value =
DIVIDE([Delivered Merchandise Value], [Delivered Orders])

Units per Order =
DIVIDE(
    CALCULATE(SUM(Orders[item_units]), Orders[status] = "delivered"),
    [Delivered Orders]
)

Late Delivery Rate =
DIVIDE(
    CALCULATE(SUM(Orders[is_late]), Orders[status] = "delivered"),
    [Delivered Orders]
)
```

## Page plan

| Page | Visuals | Question |
|---|---|---|
| Sales | Value/order-count/AOV cards, purchase-month trend, category value bar chart | What is driving sales value? |
| Customers | Repeat-purchase KPI and a monthly column chart of first observed and returning buyers | How many buyers come back in a later month? |
| Delivery | Late-rate card, regional rates with order counts, delivery-days chart | Where should delivery operations investigate? |

For category analysis, import `category_sales.csv` as a separate pre-aggregated
summary. Likewise, `repeat_customers.csv` is an observation-window summary.
For the customer chart, import `monthly_customers.csv` and stack
`first_observed_customers` and `returning_customers` by `month`. Their combined
height gives the distinct buyer count for that month.

Plot `previous_month_retention_pct` as a separate line by month on a 0–100
scale. Show `retained_customers` and `previous_month_customers` in the tooltip.
Retained buyers are already part of the returning group, so adding them to
the stack would count them twice. In the sample, January is blank and
February shows 100% (2 of 2 January buyers).

For a monthly status chart, stack the delivered, shipped, and cancelled
order counts from `monthly_order_status.csv`. Put `total_orders` in the
tooltip. In the sample, February's bar should total four even though the
sales report counts only two delivered orders.

Do not connect these summaries to the order table as if they contained order
rows. Their values will not respond to order-level date or region slicers.
Label them **full dataset** or keep them on separate pages. A later star model
will support consistent interactive filtering across all pages.

## Check category share displays

The category export includes `merchandise_value_share_pct` on a 0–100
scale. For a table, show it as a decimal number with two decimal places
and label the column **Share of delivered value (%)**.

| Category | Merchandise value | Share of delivered value (%) |
|---|---:|---:|
| Electronics | 200.00 | 67.80 |
| Home | 50.00 | 16.95 |
| Books | 45.00 | 15.25 |

These are expectations for the bundled synthetic sample. The category values
should sum to 295.00. If using a percentage-formatted field instead, divide
the exported share by 100 first: 67.80 becomes 0.6780, displayed as 67.80%.
Keep null shares blank when total merchandise value is zero.

A top-category filter hides rows without recalculating the exported shares.
Label the visual **Share of full-dataset delivered value**; the visible
shares need not sum to 100%. Order-level slicers do not change this summary.

## Preserve missing delivery values

Keep blank `delivered_at`, `is_late`, and `delivery_days` values as null when
preparing the imported table. Shipped and cancelled orders have no completed
delivery, so filling these blanks with zero would make them look like
same-day, on-time deliveries.

| Field | Zero means | Blank means |
|---|---|---|
| is_late | A delivered order arrived on or before its estimated date | The order is not delivered |
| delivery_days | A delivered order arrived on its purchase date | The order is not delivered |

For the bundled sample, O004 and O005 should have blank values in both numeric
delivery fields. O003 should have `is_late = 0` because it arrived exactly on
its estimated date. Use a delivered-status filter for delivery charts, and
retain blanks when a rate has no eligible orders; an undefined rate is
different from a measured 0% late rate.

## Validate the sample dashboard

Use the bundled synthetic data and clear all filters first. The five measures
above should produce these values:

| Filter on Orders[ordered_at] | Delivered Orders | Delivered Merchandise Value | Average Order Value | Units per Order | Late Delivery Rate |
|---|---:|---:|---:|---:|---:|
| All dates | 4 | 295.00 | 73.75 | 1.50 | 25% |
| January 2025 | 2 | 180.00 | 90.00 | 2.00 | 50% |
| February 2025 | 2 | 115.00 | 57.50 | 1.00 | 0% |

Values use demo currency units. Apply the month filter to the `Orders` table
to check that the cards respond together. These expectations are fixture
checks, not business findings.

The imported `Orders` table should contain six rows, including the shipped
and cancelled orders; the measures count only the four delivered orders.
If a delivered-order card shows six, check that it uses `Delivered Orders`
rather than an unfiltered row count. If the value card shows 29,500, check the
division by 100 in the merchandise-value measure.

The SQL growth export stores percentage points (for example -36.11), whereas
the DAX rate is a fraction (0.5). Do not apply percentage formatting directly
to the SQL percentage-point columns without dividing by 100.

After importing real data, add a date dimension, extraction date, meaningful
currency labels, source attribution, and screenshots. Document nulls and small
samples. Never invent findings or claim the fixture demonstrates real trends.
