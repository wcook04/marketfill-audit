"""Normalize complete book snapshots and select evidence at a replay cutoff."""

import json
import re
from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from functools import cached_property
from hashlib import sha256


_FIELDS = {"leg", "event_ms", "received_ms", "bids", "asks"}
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_DECIMAL_LIMIT = 128

Level = tuple[Fraction, Fraction]


@dataclass(frozen=True)
class _Snapshot:
    event_ms: int | None
    received_ms: int
    bids: tuple[Level, ...]
    asks: tuple[Level, ...]

    @cached_property
    def levels_sha256(self):
        sides = [
            [(str(price), str(quantity)) for price, quantity in levels]
            for levels in (self.bids, self.asks)
        ]
        canonical = json.dumps(sides, separators=(",", ":"))
        return sha256(canonical.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class _Choice:
    snapshot: _Snapshot
    conflict: _Snapshot | None = None


@dataclass(frozen=True)
class _Timeline:
    times: tuple[int, ...]
    choices: tuple[_Choice, ...]

    def at(self, cutoff):
        end = bisect_right(self.times, cutoff)
        return self.choices[end - 1] if end else None


@dataclass(frozen=True)
class _LegHistory:
    rows: tuple[_Snapshot, ...]
    event: _Timeline
    receipt: _Timeline
    receipt_only: _Timeline
    first_dated_receipt: int | None

    def __iter__(self):
        return iter(self.rows)

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        return self.rows[index]


def _timeline(entries):
    """Index changes to the highest-ranked eligible choice.

    The entries carry an eligibility time and the timestamp used to rank
    the snapshot. For each rank, process earliest receipts first and use
    normalized level order for receipts with identical timestamps.
    """
    times = []
    choices = []
    best_rank = -1
    ordered = sorted(
        entries,
        key=lambda row: (row[0], row[2].received_ms, row[1], row[2].bids, row[2].asks),
    )
    for eligible_ms, rank, snapshot in ordered:
        if rank > best_rank:
            choice = _Choice(snapshot)
            best_rank = rank
        elif rank == best_rank and choices[-1].conflict is None:
            winner = choices[-1].snapshot
            if (snapshot.bids, snapshot.asks) == (winner.bids, winner.asks):
                continue
            choice = _Choice(winner, conflict=snapshot)
        else:
            continue

        if times and eligible_ms == times[-1]:
            choices[-1] = choice
        else:
            times.append(eligible_ms)
            choices.append(choice)
    return _Timeline(tuple(times), tuple(choices))


def _history(rows):
    dated = [row for row in rows if row.event_ms is not None]
    return _LegHistory(
        tuple(rows),
        _timeline((row.event_ms, row.event_ms, row) for row in dated),
        # Both timestamps must be in the past before a dated snapshot can
        # influence receipt replay. Among eligible rows, venue time ranks them.
        _timeline((max(row.event_ms, row.received_ms), row.event_ms, row) for row in dated),
        _timeline(
            (row.received_ms, row.received_ms, row) for row in rows if row.event_ms is None
        ),
        min((row.received_ms for row in dated), default=None),
    )


def _timestamp(value, field):
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} must be a nonnegative integer")
    return value


def _leg_ids(legs):
    if not isinstance(legs, (list, tuple)) or not legs:
        raise ValueError("legs must be a nonempty list of identifiers")
    if any(not isinstance(leg, str) or not leg for leg in legs):
        raise ValueError("each leg identifier must be a nonempty string")
    if len(set(legs)) != len(legs):
        raise ValueError("leg identifiers must be unique")
    return legs


def _number(value, field):
    if (
        not isinstance(value, str)
        or len(value) > _DECIMAL_LIMIT
        or _DECIMAL.fullmatch(value) is None
    ):
        raise ValueError(f"{field} must be a finite decimal string")

    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{field} decimal exponent is out of range") from exc
    if not number.is_finite() or abs(number.as_tuple().exponent) > _DECIMAL_LIMIT:
        raise ValueError(f"{field} decimal exponent is out of range")
    return Fraction(number)


def _levels(value, field, *, descending):
    if not isinstance(value, list):
        raise ValueError(f"{field} must be an array")

    by_price = {}
    for position, row in enumerate(value):
        label = f"{field}[{position}]"
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError(f"{label} must be a [price, quantity] array")
        price = _number(row[0], f"{label} price")
        quantity = _number(row[1], f"{label} quantity")
        if not 0 <= price <= 1:
            raise ValueError(f"{label} price must be in [0, 1]")
        if quantity <= 0:
            raise ValueError(f"{label} quantity must be positive")
        if price in by_price:
            raise ValueError(f"{field} has a duplicate price level")
        by_price[price] = quantity

    return tuple(sorted(by_price.items(), reverse=descending))


def prepare_books(snapshots, legs):
    """Validate snapshots and build an index whose leg histories iterate in input order."""
    by_leg = {leg: [] for leg in _leg_ids(legs)}
    if not isinstance(snapshots, list):
        raise ValueError("snapshots must be an array")

    for position, row in enumerate(snapshots):
        label = f"snapshots[{position}]"
        if not isinstance(row, dict) or row.keys() != _FIELDS:
            raise ValueError(f"{label} must contain exactly leg, event_ms, received_ms, bids, asks")
        leg = row["leg"]
        if not isinstance(leg, str) or leg not in by_leg:
            raise ValueError(f"{label} has an unknown leg")
        event_ms = row["event_ms"]
        if event_ms is not None:
            _timestamp(event_ms, f"{label}.event_ms")
        by_leg[leg].append(
            _Snapshot(
                event_ms,
                _timestamp(row["received_ms"], f"{label}.received_ms"),
                _levels(row["bids"], f"{label}.bids", descending=True),
                _levels(row["asks"], f"{label}.asks", descending=False),
            )
        )

    return {leg: _history(rows) for leg, rows in by_leg.items()}


def _selection_at(history, cutoff, clock):
    if clock == "event":
        choice = history.event.at(cutoff)
        if choice is not None:
            return choice, "event", None
        if history.event.times:
            return None, None, "future_event"
        if history.rows:
            return None, None, "missing_event_time"
        return None, None, "no_book"

    dated = history.receipt.at(cutoff)
    receipt_only = history.receipt_only.at(cutoff)
    if dated and receipt_only:
        return None, None, "incomparable_clocks"
    if dated:
        return dated, "event", None
    if receipt_only:
        return receipt_only, "receipt", None
    if history.first_dated_receipt is not None and history.first_dated_receipt <= cutoff:
        return None, None, "future_event"
    return None, None, "no_book"


def select_books(index, legs, at_ms, max_age_ms, max_skew_ms, *, clock="receipt"):
    """Return caller-ordered books and blocking issues at the inclusive cutoff.

    Receipt replay sees only snapshots already received. Event replay includes
    late venue snapshots for an optimistic comparison and requires venue time.
    Age and interleg skew use the selected snapshots' explicit time basis.
    An ambiguous leg is omitted and the issue records the first two distinct
    versions' receipt times and level hashes. The hashes cover compact JSON
    [bids, asks] with prices and quantities rendered as exact rational strings.
    Stale or malformed market states remain in the returned evidence, so
    callers must check the issues before using it.
    """
    legs = _leg_ids(legs)
    at_ms = _timestamp(at_ms, "at_ms")
    max_age_ms = _timestamp(max_age_ms, "max_age_ms")
    max_skew_ms = _timestamp(max_skew_ms, "max_skew_ms")
    if clock not in ("receipt", "event"):
        raise ValueError("clock must be 'receipt' or 'event'")
    if any(leg not in index for leg in legs):
        raise ValueError("legs must be present in the prepared book index")

    selected = {}
    issues = []
    selected_times = []
    time_bases = set()

    for leg in legs:
        choice, basis, reason = _selection_at(index[leg], at_ms, clock)
        if reason is not None:
            issues.append({"code": reason, "leg": leg})
            continue

        time_field = "event_ms" if basis == "event" else "received_ms"
        snapshot = choice.snapshot
        latest_ms = getattr(snapshot, time_field)
        if choice.conflict is not None:
            issues.append(
                {
                    "code": "ambiguous_book",
                    "leg": leg,
                    time_field: latest_ms,
                    "book_versions": [
                        {"received_ms": row.received_ms, "levels_sha256": row.levels_sha256}
                        for row in (snapshot, choice.conflict)
                    ],
                }
            )
            continue

        age_ms = at_ms - latest_ms
        selected[leg] = {
            "leg": leg,
            "event_ms": snapshot.event_ms,
            "received_ms": snapshot.received_ms,
            "bids": list(snapshot.bids),
            "asks": list(snapshot.asks),
            "time_basis": basis,
            "age_ms": age_ms,
        }
        selected_times.append(latest_ms)
        time_bases.add(basis)

        if not snapshot.asks:
            issues.append({"code": "missing_asks", "leg": leg})
        elif snapshot.bids and snapshot.bids[0][0] >= snapshot.asks[0][0]:
            issues.append({"code": "crossed_or_locked_book", "leg": leg})
        if age_ms > max_age_ms:
            issues.append(
                {"code": "stale_book", "leg": leg, "age_ms": age_ms, "time_basis": basis}
            )

    if len(time_bases) > 1:
        issues.append({"code": "incomparable_clocks"})
    elif selected_times:
        skew_ms = max(selected_times) - min(selected_times)
        if skew_ms > max_skew_ms:
            issues.append(
                {
                    "code": "excessive_interleg_skew",
                    "skew_ms": skew_ms,
                    "time_basis": next(iter(time_bases)),
                }
            )

    return selected, issues
