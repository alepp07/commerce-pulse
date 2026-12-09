# CommercePulse

**E-commerce sales and delivery analytics with Python and SQL.**

CommercePulse turns order-level CSV data into validated tables and repeatable
reports answering six questions:

- How do monthly sales value, average order value, and units per order change?
- Of the orders placed each month, how many are delivered, shipped, or cancelled?
- Which product categories contribute the most merchandise value?
- Where are late deliveries most common?
- What share of purchasing customers place more than one delivered order?
- How many buyers are new to the data, and what share of last month's buyers came back?

## Current status

Working foundation: a dependency-free Python loader, SQLite database, six SQL
analyses, CSV exports for Power BI, and automated tests. The included 20-row
fixture is **synthetic demonstration data**, not evidence about a real business.
A real-data adapter, PostgreSQL deployment, and a finished Power BI dashboard
are planned; they are not implemented yet.

## Quick start

Install Python 3.11 or newer. From a terminal:

```bash
git clone https://github.com/alepp07/commerce-pulse.git
cd commerce-pulse
python src/commerce_pulse/pipeline.py
python -m unittest discover -s tests -v
```

On systems where Python is named `python3`, use that command instead.
No API keys, cloud account, or third-party Python packages are required.

The pipeline creates these local files in `artifacts/`:

| File | Purpose |
|---|---|
| `commerce.sqlite` | Validated relational database and order-level view |
| `monthly_sales.csv` | Delivered order count, merchandise value and growth, average order value, total units, and units per order |
| `monthly_order_status.csv` | All orders by purchase month, with counts for each status and the percentage cancelled |
| `category_sales.csv` | Category value ranking and units sold |
| `delivery_performance.csv` | Late delivery rate, average delivery time, and average days late among late deliveries by region |
| `repeat_customers.csv` | Repeat purchase rate across the observation window |
| `monthly_customers.csv` | First observed and returning buyers, plus the count and percentage of last month's buyers who came back |
| `order_summary.csv` | One row per order, ready for Power BI |
| `run_manifest.json` | UTC generation time, input location, row counts, purchase dates, order status counts, and sample-data flag |

To load your own data, prepare the four CSVs using the exact column contract
in [the data dictionary](docs/data_dictionary.md). To check them before
refreshing reports, run:

```bash
python src/commerce_pulse/pipeline.py --input data/raw --validate-only
```

This checks the rows and their relationships in a temporary database. It exits
with a nonzero status if validation fails and leaves the output folder untouched
whether the check passes or fails. To generate the reports, run:

```bash
python src/commerce_pulse/pipeline.py --input data/raw --output artifacts
```

Raw data and generated reports are ignored by Git. The schema requires one
currency per dataset. Use integer cents rather than floating-point prices.
The loader validates and inserts one CSV row at a time, so a whole input file
doesn't need to fit in memory. An invalid row stops the import.
Each successful run rebuilds the database; it does not append duplicate records.
The pipeline prepares the database, CSVs, and manifest in a temporary folder
before replacing any files from the previous run. If validation or a report
query fails, the previous run stays intact. Allow disk space for both runs.

## Check a report run

After the pipeline finishes successfully, inspect its manifest before refreshing
a dashboard:

```bash
python -m json.tool artifacts/run_manifest.json
```

Use your chosen output folder if you passed a different `--output` path.

| Field | What it tells you |
|---|---|
| `generated_at_utc` | When report generation finished, in UTC; this is not the source data's extraction date. |
| `source` | The absolute input folder used for the run. |
| `loaded_rows` | Validated row counts for each of the four source tables; compare these with your expected input counts. |
| `order_coverage.first_purchase_date`, `order_coverage.last_purchase_date` | Earliest and latest observed purchase dates across all orders, including shipped and cancelled orders. |
| `order_coverage.orders_by_status` | Order counts for delivered, shipped, and cancelled. An absent status has a count of zero. |
| `reports` | Names of the generated CSV reports, without file extensions. |
| `synthetic_sample` | Whether the input path matches the bundled sample folder. A copied sample can produce `false`; this flag does not verify real-world provenance. |

The sample spans 1 January to 10 February 2025. Four of its six orders were
delivered, so four contribute to the sales reports. These dates describe the
purchases in the input; they do not establish that either month is complete.

Run one pipeline process at a time. During publication it removes the old
manifest, replaces the database and CSVs one file at a time, and publishes the
new manifest last. If a file is locked or the process stops during this step,
the folder can contain files from different runs. If the manifest is missing,
rerun the pipeline before refreshing your dashboard. After a generation error,
an existing manifest still describes the previous successful run. Track the
source extraction date separately when loading real data.

To check the monthly sales export against the same validated input, run:

```bash
python src/commerce_pulse/reconcile.py --input data/sample --report artifacts/monthly_sales.csv
```

Replace the paths if you used your own data or output folder. The checker
reads `orders.csv` and `order_items.csv` directly. For each purchase month it
checks delivered order count, merchandise value, average order value,
delivered units (including free items), and units per order. It reads no
SQLite tables and writes no files.
The bundled sample has four delivered orders, six units, and 295.00 in
merchandise value across two months.

The checker requires order counts and merchandise values. It reports skipped
checks if an older export omits `average_order_value` or both basket columns.
If only one basket column is present, it rejects the incomplete report.
Exit code `0` means every checked metric matched. Code `1` lists
differences by month, including missing or unexpected months; `2` means a
file could not be read or parsed (for example, a duplicate report month).
This checks the normalized CSVs against the export; any upstream source
mapping still needs its own checks.

## Troubleshooting imports

For duplicate keys and missing references, look for the input record below
the SQLite error. For example, `Input record: order_items.csv:4` points to
the item ending on line 4. Check its order and product IDs against
`orders.csv` and `products.csv` if the error mentions a foreign key.
Line numbers include the header, blank lines, and newlines inside quoted fields.

| Error or symptom | What to check |
|---|---|
| `FileNotFoundError` for an input CSV | The input folder must contain `customers.csv`, `products.csv`, `orders.csv`, and `order_items.csv`. Relative `--input` paths are resolved from your current terminal directory. |
| `expected columns` | Match the sample header names **and their order**. Extra columns are not accepted. |
| `missing required value` or `malformed CSV row` | Check the reported file and line for blank required fields, missing columns, or unquoted commas. |
| `unexpected end of data` or a CSV quoting error | Check for an unclosed quoted field or text after a closing quote. Use double quotes around fields containing commas or line breaks, and double any literal quote inside them. See [CSV formatting](docs/data_dictionary.md#csv-formatting). |
| `status must be delivered, shipped, or cancelled` | Use one of these exact lowercase values. Map other source statuses explicitly before importing. |
| `must be an integer` | Check the named item column for decimals, currency symbols, or thousands separators. For a unit price of 12.50, write `1250` in `unit_price_cents`. |
| `must be a positive integer` | `item_id` and `quantity` must be at least 1. Investigate zero or negative quantities in the source; returns need an explicit model rather than negative order lines. |
| `must be a nonnegative integer` | `unit_price_cents` must be zero or greater. Zero is valid for a free item; negative prices are rejected. |
| `no data rows` | The named file has the expected header but no data records. All four input files require at least one data row. |
| `UNIQUE constraint failed` | Check for duplicate customer, product, or order IDs, or duplicate `(order_id, item_id)` pairs. Investigate duplicates before removing them. |
| `FOREIGN KEY constraint failed` | Each order must reference an existing customer; each item must reference an existing order and product. |
| `status and delivery date disagree` | Delivered orders require an actual delivery date. Shipped and cancelled orders must leave that field blank. |
| `delivery precedes purchase` or `estimate precedes purchase` | Check the source dates and mapping. Do not swap dates merely to pass validation. |
| `orders have no items` | Every order must have at least one corresponding row in `order_items.csv`. |

Use dates in `YYYY-MM-DD` format and integer minor units for prices:
for example, `1250` means 12.50, whereas `12.50` is not a valid
`unit_price_cents` input.

After correcting the source, rerun the same command. A failed validation leaves
the previous database in place, so existing reports may still describe an older
successful run. Confirm the terminal reports success before refreshing Power BI.

## Model and metric design

Customers have many orders. Orders have many items, and each item references a
product. Item values are aggregated to one row per order before calculating
order counts and delivery rates. This prevents join multiplication from
inflating the metrics.

Read [metric definitions](docs/metrics.md) before interpreting results.
Merchandise value is not profit, net revenue, or cash collected: the current
model does not contain costs, returns, discounts, taxes, freight, or payments.

## Explore the sample

The fixture produces these **test expectations**, not business findings:

| Metric | Expected value |
|---|---:|
| January delivered merchandise value | 180.00 demo currency units |
| February delivered merchandise value | 115.00 demo currency units |
| February cancellation rate | 25% (1 of 4 orders placed) |
| January average delivered order value | 90.00 demo currency units |
| February retention of January buyers | 100% (2 of 2 buyers) |
| North region late delivery rate | 50% (1 of 2 delivered orders) |

Start a dashboard with [the Power BI guide](docs/power_bi.md). It includes
measures and page specifications; no completed `.pbix` file is included yet.

## Repository map

- `src/commerce_pulse/`: CSV validation, database loading, report exports
- `sql/`: relational schema and readable business queries
- `data/sample/`: tiny synthetic fixture for learning and regression tests
- `tests/`: metric, integrity, and repeat-run tests
- `docs/`: definitions, data contract, dashboard guide, and roadmap
- `.github/workflows/`: automated checks on pushes and pull requests

## Next milestones

See [the roadmap](docs/roadmap.md). The immediate priority is a documented,
licensed real-world dataset and an adapter preserving customer identity and
order/item grain. Only then should this project make substantive business
recommendations.
