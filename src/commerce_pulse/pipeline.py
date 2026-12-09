"""Load validated CSVs into SQLite and export SQL results. Standard library only."""
import argparse
import csv
import json
import os
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3
import tempfile

ROOT = Path(__file__).resolve().parents[2]
COLUMNS = {
    'customers': ['customer_id', 'region'],
    'products': ['product_id', 'category'],
    'orders': ['order_id', 'customer_id', 'status', 'ordered_at', 'estimated_delivery_at', 'delivered_at'],
    'order_items': ['order_id', 'item_id', 'product_id', 'quantity', 'unit_price_cents'],
}
REPORTS = [
    'monthly_sales', 'category_sales', 'delivery_performance',
    'repeat_customers', 'monthly_customers', 'monthly_order_status',
]


@contextmanager
def _open_rows(folder, table):
    path = folder / f'{table}.csv'
    with path.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle, strict=True)
        try:
            yield _validated_rows(reader, table)
        except sqlite3.IntegrityError as exc:
            # executemany consumes one record at a time, so this is the failed row.
            exc.add_note(f'Input record: {path.name}:{reader.line_num}')
            raise


def iter_rows(folder, table):
    """Yield validated records from a single input CSV."""
    with _open_rows(folder, table) as rows:
        yield from rows


def _validated_rows(reader, table):
    if reader.fieldnames != COLUMNS[table]:
        raise ValueError(f'{table}: expected columns {COLUMNS[table]}')
    for row in reader:
        # Physical ending line of the record, including blanks and quoted newlines.
        line = reader.line_num
        if None in row or any(v is None for v in row.values()):
            raise ValueError(f'{table}:{line}: malformed CSV row')
        row = {key: value.strip() for key, value in row.items()}
        missing_fields = [
            key for key, value in row.items()
            if key != 'delivered_at' and not value
        ]
        if missing_fields:
            raise ValueError(
                f'{table}:{line}: missing required value in {", ".join(missing_fields)}'
            )
        if table == 'orders':
            if row['status'] not in ('delivered', 'shipped', 'cancelled'):
                raise ValueError(
                    f'{table}:{line}: status must be delivered, shipped, or cancelled'
                )
            dates = {}
            for key in ('ordered_at', 'estimated_delivery_at', 'delivered_at'):
                if row[key]:
                    try:
                        parsed = date.fromisoformat(row[key])
                    except ValueError as exc:
                        raise ValueError(
                            f'{table}:{line}: {key} must be a valid YYYY-MM-DD date'
                        ) from exc
                    if parsed.isoformat() != row[key]:
                        raise ValueError(f'{table}:{line}: use YYYY-MM-DD dates')
                    dates[key] = parsed
            if dates['estimated_delivery_at'] < dates['ordered_at']:
                raise ValueError(f'{table}:{line}: estimate precedes purchase')
            if (row['status'] == 'delivered') != bool(row['delivered_at']):
                raise ValueError(f'{table}:{line}: status and delivery date disagree')
            if row['delivered_at'] and dates['delivered_at'] < dates['ordered_at']:
                raise ValueError(f'{table}:{line}: delivery precedes purchase')
            row['delivered_at'] = row['delivered_at'] or None
        if table == 'order_items':
            for key in ('item_id', 'quantity', 'unit_price_cents'):
                try:
                    row[key] = int(row[key])
                except ValueError as exc:
                    raise ValueError(
                        f'{table}:{line}: {key} must be an integer'
                    ) from exc
                minimum = 0 if key == 'unit_price_cents' else 1
                if row[key] < minimum:
                    requirement = 'nonnegative' if minimum == 0 else 'positive'
                    raise ValueError(
                        f'{table}:{line}: {key} must be a {requirement} integer'
                    )
        yield tuple(row[key] for key in COLUMNS[table])


def build_database(folder, database):
    """Validate in a temporary database; replace the old database only on success."""
    folder, database = Path(folder), Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(dir=database.parent, suffix='.sqlite')
    os.close(fd)
    staging = Path(filename)
    connection = None
    try:
        connection = sqlite3.connect(staging)
        connection.executescript((ROOT / 'sql/schema.sql').read_text())
        counts = {}
        with connection:
            for table, columns in COLUMNS.items():
                with _open_rows(folder, table) as rows:
                    cursor = connection.executemany(
                        f"INSERT INTO {table} VALUES ({','.join('?' for _ in columns)})", rows
                    )
                if cursor.rowcount == 0:
                    raise ValueError(f'{table}: no data rows')
                counts[table] = cursor.rowcount
            missing = connection.execute('''SELECT COUNT(*) FROM orders o WHERE NOT EXISTS
                (SELECT 1 FROM order_items i WHERE i.order_id = o.order_id)''').fetchone()[0]
            if missing:
                raise ValueError(f'{missing} orders have no items')
        connection.close()
        connection = None
        os.replace(staging, database)
        return counts
    finally:
        if connection is not None:
            connection.close()
        staging.unlink(missing_ok=True)


def _order_coverage(connection):
    first, last, delivered, shipped, cancelled = connection.execute('''
        SELECT MIN(ordered_at), MAX(ordered_at),
               COUNT(CASE WHEN status = 'delivered' THEN 1 END),
               COUNT(CASE WHEN status = 'shipped' THEN 1 END),
               COUNT(CASE WHEN status = 'cancelled' THEN 1 END)
        FROM orders
    ''').fetchone()
    return {
        'first_purchase_date': first,
        'last_purchase_date': last,
        'orders_by_status': {'delivered': delivered, 'shipped': shipped, 'cancelled': cancelled},
    }


def export_reports(database, output):
    """Write the report CSVs and return the order coverage for the run manifest."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    # Reports must read an existing database, never create or modify one.
    database_uri = Path(database).resolve().as_uri() + '?mode=ro'
    connection = sqlite3.connect(database_uri, uri=True)
    try:
        queries = {name: (ROOT / f'sql/{name}.sql').read_text() for name in REPORTS}
        queries['order_summary'] = 'SELECT * FROM order_summary ORDER BY order_id'
        for name, query in queries.items():
            cursor = connection.execute(query)
            with (output / f'{name}.csv').open('w', newline='', encoding='utf-8') as handle:
                writer = csv.writer(handle)
                writer.writerow(column[0] for column in cursor.description)
                writer.writerows(cursor)
        return _order_coverage(connection)
    finally:
        connection.close()


def _publish_run(source, output):
    """Finish generating all artifacts before replacing any published files."""
    output.mkdir(parents=True, exist_ok=True)
    reports = REPORTS + ['order_summary']
    with tempfile.TemporaryDirectory(dir=output, prefix='.commerce-pulse-') as scratch:
        staging = Path(scratch)
        database = staging / 'commerce.sqlite'
        counts = build_database(source, database)
        coverage = export_reports(database, staging)
        manifest = {
            'generated_at_utc': datetime.now(timezone.utc).isoformat(),
            'source': str(source.resolve()),
            'synthetic_sample': source.resolve() == (ROOT / 'data/sample').resolve(),
            'loaded_rows': counts,
            'order_coverage': coverage,
            'reports': reports,
        }
        marker = staging / 'run_manifest.json'
        marker.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')

        # Individual replacements are atomic; the manifest marks the complete set.
        # An interruption during publication must not leave the old success marker.
        (output / marker.name).unlink(missing_ok=True)
        for artifact in [database, *(staging / f'{name}.csv' for name in reports), marker]:
            artifact.replace(output / artifact.name)
    return counts


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        epilog=('Relative paths are resolved from your current working directory. '
                'Input column definitions: docs/data_dictionary.md.'),
    )
    parser.add_argument(
        '--input', type=Path, default=ROOT / 'data/sample', metavar='DIR',
        help=('Folder containing customers.csv, products.csv, orders.csv, '
              'and order_items.csv; the default uses synthetic demo data'),
    )
    parser.add_argument(
        '--output', type=Path, default=ROOT / 'artifacts', metavar='DIR',
        help=('Folder for commerce.sqlite, CSV reports, and run_manifest.json; '
              'existing generated files are replaced on rerun'),
    )
    parser.add_argument(
        '--validate-only', action='store_true',
        help='Check the input CSVs and their relationships without writing to the output folder',
    )
    args = parser.parse_args()
    if args.validate_only:
        with tempfile.TemporaryDirectory() as scratch:
            counts = build_database(args.input, Path(scratch) / 'validation.sqlite')
        print(f'Validated {sum(counts.values())} rows. No reports were written.')
        return

    # Avoid overwriting user input by accidentally exporting into the source folder.
    if args.input.resolve() == args.output.resolve():
        parser.error('--output must differ from --input')
    counts = _publish_run(args.input, args.output)
    print(f'Validated {sum(counts.values())} rows. Reports: {args.output.resolve()}')


if __name__ == '__main__':
    main()
