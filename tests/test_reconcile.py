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

    def write_report(self, *rows):
        with self.report.open('w', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(('month', 'delivered_orders', 'merchandise_value'))
            writer.writerows(rows)

    def test_sample_export_matches_orders_and_line_values(self):
        subprocess.run([sys.executable, str(SCRIPT / 'pipeline.py'), '--input', str(self.source),
                        '--output', str(self.folder)], capture_output=True, check=True)
        before = self.report.read_bytes()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('2 months: 4 delivered orders, 295.00 merchandise value', result.stdout)
        self.assertEqual(self.report.read_bytes(), before)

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
