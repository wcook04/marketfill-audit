"""Import complete, user-supplied order-book snapshots from long-form CSV."""

import csv
from pathlib import Path

from .books import prepare_books


_COLUMNS = ("snapshot_id", "leg", "event_ms", "received_ms", "side", "price", "size")
_SIDES = {"bid": "bids", "ask": "asks"}


def _timestamp(value, field):
    if not (value.isascii() and value.isdecimal()):
        raise ValueError(f"{field} must be a nonnegative integer Unix millisecond timestamp")
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{field} integer is out of range") from exc


def _snapshots(reader):
    header = [cell.strip() for cell in next(reader, [])]
    missing = [column for column in _COLUMNS if column not in header]
    if missing:
        raise ValueError(f"CSV header missing required columns: {', '.join(missing)}")
    if len(set(header)) != len(header):
        raise ValueError("CSV header has duplicate column names")
    columns = [header.index(column) for column in _COLUMNS]

    books = {}
    empty = set()
    for row in reader:
        if not row:
            continue
        try:
            if len(row) != len(header):
                raise ValueError(f"expected {len(header)} columns, got {len(row)}")
            snapshot_id, leg, event, receipt, side, price, size = (
                row[index].strip() for index in columns
            )
            if not snapshot_id or not leg:
                raise ValueError("snapshot_id and leg must be nonempty")
            event_ms = _timestamp(event, "event_ms") if event else None
            received_ms = _timestamp(receipt, "received_ms")
            book = books.get(snapshot_id)
            if book is None:
                book = books[snapshot_id] = {
                    "leg": leg, "event_ms": event_ms, "received_ms": received_ms,
                    "bids": [], "asks": [],
                }
            elif (leg, event_ms, received_ms) != (book["leg"], book["event_ms"], book["received_ms"]):
                raise ValueError(f"inconsistent leg or timestamps for snapshot {snapshot_id!r}")

            side = side.lower()
            if snapshot_id in empty:
                raise ValueError(f"empty snapshot {snapshot_id!r} must have exactly one row")
            if side == "empty":
                if price or size or book["bids"] or book["asks"]:
                    raise ValueError(f"empty snapshot {snapshot_id!r} requires one row with blank price and size")
                empty.add(snapshot_id)
            elif side in _SIDES:
                if not price or not size:
                    raise ValueError("bid and ask rows require price and size")
                book[_SIDES[side]].append([price, size])
            else:
                raise ValueError("side must be bid, ask or empty")
        except ValueError as exc:
            raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc

    for snapshot_id, book in books.items():
        try:
            prepare_books([book], [book["leg"]])
        except ValueError as exc:
            raise ValueError(f"CSV snapshot {snapshot_id!r}: {exc}") from exc
    return list(books.values())


def load_book_csv(path: str | Path) -> list[dict]:
    """Return validated snapshot dictionaries with exact decimal level strings."""
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        try:
            return _snapshots(reader)
        except csv.Error as exc:
            raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc
