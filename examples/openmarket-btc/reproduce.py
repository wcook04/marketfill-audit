"""Reproduce the receipt-time audit on Gregory Young's public OpenMarket sample."""

import argparse
import csv
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from marketfill_audit import audit_links
from marketfill_audit.links import write_link_rows


REVISION = "74502466d1a7cef56395bfd8d0b465fbebc849cf"
BASE_URL = f"https://huggingface.co/datasets/gregyoung14/openmarket-btc-polymarket/resolve/{REVISION}"
# Sizes and SHA-256 values are the publisher's Git LFS object metadata.
FILES = {
    "binance_ticks_ms.parquet": (15909, "6cace2b6e8f9305920efa30ce58a71698ec481ed2bc9d6245510c4ff9ff118d9"),
    "polymarket_ticks_ms.parquet": (22935, "3222066f06ea960a8681b74762ba5de4068fa2b4548fa3624e8299a0c094e1b2"),
    "lag_pairs_ms.parquet": (25171, "dd5a7b4c1f0ab82fa355a86325459359399f21029ee3a7eb578c0e994e4ad2d4"),
}
SERIES = "Binance BTC/USDT"
MAX_AGE_MS = 750


def verified_inputs(source_dir, scratch):
    for name, (length, digest) in FILES.items():
        source = ((source_dir / name).open("rb") if source_dir is not None
                  else urlopen(f"{BASE_URL}/{name}", timeout=30))
        with source:
            data = source.read(length + 1)
        if len(data) != length or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"{name} does not match the published object at {REVISION}")
        (scratch / name).write_bytes(data)


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def reproduce(scratch, duckdb):
    with duckdb.connect() as db:
        # Keep every published pair. A missing linked tick fails validation in
        # the audit instead of disappearing through an inner join.
        decisions = db.execute("""
            SELECT p.id, v.source_ts_ms, v.ingest_ts_ms, p.binance_tick_id, v.market_slug
            FROM read_parquet(?) AS p
            LEFT JOIN read_parquet(?) AS v ON v.id = p.polymarket_tick_id
            ORDER BY p.id
        """, [str(scratch / "lag_pairs_ms.parquet"), str(scratch / "polymarket_ticks_ms.parquet")]).fetchall()
        features = db.execute("""
            SELECT id, source_ts_ms, ingest_ts_ms, CAST(price AS VARCHAR)
            FROM read_parquet(?) ORDER BY id
        """, [str(scratch / "binance_ticks_ms.parquet")]).fetchall()

    targets = scratch / "decisions.csv"
    ticks = scratch / "features.csv"
    write_csv(targets, ["id", "series", "event_ms", "decision_ms", "feature_id"],
              ((pair, SERIES, source, receipt, tick) for pair, source, receipt, tick, _ in decisions))
    write_csv(ticks, ["id", "series", "event_ms", "received_ms", "value"],
              ((tick, SERIES, source, receipt, price) for tick, source, receipt, price in features))
    report = audit_links(targets, ticks, max_age_ms=MAX_AGE_MS, processing_ms=0)
    if any(row["original_status"] == "missing_feature" for row in report["rows"]):
        raise ValueError("published pair points to an unknown Binance tick")
    markets = {record[4] for record in decisions}
    receipts = [record[2] for record in decisions]
    return report, len(markets), max(receipts) - min(receipts)


def print_result(report, markets, span_ms):
    rows = report["rows"]
    late = [row for row in rows if row["original_issues"] == ["late_receipt"]]
    source_eligible = len(late) + sum(row["original_status"] == "eligible" for row in rows)
    replaceable = [row for row in late if row["replacement_candidates"]]
    different = [row for row in replaceable if row["original_outside_replacement_range"]]
    print(f"Published pairs: {len(rows):,} across {markets} markets in {span_ms / 1000:.1f} seconds")
    print(f"Linked BTC ticks within the source-time window: {source_eligible:,}")
    print(f"Already received: {source_eligible - len(late):,}")
    print(f"Received too late: {len(late):,}")
    print(f"Late links with an eligible replacement: {len(replaceable):,}")
    print(f"Original price outside the replacement range: {len(different):,}")

    # A single public row lets the reader check the signs of both clock differences.
    example = next(row for row in rows if row["decision_id"] == "308155")
    print(f"Pair {example['decision_id']}: Binance source time preceded Polymarket source time by "
          f"{example['original_age_ms']} ms; Binance receipt followed Polymarket receipt by "
          f"{-example['original_receipt_margin_ms']} ms.")
    print(f"Linked BTC/USDT price: {example['original_value']}; eligible range: "
          f"[{example['replacement_min_value']}, {example['replacement_max_value']}].")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="read the three pinned public files from this directory")
    parser.add_argument("--rows", action="store_true", help="write the audit of every published pair to stdout as CSV")
    args = parser.parse_args()
    try:
        import duckdb
    except ImportError:
        parser.exit(2, "Install the example dependency from the repository root: python -m pip install '.[openmarket]'\n")

    try:
        with TemporaryDirectory(prefix="marketfill-openmarket-") as directory:
            scratch = Path(directory)
            verified_inputs(args.source_dir, scratch)
            report, markets, span_ms = reproduce(scratch, duckdb)
            if args.rows:
                write_link_rows(report["rows"], sys.stdout)
            else:
                print_result(report, markets, span_ms)
    except (ValueError, OSError, duckdb.Error) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
