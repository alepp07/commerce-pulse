"""Check exported monthly sales against the validated order and item CSVs."""
import argparse
from collections import Counter
import csv
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
BASKET_FIELDS = ('delivered_units', 'units_per_order')


def selected_rows(path, reader, fields, *, allow_empty=False):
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


def columns(path, *fields):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        yield from selected_rows(path, csv.DictReader(handle, strict=True), fields)


def per_order(total, count):
    return (Decimal(total) / count).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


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
    units = Counter()
    for order_id, quantity, price in columns(
        folder / 'order_items.csv', 'order_id', 'quantity', 'unit_price_cents'
    ):
        if order_id in months:
            month, qty = months[order_id], int(quantity)
            units[month] += qty
            cents[month] += qty * int(price)
    totals = {}
    for month, count in counts.items():
        value = Decimal(cents[month]).scaleb(-2)
        totals[month] = {
            'delivered_orders': count,
            'merchandise_value': value,
            'average_order_value': per_order(value, count),
            'delivered_units': units[month],
            'units_per_order': per_order(units[month], count),
        }
    return totals


def report_totals(path):
    totals = {}
    with path.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle, strict=True)
        headers = reader.fieldnames or []
        metrics = ('delivered_orders', 'merchandise_value')
        if 'average_order_value' in headers:
            metrics += ('average_order_value',)
        if any(field in headers for field in BASKET_FIELDS):
            metrics += BASKET_FIELDS
        for month, *values in selected_rows(path, reader, ('month', *metrics), allow_empty=True):
            if month in totals:
                raise ValueError(f'{path.name}: duplicate month {month}')
            totals[month] = {}
            for field, value in zip(metrics, values, strict=True):
                try:
                    if field in ('delivered_orders', 'delivered_units'):
                        number = int(value)
                    else:
                        number = Decimal(value)
                        if not number.is_finite():
                            raise ValueError
                except (ValueError, InvalidOperation) as exc:
                    raise ValueError(f'{path.name}: invalid {field} for {month}') from exc
                totals[month][field] = number
    return totals, metrics


def differences(source, report):
    for month in sorted(source.keys() | report.keys()):
        if month not in report:
            yield f'{month}: missing from report'
        elif month not in source:
            yield f'{month}: unexpected month in report'
        else:
            for field, actual in report[month].items():
                expected = source[month][field]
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
        report, metrics = report_totals(args.report)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(2, f'Cannot reconcile: {exc}\n')
    errors = list(differences(source, report))
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        return 1
    count = sum(row['delivered_orders'] for row in source.values())
    value = sum(row['merchandise_value'] for row in source.values())
    print(f'Matched {len(source)} months: {count} delivered orders, {value:.2f} merchandise value.')
    if 'average_order_value' not in metrics:
        print('No average_order_value column in this report; average order value was not checked.')
    if 'delivered_units' in metrics:
        units = sum(row['delivered_units'] for row in source.values())
        print(f'Basket checks passed: {units} delivered units; units per order matched by month.')
    else:
        print('No basket columns in this report; basket checks skipped.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
