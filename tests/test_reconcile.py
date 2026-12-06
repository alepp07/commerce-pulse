import csv
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'src/commerce_pulse'


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = ROOT / 'data/sample'
        self.report = self.folder / 'monthly_sales.csv'

    def check(self):
        return subprocess.run(
            [sys.executable, str(SCRIPT / 'reconcile.py'), '--input', str(self.source),
             '--report', str(self.report)], capture_output=True, text=True,
        )

    def write_report(self, *rows, extra_columns=()):
        with self.report.open('w', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(('month', 'delivered_orders', 'merchandise_value', *extra_columns))
            writer.writerows(rows)

    def test_sample_export_matches_orders_and_line_values(self):
        subprocess.run([sys.executable, str(SCRIPT / 'pipeline.py'), '--input', str(self.source),
                        '--output', str(self.folder)], capture_output=True, check=True)
        before = self.report.read_bytes()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('2 months: 4 delivered orders, 295.00 merchandise value', result.stdout)
        self.assertIn('Basket checks passed: 6 delivered units', result.stdout)
        self.assertEqual(self.report.read_bytes(), before)

    def test_half_cent_average_order_value_rounds_up(self):
        self.source = self.folder / 'input'
        shutil.copytree(ROOT / 'data/sample', self.source)
        # February's two delivered orders are now worth 1.00 and 1.01.
        items = self.source / 'order_items.csv'
        items.write_text(items.read_text()
                         .replace('O003,1,P003,1,1500', 'O003,1,P003,1,100')
                         .replace('O006,1,P001,1,10000', 'O006,1,P001,1,101'))
        subprocess.run([sys.executable, str(SCRIPT / 'pipeline.py'), '--input', str(self.source),
                        '--output', str(self.folder)], capture_output=True, check=True)
        with self.report.open(newline='') as handle:
            february = next(row for row in csv.DictReader(handle) if row['month'] == '2025-02')
        self.assertEqual(february['average_order_value'], '1.01')
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_wrong_average_fails_even_when_order_count_and_value_match(self):
        self.write_report(('2025-01', 2, 180, '89.99'), ('2025-02', 2, 115, '57.50'),
                          extra_columns=('average_order_value',))
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn('2025-01 average_order_value: source=90.00, report=89.99', result.stderr)

    def test_unit_errors_fail_even_when_sales_value_and_total_units_match(self):
        self.write_report(('2025-01', 2, 180, 3, '2.00'), ('2025-02', 2, 115, 3, '1.50'),
                          extra_columns=('delivered_units', 'units_per_order'))
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn('2025-01 delivered_units: source=4, report=3', result.stderr)
        self.assertIn('2025-02 delivered_units: source=2, report=3', result.stderr)
        self.assertIn('2025-02 units_per_order: source=1.00, report=1.50', result.stderr)

    def test_incomplete_basket_columns_do_not_silently_disable_checks(self):
        for field in ('delivered_units', 'units_per_order'):
            with self.subTest(field=field):
                self.write_report(extra_columns=(field,))
                result = self.check()
                self.assertEqual(result.returncode, 2)
                self.assertIn('delivered_units, units_per_order', result.stderr)

    def test_halfway_basket_with_free_items_matches_the_export(self):
        self.source = self.folder / 'input'
        shutil.copytree(ROOT / 'data/sample', self.source)
        # Two hundred deliveries, one with an extra free unit: 201/200 = 1.005.
        with (self.source / 'orders.csv').open('w', newline='') as orders, \
                (self.source / 'order_items.csv').open('w', newline='') as items:
            order_writer, item_writer = csv.writer(orders), csv.writer(items)
            order_writer.writerow(('order_id', 'customer_id', 'status', 'ordered_at',
                                   'estimated_delivery_at', 'delivered_at'))
            item_writer.writerow(('order_id', 'item_id', 'product_id', 'quantity', 'unit_price_cents'))
            for i in range(200):
                order_writer.writerow((i, 'C001', 'delivered', '2025-01-01', '2025-01-03', '2025-01-02'))
                item_writer.writerow((i, 1, 'P001', 1, 100))
            item_writer.writerow((0, 2, 'P002', 1, 0))
        subprocess.run([sys.executable, str(SCRIPT / 'pipeline.py'), '--input', str(self.source),
                        '--output', str(self.folder)], capture_output=True, check=True)
        with self.report.open(newline='') as handle:
            row, = csv.DictReader(handle)
        self.assertEqual((row['delivered_units'], row['units_per_order']), ('201', '1.01'))
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('201 delivered units', result.stdout)

    def test_offsetting_errors_still_fail_each_affected_month(self):
        # The overall count and value still match the source.
        self.write_report(('2025-01', 3, '180.01'), ('2025-02', 1, '114.99'))
        result = self.check()
        self.assertEqual(result.returncode, 1)
        for detail in [
            '2025-01 delivered_orders: source=2, report=3',
            '2025-01 merchandise_value: source=180.00, report=180.01',
            '2025-02 delivered_orders: source=2, report=1',
            '2025-02 merchandise_value: source=115.00, report=114.99',
        ]:
            self.assertIn(detail, result.stderr)

    def test_missing_extra_and_duplicate_months_do_not_pass(self):
        self.write_report(('2025-01', 2, 180), ('2025-03', 2, 115))
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn('2025-02: missing from report', result.stderr)
        self.assertIn('2025-03: unexpected month in report', result.stderr)

        self.write_report(('2025-01', 2, 180), ('2025-01', 2, 180), ('2025-02', 2, 115))
        result = self.check()
        self.assertEqual(result.returncode, 2)
        self.assertIn('duplicate month 2025-01', result.stderr)

    def test_no_deliveries_match_a_header_only_report(self):
        self.source = self.folder / 'input'
        shutil.copytree(ROOT / 'data/sample', self.source)
        orders = self.source / 'orders.csv'
        with orders.open(newline='') as handle:
            reader = csv.DictReader(handle)
            fields, rows = reader.fieldnames, list(reader)
        with orders.open('w', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows({**row, 'status': 'shipped', 'delivered_at': ''} for row in rows)
        self.write_report()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('0 months: 0 delivered orders, 0.00 merchandise value', result.stdout)
        self.assertIn('No basket columns', result.stdout)
