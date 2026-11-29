"""Check exported monthly sales against the validated order and item CSVs."""
import argparse
from collections import Counter
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def columns(path, *fields, allow_empty=False):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle, strict=True)
        headers = reader.fieldnames or []
        if any(headers.count(field) != 1 for field in fields):
            raise ValueError(f'{path.name}: expected one column each for {", ".join(fields)}')
        seen = False
        for row in reader:
            values = [row[field] for field in fields]
            if None in row or any(value is None or not value.strip() for value in values):
                raise ValueError(f'{path.name}:{reader.line_num}: incomplete or malformed row')
            seen = True
            yield tuple(value.strip() for value in values)
        if not seen and not allow_empty:
            raise ValueError(f'{path.name}: no data rows')


def source_totals(folder):
    # Count orders separately from items so a multi-line basket is one order.
    months = {}
    for order_id, status, purchased in columns(
        folder / 'orders.csv', 'order_id', 'status', 'ordered_at'
    ):
        if status == 'delivered':
            months[order_id] = purchased[:7]
    counts = Counter(months.values())
    cents = Counter()
    for order_id, quantity, price in columns(
        folder / 'order_items.csv', 'order_id', 'quantity', 'unit_price_cents'
    ):
        if order_id in months:
            cents[months[order_id]] += int(quantity) * int(price)
    return {month: (count, Decimal(cents[month]).scaleb(-2)) for month, count in counts.items()}


def report_totals(path):
    totals = {}
    for month, count, value in columns(
        path, 'month', 'delivered_orders', 'merchandise_value', allow_empty=True
    ):
        if month in totals:
            raise ValueError(f'{path.name}: duplicate month {month}')
        try:
            amount = Decimal(value)
            if not amount.is_finite():
                raise ValueError
            totals[month] = (int(count), amount)
        except (ValueError, InvalidOperation) as exc:
            raise ValueError(f'{path.name}: invalid count or merchandise value for {month}') from exc
    return totals


def differences(source, report):
    for month in sorted(source.keys() | report.keys()):
        if month not in report:
            yield f'{month}: missing from report'
        elif month not in source:
            yield f'{month}: unexpected month in report'
        else:
            fields = ('delivered_orders', 'merchandise_value')
            for field, expected, actual in zip(fields, source[month], report[month]):
                if expected != actual:
                    yield f'{month} {field}: source={expected}, report={actual}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ROOT / 'data/sample',
                        help='Folder of validated input CSVs (default: bundled sample)')
    parser.add_argument('--report', type=Path, default=ROOT / 'artifacts/monthly_sales.csv',
                        help='Monthly sales export (default: artifacts/monthly_sales.csv)')
    args = parser.parse_args()
    try:
        source = source_totals(args.input)
        report = report_totals(args.report)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(2, f'Cannot reconcile: {exc}\n')
    errors = list(differences(source, report))
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        return 1
    count = sum(n for n, _ in source.values())
    value = sum(v for _, v in source.values())
    print(f'Matched {len(source)} months: {count} delivered orders, {value:.2f} merchandise value.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
