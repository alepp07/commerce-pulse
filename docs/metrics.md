# Metric definitions

| Metric | Definition | Caveat |
|---|---|---|
| Delivered merchandise value | Sum of quantity × unit price for delivered orders, divided by 100 | Excludes shipped/cancelled orders; not accounting revenue |
| Average order value | Delivered merchandise value / delivered order count | Order grain, not item grain |
| Units per order (basket size) | Sum of quantities on delivered orders / delivered order count | Includes free units; an order with multiple lines counts once |
| Month-over-month growth | (Current value − previous value) / previous value × 100 | Null if prior calendar month is absent or value is zero |
| Cancellation rate | Cancelled orders / all orders placed in the month × 100 | Uses the status recorded in the input; shipped orders are included in the denominator |
| Late delivery rate | Delivered orders with actual delivery date after estimated date / delivered orders × 100 | Delivery on the estimated date is on time |
| Average delivery days | Mean calendar-day difference between purchase and actual delivery for delivered orders | Not working days |
| Average days late | Mean calendar days past the estimated date among late deliveries in a region | Blank if no deliveries were late |
| Repeat customer rate | Customers with at least two delivered orders / customers with at least one × 100 | Observation-window metric, not cohort retention |
| Previous-month retention | Buyers active in both months / buyers active in the previous calendar month × 100 | Blank without a previous month of delivered purchases |
| Category units | Sum of item quantities for delivered orders | Not the number of order lines |

Monthly grouping uses the purchase date. Historical totals can change when
previously shipped orders become delivered. The latest month may be incomplete;
check the source extraction date before comparing months.

Category order counts are not additive across categories: one order can contain
multiple categories. All-customer repeat purchase rate should not be interpreted
as retention without acquisition cohorts and comparable follow-up periods.
Small regional samples are unstable; show denominators beside percentages.

The SQL uses SQLite-specific date expressions. A PostgreSQL migration must adapt
those expressions and re-run metric tests; these scripts are not claimed to be
portable without modification.

## Reading the sample monthly sales report

| Purchase month | Delivered orders | Delivered units | Units per order | Merchandise value | Average order value | Change in merchandise value |
|---|---:|---:|---:|---:|---:|---:|
| January 2025 | 2 | 4 | 2.00 | 180.00 | 90.00 | — |
| February 2025 | 2 | 2 | 1.00 | 115.00 | 57.50 | −36.11% |

In the synthetic sample, delivered order count held steady while merchandise
value fell by 65.00. January's two orders contained three units and one unit;
February's two deliveries contained one each, worth 15.00 and 100.00. Its shipped
and cancelled orders do not enter either the count or the value. January's
growth field is blank because the sample has no December comparison.

To calculate basket size across several months, divide the sum of
`delivered_units` by the sum of `delivered_orders`. Averaging the monthly
`units_per_order` gives equal weight to months with different order counts.

The export rounds average order value and units per order to two decimal
places, with exact ties rounded up. For example, orders worth 1.00 and 1.01
average 1.005, reported as 1.01. Use the original merchandise total when
combining months: multiplying that rounded average by two would give 2.02
instead of the actual 2.01.

## Missing months and zero-value months

The monthly sales report emits a row only when a purchase month contains at least
one delivered order. A month containing only shipped or cancelled orders is
absent. A month with delivered orders whose items are all free appears with
zero merchandise value and zero average order value.

`monthly_order_status.csv` includes every month with at least one purchase,
even if none were delivered. In the synthetic February sample, two of four
orders were delivered, one was shipped, and one was cancelled, giving a
cancellation rate of 25%. This groups cancellations by **purchase date**;
the input contains no cancellation timestamp. For a rate across several
months, divide total cancelled orders by total orders across those months.

The growth calculation compares consecutive calendar months only:

| Previous calendar month | Current month | Growth result |
|---|---|---|
| Missing | Has delivered orders | Blank, even if an older month exists |
| Value is zero | Has delivered orders | Blank because the denominator is zero |
| Positive value | Delivered value is zero | −100% |
| Positive value | Same positive value | 0% |

For example, January and March rows with no February row do not produce
a March month-over-month rate. Do not fill a blank growth rate with 0%;
that would imply a measured absence of change. If a chart needs every
calendar month, add a calendar axis while preserving the distinction between
an absent report row and a delivered month with zero value.

## Combining groups correctly

Recalculate rates and averages from their totals when combining regions or
months. A simple average of the displayed percentages gives small groups the
same weight as large groups.

For illustration, if one region has 1 late order out of 2 deliveries and
another has 1 out of 8, the overall late rate is `100 × (1 + 1) / (2 + 8) = 20%`.
Averaging the regional rates, 50% and 12.5%, would incorrectly give 31.25%.
These numbers are illustrative, not results from the included sample.

Calculate the overall delivery rate directly from the order-level view:

```sql
SELECT COUNT(*) AS delivered_orders,
       COALESCE(SUM(is_late), 0) AS late_orders,
       ROUND(100.0 * SUM(is_late) / NULLIF(COUNT(*), 0), 2) AS late_delivery_pct
FROM order_summary
WHERE status = 'delivered';
```

With no delivered orders, the counts are zero and the rate is null.
For combined average order value, divide total merchandise value by total
delivered orders. For average delivery days, average the order-level
`delivery_days` values; combining rounded regional averages can lose precision.

## Interpreting delivery performance

The delivery report includes completed deliveries only. A shipped order whose
estimated date has passed is excluded, so this report does not measure the
current overdue backlog. Regions with no delivered orders are absent rather
than shown with a 0% late rate.

Delivery duration and lateness answer different questions. For illustration,
an order purchased on 1 January, estimated for 5 January, and delivered on
4 January takes three calendar days and is on time. If its estimate were
3 January instead, the same three-day delivery would be late. Compare both
metrics before concluding that one region delivers faster or meets promises
more reliably.

In the synthetic sample, 1 of the North region's 2 deliveries was late:
it was due on 15 January and arrived on 17 January. North therefore has a
50% late rate and `average_days_late` of 2. Central has a 0% late rate
and a blank average because no deliveries there were late.

The region comes from the customer record, and the model has no carrier or
warehouse field. Regional differences alone cannot identify which carrier or
warehouse caused a delay. Use the delivered-order counts to assess how much
evidence supports each comparison.

## Reading category ranks

The category report ranks delivered merchandise value from highest to lowest.
Equal values share a rank, and the next distinct value receives the next
consecutive rank (`DENSE_RANK`). For example, illustrative values of 100, 100,
and 50 produce ranks 1, 1, and 2. Category names determine display order
within a tie; they do not break the tie.

A filter such as `value_rank <= 3` can therefore include more than three
categories. Label it as the top three value ranks if ties are retained.
Categories with no delivered items are absent from this report. A category
whose delivered items are all free appears with zero merchandise value.

The `merchandise_value_share_pct` column shows each category’s delivered
merchandise value as a percentage of the total across all categories. For
example, 30 out of 120 is reported as `25.0`, meaning 25%. Filtering the
export to the top ranks keeps that original denominator. Shares are rounded
to two decimal places, so their sum can differ slightly from 100%.
If the total value is zero, every share is null; if only one category has
zero value and the total is positive, that category’s share is 0%.

## Repeat customers across time windows

Recompute repeat purchase from individual orders when combining periods.
Neither monthly customer counts nor monthly repeat rates can be added or
averaged to obtain the full-window result, because the same customer can
appear in more than one month.

For example, a customer with one delivered order in January and one in
February is not a repeat purchaser within either month, but is a repeat
purchaser across January and February together. If this is the only customer,
each month's rate is 0%, while the combined rate is 100%.

The current `repeat_customers.sql` query uses all supplied orders and has no
date filter. To analyse a specific purchase window, filter `ordered_at`
inside the `purchases` CTE before grouping by customer. Record the window
alongside the result. Orders outside that window do not contribute to the
two-order threshold, so this does not measure lifetime repeat purchasing.

## First observed and returning buyers by month

`monthly_customers.csv` counts each buyer once per purchase month, using
`ordered_at` on delivered orders. In the buyer's earliest such month in the
input they count as `first_observed_customers`, even if they order twice that
month. In each later month in which they buy, they count as
`returning_customers`, even after a gap. The two counts add up to
`purchasing_customers` for the month. Months without delivered orders are omitted.

In the synthetic sample, both January buyers are first observed; the same two
buy in February, so both are returning. First observed does not mean newly
acquired: a buyer may have purchased before the input history starts. Do not
sum monthly buyer counts to get distinct buyers across several months.

## Retention from the previous calendar month

In `monthly_customers.csv`, `previous_month_customers` counts distinct buyers
with a delivered purchase in the previous calendar month. Of those buyers,
`retained_customers` counts how many bought again in the current month.
`previous_month_retention_pct` divides the second count by the first and
multiplies by 100. Three December buyers and one who buys again in January
give January retention of 33.33%, even if that buyer places several orders.

A buyer who skips January and comes back in February is returning but does
not count toward February retention. If both months have buyers but none
overlap, the rate is 0%. If the prior month is absent, all three comparison
fields are blank. A partial current month can understate retention.
