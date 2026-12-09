import csv
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from commerce_pulse.pipeline import build_database, export_reports


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'input'
        shutil.copytree(ROOT / 'data/sample', self.source)
        self.db = self.root / 'commerce.sqlite'

    def report(self, name):
        build_database(self.source, self.db)
        export_reports(self.db, self.root / 'reports')
        with (self.root / f'reports/{name}.csv').open() as handle:
            return list(csv.DictReader(handle))

    def test_sales_excludes_cancelled_and_shipped_without_double_counting(self):
        rows = self.report('monthly_sales')
        self.assertEqual([int(r['delivered_orders']) for r in rows], [2, 2])
        self.assertEqual([float(r['merchandise_value']) for r in rows], [180, 115])
        self.assertEqual(float(rows[0]['average_order_value']), 90)
        self.assertEqual(float(rows[1]['month_over_month_pct']), -36.11)

    def test_monthly_order_status_includes_months_without_deliveries(self):
        # April has purchases but no deliveries; March has no purchases at all.
        orders = [('O007', 'cancelled'), ('O008', 'shipped'), ('O009', 'shipped')]
        with (self.source / 'orders.csv').open('a', newline='') as handle:
            csv.writer(handle).writerows(
                (order, 'C001', status, '2025-04-30', '2025-05-04', '')
                for order, status in orders
            )
        with (self.source / 'order_items.csv').open('a', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerows((order, 1, 'P001', 1, 100) for order, _ in orders)
            writer.writerow(('O007', 2, 'P002', 3, 100))  # Still one cancelled order.

        output = self.root / 'reports'
        self.run_cli(output)
        manifest = json.loads((output / 'run_manifest.json').read_text())
        self.assertIn('monthly_order_status', manifest['reports'])
        with (output / 'monthly_order_status.csv').open(newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([
            (r['month'], int(r['total_orders']), int(r['delivered_orders']),
             int(r['shipped_orders']), int(r['cancelled_orders']), float(r['cancellation_pct']))
            for r in rows
        ], [('2025-01', 2, 2, 0, 0, 0.0), ('2025-02', 4, 2, 1, 1, 25.0),
            ('2025-04', 3, 0, 2, 1, 33.33)])

    def test_basket_size_counts_free_units_and_uses_delivered_orders_as_denominator(self):
        # A January purchase with three free units was delivered in February.
        with (self.source / 'orders.csv').open('a', newline='') as handle:
            csv.writer(handle).writerow(
                ('O007', 'C001', 'delivered', '2025-01-31', '2025-02-02', '2025-02-01')
            )
        with (self.source / 'order_items.csv').open('a', newline='') as handle:
            csv.writer(handle).writerow(('O007', 1, 'P003', 3, 0))

        rows = self.report('monthly_sales')
        self.assertEqual([
            (r['month'], int(r['delivered_orders']), int(r['delivered_units']),
             float(r['units_per_order']), float(r['merchandise_value'])) for r in rows
        ], [('2025-01', 3, 7, 2.33, 180.0), ('2025-02', 2, 2, 1.0, 115.0)])

    def test_delivery_boundary_and_repeat_customers(self):
        rows = {r['region']: r for r in self.report('delivery_performance')}
        self.assertEqual(float(rows['Central']['late_delivery_pct']), 0)
        self.assertEqual(float(rows['North']['late_delivery_pct']), 50)
        self.assertEqual(float(self.report('repeat_customers')[0]['repeat_customer_pct']), 100)

    def test_average_days_late_counts_only_late_orders_once(self):
        # Add a two-item North order arriving three days past its January estimate.
        with (self.source / 'orders.csv').open('a', newline='', encoding='utf-8') as handle:
            csv.writer(handle).writerow(
                ('O007', 'C002', 'delivered', '2025-01-20', '2025-01-31', '2025-02-03')
            )
        with (self.source / 'order_items.csv').open('a', newline='', encoding='utf-8') as handle:
            csv.writer(handle).writerows([
                ('O007', 1, 'P001', 1, 100), ('O007', 2, 'P002', 1, 200),
            ])
        regions = {r['region']: r for r in self.report('delivery_performance')}
        # North's other late order was two days late; its early delivery is excluded.
        self.assertEqual(float(regions['North']['average_days_late']), 2.5)
        self.assertEqual(regions['Central']['average_days_late'], '')

    def test_repeat_rate_counts_customers_with_delivered_orders_only(self):
        path = self.source / 'orders.csv'
        path.write_text(path.read_text().replace('O003,C001,delivered',
                                                 'O003,C003,delivered'))
        # C001 and C003 each have one delivery; C002 has two.
        # C003's cancelled order is not a repeat, and C004 is shipped-only.
        self.assertEqual(self.report('repeat_customers'), [{
            'purchasing_customers': '3',
            'repeat_customers': '1',
            'repeat_customer_pct': '33.33',
        }])

    def test_monthly_customers_distinguishes_first_observed_and_returning_buyers(self):
        # C003 cancelled in February; their two April purchases arrive in May.
        # C001 returns after a month without any orders.
        orders = [
            ('O007', 'C003', 'delivered', '2025-04-29', '2025-05-02', '2025-05-01'),
            ('O008', 'C003', 'delivered', '2025-04-30', '2025-05-03', '2025-05-02'),
            ('O009', 'C001', 'delivered', '2025-04-09', '2025-04-10', '2025-04-10'),
        ]
        with (self.source / 'orders.csv').open('a', newline='') as handle:
            csv.writer(handle).writerows(orders)
        with (self.source / 'order_items.csv').open('a', newline='') as handle:
            csv.writer(handle).writerows((row[0], 1, 'P001', 1, 100) for row in orders)

        rows = self.report('monthly_customers')
        self.assertEqual([
            (r['month'], int(r['purchasing_customers']), int(r['first_observed_customers']),
             int(r['returning_customers'])) for r in rows
        ], [('2025-01', 2, 2, 0), ('2025-02', 2, 0, 2), ('2025-04', 2, 1, 1)])
        # C001 is returning in April, but March has no buyers to compare with.
        self.assertEqual([
            (r['previous_month_customers'], r['retained_customers'],
             r['previous_month_retention_pct']) for r in rows
        ], [('', '', ''), ('2', '2', '100.0'), ('', '', '')])

    def test_retention_counts_distinct_prior_month_buyers_across_year_end(self):
        # December has three buyers. January has two deliveries to C001 alone.
        path = self.source / 'orders.csv'
        path.write_text(path.read_text().replace('2025-01', '2024-12')
                                        .replace('2025-02', '2025-01')
                                        .replace('O006,C002', 'O006,C001'))
        with path.open('a', newline='') as handle:
            csv.writer(handle).writerows([
                ('O007', 'C003', 'delivered', '2024-12-28', '2025-01-02', '2025-01-01'),
                ('O008', 'C002', 'delivered', '2025-02-01', '2025-02-04', '2025-02-03'),
            ])
        with (self.source / 'order_items.csv').open('a', newline='') as handle:
            csv.writer(handle).writerows([('O007', 1, 'P001', 1, 100), ('O008', 1, 'P001', 1, 100)])

        _, january, february = self.report('monthly_customers')
        self.assertEqual(january['previous_month_customers'], '3')
        self.assertEqual(january['retained_customers'], '1')
        self.assertEqual(float(january['previous_month_retention_pct']), 33.33)
        # C002 bought in December but skipped January: a return, not a retention.
        self.assertEqual(february['returning_customers'], '1')
        self.assertEqual(february['previous_month_customers'], '1')
        self.assertEqual(february['retained_customers'], '0')
        self.assertEqual(float(february['previous_month_retention_pct']), 0)

    def test_category_totals_and_units_match_delivered_sales(self):
        rows = self.report('category_sales')
        actual = [
            (r['category'], int(r['units']), int(r['delivered_orders']),
             float(r['merchandise_value']), int(r['value_rank']))
            for r in rows
        ]
        self.assertEqual(actual, [
            ('Electronics', 2, 2, 200.0, 1),
            ('Home', 1, 1, 50.0, 2),
            ('Books', 3, 2, 45.0, 3),
        ])
        # An order spanning categories contributes once to each category.
        # Merchandise value is additive; category order counts are not.
        self.assertEqual(sum(float(r['merchandise_value']) for r in rows), 295.0)
        self.assertEqual(
            {r['category']: float(r['merchandise_value_share_pct']) for r in rows},
            {'Electronics': 67.80, 'Home': 16.95, 'Books': 15.25},
        )

    def test_category_shares_are_blank_when_delivered_value_is_zero(self):
        path = self.source / 'order_items.csv'
        with path.open(newline='') as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames
            items = list(reader)
        with path.open('w', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for item in items:
                writer.writerow({**item, 'unit_price_cents': '0'})
        self.assertEqual(
            {r['category']: r['merchandise_value_share_pct']
             for r in self.report('category_sales')},
            {'Electronics': '', 'Home': '', 'Books': ''},
        )

    def test_free_category_keeps_zero_share_when_other_categories_have_value(self):
        path = self.source / 'order_items.csv'
        path.write_text(path.read_text().replace('O002,1,P002,1,5000',
                                                 'O002,1,P002,1,0'))
        rows = {r['category']: r for r in self.report('category_sales')}
        # A free delivered item still counts as a unit and an order.
        home = rows['Home']
        self.assertEqual(int(home['units']), 1)
        self.assertEqual(int(home['delivered_orders']), 1)
        self.assertEqual(float(home['merchandise_value']), 0.0)
        self.assertEqual(float(home['merchandise_value_share_pct']), 0.0)
        self.assertEqual(int(home['value_rank']), 3)
        self.assertEqual(
            {category: float(row['merchandise_value_share_pct'])
             for category, row in rows.items()},
            {'Electronics': 81.63, 'Books': 18.37, 'Home': 0.0},
        )

    def test_multiple_items_in_same_category_count_order_once(self):
        with (self.source / 'order_items.csv').open('a', encoding='utf-8') as handle:
            handle.write('O001,3,P001,2,2500\n')
        rows = {r['category']: r for r in self.report('category_sales')}
        electronics = rows['Electronics']
        # O001 now has two Electronics lines, but is still one order.
        self.assertEqual(int(electronics['units']), 4)
        self.assertEqual(int(electronics['delivered_orders']), 2)
        self.assertEqual(float(electronics['merchandise_value']), 250.0)
        monthly = self.report('monthly_sales')
        self.assertEqual([int(r['delivered_orders']) for r in monthly], [2, 2])
        self.assertEqual([float(r['merchandise_value']) for r in monthly],
                         [230.0, 115.0])

    def test_equal_category_values_share_rank(self):
        path = self.source / 'order_items.csv'
        path.write_text(path.read_text().replace('O002,1,P002,1,5000',
                                                 'O002,1,P002,1,4500'))
        rows = self.report('category_sales')
        self.assertEqual(
            [(r['category'], int(r['value_rank'])) for r in rows],
            [('Electronics', 1), ('Books', 2), ('Home', 2)],
        )

    def test_duplicate_failure_preserves_existing_database(self):
        build_database(self.source, self.db)
        original = self.db.read_bytes()
        with (self.source / 'customers.csv').open('a') as handle:
            handle.write('C001,Central\n')
        with self.assertRaises(sqlite3.IntegrityError):
            build_database(self.source, self.db)
        self.assertEqual(original, self.db.read_bytes())

    def test_duplicate_reports_physical_end_line_after_blank_and_multiline_records(self):
        path = self.source / 'products.csv'
        path.write_text('product_id,category\nP001,Books\n\nP001,"Home\nOffice"\n',
                        encoding='utf-8')
        result = subprocess.run(
            [sys.executable, str(ROOT / 'src/commerce_pulse/pipeline.py'),
             '--input', str(self.source), '--validate-only'],
            capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('UNIQUE constraint failed: products.product_id', result.stderr)
        self.assertIn('products.csv:5', result.stderr)

    def test_malformed_csv_quoting_preserves_existing_database(self):
        build_database(self.source, self.db)
        original = self.db.read_bytes()
        path = self.source / 'products.csv'
        for row in ('P001,"Unclosed\n', 'P001,"Home"x\n'):
            with self.subTest(row=row):
                path.write_text('product_id,category\n' + row, encoding='utf-8')
                with self.assertRaises(csv.Error):
                    build_database(self.source, self.db)
                self.assertEqual(self.db.read_bytes(), original)

    def test_quoted_category_text_survives_import_and_export(self):
        categories = {
            'P001': 'Electronics, audio',
            'P002': 'Home "special"',
            'P003': 'Books\nMultiline',
        }
        with (self.source / 'products.csv').open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow(['product_id', 'category'])
            writer.writerows(categories.items())
        rows = self.report('category_sales')
        self.assertEqual(
            {row['category']: float(row['merchandise_value']) for row in rows},
            {'Electronics, audio': 200.0, 'Home "special"': 50.0,
             'Books\nMultiline': 45.0},
        )

    def test_order_without_items_preserves_existing_database(self):
        build_database(self.source, self.db)
        original = self.db.read_bytes()
        path = self.source / 'order_items.csv'
        with path.open(newline='', encoding='utf-8') as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames
            rows = [row for row in reader if row['order_id'] != 'O001']
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        # O001 has multiple items; removing all of them must not silently
        # remove the order from the order_summary view and sales reports.
        with self.assertRaisesRegex(ValueError, 'orders have no items'):
            build_database(self.source, self.db)
        self.assertEqual(self.db.read_bytes(), original)

    def test_orphan_product_rejected(self):
        path = self.source / 'order_items.csv'
        path.write_text(path.read_text().replace('O002,1,P002', 'O002,1,UNKNOWN'))
        with self.assertRaises(sqlite3.IntegrityError) as caught:
            build_database(self.source, self.db)
        self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY)
        self.assertIn('order_items.csv:4', '\n'.join(getattr(caught.exception, '__notes__', [])))

    def test_invalid_delivery_rejected(self):
        path = self.source / 'orders.csv'
        path.write_text(path.read_text().replace('2025-01-04', '2024-12-01'))
        with self.assertRaises(ValueError):
            build_database(self.source, self.db)

    def test_status_delivery_date_mismatch_preserves_existing_database(self):
        build_database(self.source, self.db)
        original = self.db.read_bytes()
        path = self.source / 'orders.csv'
        with path.open(newline='', encoding='utf-8') as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames
            source_rows = list(reader)
        cases = [
            ('O001', ''),           # Delivered orders require an actual date.
            ('O004', '2025-02-07'), # Cancelled orders must have no actual date.
            ('O005', '2025-02-08'), # Shipped orders must have no actual date.
        ]
        for order_id, delivered_at in cases:
            with self.subTest(order_id=order_id):
                rows = [dict(row) for row in source_rows]
                for row in rows:
                    if row['order_id'] == order_id:
                        row['delivered_at'] = delivered_at
                with path.open('w', newline='', encoding='utf-8') as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(rows)
                with self.assertRaisesRegex(ValueError, 'status and delivery date disagree'):
                    build_database(self.source, self.db)
                self.assertEqual(self.db.read_bytes(), original)

    def test_monthly_growth_across_year_boundary(self):
        path = self.source / 'orders.csv'
        # Move January/February to December/January while preserving day values.
        path.write_text(path.read_text().replace('2025-01', '2024-12')
                                        .replace('2025-02', '2025-01'))
        rows = self.report('monthly_sales')
        self.assertEqual([row['month'] for row in rows], ['2024-12', '2025-01'])
        self.assertEqual([float(row['merchandise_value']) for row in rows],
                         [180.0, 115.0])
        self.assertEqual(rows[0]['month_over_month_pct'], '')
        self.assertEqual(float(rows[1]['month_over_month_pct']), -36.11)

    def test_nonconsecutive_month_has_no_growth_rate(self):
        path = self.source / 'orders.csv'
        path.write_text(path.read_text().replace('2025-02', '2025-03'))
        self.assertEqual(self.report('monthly_sales')[1]['month_over_month_pct'], '')

    def test_no_delivered_orders_exports_empty_reports_and_undefined_rate(self):
        path = self.source / 'orders.csv'
        with path.open(newline='', encoding='utf-8') as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames
            rows = list(reader)
        for row in rows:
            row['status'] = 'shipped'
            row['delivered_at'] = ''
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

        output = self.root / 'reports'
        self.run_cli(output)
        manifest = json.loads((output / 'run_manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['order_coverage']['orders_by_status'],
                         {'delivered': 0, 'shipped': len(rows), 'cancelled': 0})
        for name in ('monthly_sales', 'category_sales', 'delivery_performance', 'monthly_customers'):
            with self.subTest(report=name):
                with (output / f'{name}.csv').open(newline='') as handle:
                    reader = csv.DictReader(handle)
                    self.assertTrue(reader.fieldnames)
                    self.assertEqual(list(reader), [])
        with (output / 'repeat_customers.csv').open(newline='') as handle:
            self.assertEqual(list(csv.DictReader(handle)), [{
                'purchasing_customers': '0',
                'repeat_customers': '0',
                'repeat_customer_pct': '',
            }])
        with (output / 'order_summary.csv').open(newline='') as handle:
            exported = list(csv.DictReader(handle))
        self.assertEqual(len(exported), len(rows))
        self.assertTrue(all(row['is_late'] == '' and row['delivery_days'] == ''
                            for row in exported))

    def test_zero_value_month_growth_boundaries(self):
        path = self.source / 'order_items.csv'
        with path.open(newline='', encoding='utf-8') as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames
            original = list(reader)
        cases = [
            ({'O001', 'O002'}, [0.0, 115.0], ''),
            ({'O003', 'O006'}, [180.0, 0.0], '-100.0'),
        ]
        for free_orders, expected_values, expected_growth in cases:
            with self.subTest(free_orders=sorted(free_orders)):
                rows = [dict(row) for row in original]
                for row in rows:
                    if row['order_id'] in free_orders:
                        row['unit_price_cents'] = '0'
                with path.open('w', newline='', encoding='utf-8') as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(rows)
                report = self.report('monthly_sales')
                self.assertEqual([r['month'] for r in report], ['2025-01', '2025-02'])
                self.assertEqual([int(r['delivered_orders']) for r in report], [2, 2])
                self.assertEqual([float(r['merchandise_value']) for r in report],
                                 expected_values)
                self.assertEqual(report[0]['month_over_month_pct'], '')
                self.assertEqual(report[1]['month_over_month_pct'], expected_growth)

    def test_export_missing_database_does_not_create_file(self):
        with self.assertRaises(sqlite3.OperationalError):
            export_reports(self.db, self.root / 'reports')
        self.assertFalse(self.db.exists())
        self.assertEqual(list((self.root / 'reports').glob('*.csv')), [])

    def test_export_special_character_path_preserves_database(self):
        database = self.root / 'sales # 100%.sqlite'
        build_database(self.source, database)
        original = database.read_bytes()
        output = self.root / 'reports'
        export_reports(str(database), output)
        self.assertEqual(database.read_bytes(), original)
        with (output / 'monthly_sales.csv').open(newline='', encoding='utf-8') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([float(row['merchandise_value']) for row in rows], [180, 115])
        self.assertEqual(
            {path.name for path in output.glob('*.csv')},
            {'monthly_sales.csv', 'category_sales.csv', 'delivery_performance.csv',
             'repeat_customers.csv', 'monthly_customers.csv', 'monthly_order_status.csv',
             'order_summary.csv'},
        )

    def test_cli_rejects_output_that_resolves_to_input_folder(self):
        original = {path.name: path.read_bytes()
                    for path in self.source.iterdir()}
        result = subprocess.run(
            [sys.executable, str(ROOT / 'src/commerce_pulse/pipeline.py'),
             '--input', str(self.source),
             '--output', str(self.source / '..' / self.source.name)],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn('--output must differ from --input', result.stderr)
        self.assertEqual(
            {path.name: path.read_bytes() for path in self.source.iterdir()},
            original,
        )

    def run_cli(self, output, *, project=ROOT, check=True):
        return subprocess.run(
            [sys.executable, str(project / 'src/commerce_pulse/pipeline.py'),
             '--input', str(self.source), '--output', str(output)],
            capture_output=True, text=True, check=check,
        )

    def test_manifest_covers_purchases_outside_the_delivered_sales_months(self):
        with (self.source / 'orders.csv').open('a', newline='') as handle:
            csv.writer(handle).writerows([
                ('O007', 'C001', 'cancelled', '2024-12-31', '2025-01-04', ''),
                ('O008', 'C002', 'shipped', '2025-03-01', '2025-03-06', ''),
            ])
        with (self.source / 'order_items.csv').open('a', newline='') as handle:
            csv.writer(handle).writerows([('O007', 1, 'P001', 1, 100), ('O008', 1, 'P002', 1, 200)])

        output = self.root / 'reports'
        self.run_cli(output)
        manifest = json.loads((output / 'run_manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['order_coverage'], {
            'first_purchase_date': '2024-12-31',
            'last_purchase_date': '2025-03-01',
            'orders_by_status': {'delivered': 4, 'shipped': 2, 'cancelled': 2},
        })
        with (output / 'monthly_sales.csv').open(newline='') as handle:
            self.assertEqual([row['month'] for row in csv.DictReader(handle)], ['2025-01', '2025-02'])

    def test_query_failure_preserves_the_entire_previous_run(self):
        output = self.root / 'reports'
        self.run_cli(output)
        before = {p.name: p.read_bytes() for p in output.iterdir()}
        with (self.source / 'order_items.csv').open('a', newline='') as handle:
            csv.writer(handle).writerow(('O001', 3, 'P001', 1, 7777))

        # The monthly sales query succeeds with new values before the category query fails.
        project = self.root / 'checkout'
        shutil.copytree(ROOT / 'src', project / 'src')
        shutil.copytree(ROOT / 'sql', project / 'sql')
        (project / 'sql/category_sales.sql').write_text('SELECT removed_column FROM products')
        failure = self.run_cli(output, project=project, check=False)
        self.assertNotEqual(failure.returncode, 0)
        self.assertIn('removed_column', failure.stderr)
        self.assertEqual({p.name for p in output.iterdir()}, set(before))
        for name, contents in before.items():
            self.assertTrue((output / name).read_bytes() == contents, f'{name} changed')

    def test_interrupted_publication_leaves_no_success_manifest(self):
        output = self.root / 'reports'
        self.run_cli(output)
        manifest = output / 'run_manifest.json'
        blocked = output / 'category_sales.csv'
        blocked.unlink()
        blocked.mkdir()  # A file cannot replace a directory on either supported OS.
        failure = self.run_cli(output, check=False)
        self.assertNotEqual(failure.returncode, 0)
        self.assertFalse(manifest.exists())

        blocked.rmdir()
        self.run_cli(output)
        self.assertTrue(blocked.is_file())
        self.assertTrue(manifest.is_file())

    def test_validate_only_preserves_previous_outputs(self):
        output = self.root / 'reports'
        command = [sys.executable, str(ROOT / 'src/commerce_pulse/pipeline.py'),
                   '--input', str(self.source), '--output', str(output)]
        subprocess.run(command, capture_output=True, text=True, check=True)
        before = {p.name: p.read_bytes() for p in output.iterdir()}
        with (self.source / 'customers.csv').open('a', newline='', encoding='utf-8') as handle:
            csv.writer(handle).writerow(('C900', 'West'))
        result = subprocess.run(command + ['--validate-only'], capture_output=True,
                                text=True, check=True)
        self.assertIn('Validated 21 rows', result.stdout)
        self.assertEqual({p.name: p.read_bytes() for p in output.iterdir()}, before)

    def test_validate_only_rejects_an_order_without_items(self):
        with (self.source / 'orders.csv').open('a', newline='', encoding='utf-8') as handle:
            csv.writer(handle).writerow(('O900', 'C001', 'shipped', '2025-02-01', '2025-02-05', ''))
        output = self.root / 'reports'
        result = subprocess.run(
            [sys.executable, str(ROOT / 'src/commerce_pulse/pipeline.py'),
             '--input', str(self.source), '--output', str(output), '--validate-only'],
            capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('orders have no items', result.stderr)
        self.assertFalse(output.exists())

    def test_utf8_bom_csvs_produce_identical_reports(self):
        build_database(self.source, self.db)
        baseline = self.root / 'baseline'
        export_reports(self.db, baseline)
        expected = {path.name: path.read_bytes() for path in baseline.glob('*.csv')}
        # Spreadsheet exports may prefix each CSV with a UTF-8 byte order mark.
        for path in self.source.glob('*.csv'):
            text = path.read_text(encoding='utf-8')
            path.write_text(text, encoding='utf-8-sig')
        build_database(self.source, self.db)
        output = self.root / 'with_bom'
        export_reports(self.db, output)
        self.assertEqual(
            {path.name: path.read_bytes() for path in output.glob('*.csv')},
            expected,
        )

    def test_header_only_inputs_preserve_existing_database(self):
        build_database(self.source, self.db)
        original_database = self.db.read_bytes()
        for name in ('customers', 'products', 'orders', 'order_items'):
            with self.subTest(table=name):
                path = self.source / f'{name}.csv'
                original_csv = path.read_bytes()
                try:
                    path.write_bytes(original_csv.splitlines(keepends=True)[0])
                    with self.assertRaisesRegex(ValueError, f'{name}: no data rows'):
                        build_database(self.source, self.db)
                    self.assertEqual(self.db.read_bytes(), original_database)
                finally:
                    path.write_bytes(original_csv)

    def test_invalid_date_formats_preserve_existing_database(self):
        build_database(self.source, self.db)
        original_database = self.db.read_bytes()
        path = self.source / 'orders.csv'
        original_csv = path.read_text(encoding='utf-8')
        cases = ('20250101', '01/01/2025', '2025-02-30',
                 '2025-01-01T00:00:00Z')
        for value in cases:
            with self.subTest(date=value):
                path.write_text(original_csv.replace('2025-01-01', value),
                                encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'YYYY-MM-DD'):
                    build_database(self.source, self.db)
                self.assertEqual(self.db.read_bytes(), original_database)

    def test_invalid_item_numbers_preserve_existing_database(self):
        build_database(self.source, self.db)
        original_database = self.db.read_bytes()
        path = self.source / 'order_items.csv'
        with path.open(newline='', encoding='utf-8') as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames
            original_rows = list(reader)
        cases = [('item_id', '0'), ('quantity', '0'), ('quantity', '-1'),
                 ('quantity', '1.5'), ('unit_price_cents', '-1'),
                 ('unit_price_cents', '19.99')]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                rows = [dict(row) for row in original_rows]
                rows[0][field] = value
                with path.open('w', newline='', encoding='utf-8') as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(rows)
                with self.assertRaisesRegex(ValueError, f'{field} must be'):
                    build_database(self.source, self.db)
                self.assertEqual(self.db.read_bytes(), original_database)

    def test_rerun_replaces_reports_after_order_status_changes(self):
        initial = self.report('monthly_sales')
        self.assertEqual(float(initial[0]['merchandise_value']), 180.0)
        path = self.source / 'orders.csv'
        path.write_text(path.read_text().replace(
            'O002,C002,delivered,2025-01-10,2025-01-15,2025-01-17',
            'O002,C002,cancelled,2025-01-10,2025-01-15,',
        ))
        # Reuse the database and output folder to catch stale exported totals.
        updated = self.report('monthly_sales')
        self.assertEqual(int(updated[0]['delivered_orders']), 1)
        self.assertEqual(float(updated[0]['merchandise_value']), 130.0)
        self.assertEqual(float(updated[0]['average_order_value']), 130.0)
        self.assertEqual(float(updated[1]['month_over_month_pct']), -11.54)
        with (self.root / 'reports/order_summary.csv').open(newline='') as handle:
            orders = {row['order_id']: row for row in csv.DictReader(handle)}
        self.assertEqual(len(orders), 6)
        self.assertEqual(orders['O002']['status'], 'cancelled')
        self.assertEqual(orders['O002']['is_late'], '')
        self.assertEqual(orders['O002']['delivery_days'], '')

    def test_rerun_does_not_duplicate_data(self):
        first = self.report('monthly_sales')
        self.assertEqual(first, self.report('monthly_sales'))


if __name__ == '__main__':
    unittest.main()
