"""Audit recorded feature links against source-time and receipt-time bounds."""

import csv
import hashlib
import io
import json
import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import groupby
from pathlib import Path

from .economics import format_amount, parse_decimal


_DECISIONS = ("id", "series", "event_ms", "decision_ms", "feature_id")
_FEATURES = ("id", "series", "event_ms", "received_ms", "value")
_MAX_CLOCK = (1 << 63) - 1
_CLOCK_DIGITS = re.compile(r"[0-9]{1,19}")
_ID_CONTROLS = re.compile(r"[\x00-\x1f\x7f]")

LINK_ROW_FIELDS = (
    "decision_id", "series", "event_ms", "decision_ms", "receipt_cutoff_ms",
    "original_feature_id", "original_series", "original_event_ms", "original_received_ms",
    "original_value", "original_age_ms", "original_receipt_margin_ms", "original_status",
    "original_issues", "replacement_status", "replacement_issue", "replacement_event_ms",
    "replacement_age_ms", "replacement_candidates", "replacement_min_value",
    "replacement_max_value", "original_outside_replacement_range",
)


@dataclass(frozen=True, slots=True)
class _Feature:
    id: str
    series: str
    event_ms: int
    received_ms: int
    value: str
    amount: Fraction


@dataclass(frozen=True, slots=True)
class _Decision:
    id: str
    series: str
    event_ms: int
    decision_ms: int
    feature_id: str


def _identifier(value, field, *, empty=False):
    if (not value and not empty) or value != value.strip() or _ID_CONTROLS.search(value):
        raise ValueError(f"{field} must be a text identifier without surrounding space or control characters")
    return value


def _clock_bound(value, field):
    if type(value) is not int or not 0 <= value <= _MAX_CLOCK:
        raise ValueError(f"{field} must be a nonnegative signed 64-bit integer")
    return value


def _clock(value, field):
    if _CLOCK_DIGITS.fullmatch(value) is None:
        raise ValueError(f"{field} must contain 1 to 19 ASCII digits")
    return _clock_bound(int(value), field)


def _decision(row):
    row_id, series, event_ms, decision_ms, feature_id = row
    return _Decision(
        _identifier(row_id, "id"), _identifier(series, "series"), _clock(event_ms, "event_ms"),
        _clock(decision_ms, "decision_ms"), _identifier(feature_id, "feature_id", empty=True),
    )


def _feature(row):
    row_id, series, event_ms, received_ms, value = row
    return _Feature(
        _identifier(row_id, "id"), _identifier(series, "series"), _clock(event_ms, "event_ms"),
        _clock(received_ms, "received_ms"), value, parse_decimal(value),
    )


def _read_csv(path, fields, parse_row):
    source = Path(path)
    raw = source.read_bytes()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{source}: invalid UTF-8 at byte {exc.start}") from exc
    reader = csv.reader(io.StringIO(content, newline=""), strict=True)
    records = {}
    try:
        if next(reader, []) != list(fields):
            raise ValueError(f"{source}:1: expected header {','.join(fields)}")
        for values in reader:
            try:
                if len(values) != len(fields):
                    raise ValueError(f"expected {len(fields)} columns, got {len(values)}")
                row = parse_row(values)
                if row.id in records:
                    raise ValueError(f"duplicate id {row.id!r}")
            except ValueError as exc:
                raise ValueError(f"{source}:{reader.line_num}: {exc}") from exc
            records[row.id] = row
    except csv.Error as exc:
        raise ValueError(f"{source}:{reader.line_num}: malformed CSV: {exc}") from exc
    return records, {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "rows": len(records)}


class _SeriesIndex:
    """Find the latest source-time group with a row received by a cutoff."""

    def __init__(self, rows):
        rows.sort(key=lambda row: (row.event_ms, row.received_ms, row.id))
        self.events = []
        self.groups = []
        self.receipts = []
        for event_ms, group_rows in groupby(rows, key=lambda row: row.event_ms):
            group = tuple(group_rows)
            self.events.append(event_ms)
            self.groups.append(group)
            self.receipts.append(tuple(row.received_ms for row in group))

        # Each subtree holds its earliest receipt. A subtree whose minimum is
        # after the cutoff cannot contain an eligible source-time group.
        self.leaves = 1 << (len(self.events) - 1).bit_length()
        self.first_receipt = [_MAX_CLOCK + 1] * (2 * self.leaves)
        for group_index, receipts in enumerate(self.receipts, self.leaves):
            self.first_receipt[group_index] = receipts[0]
        for node in range(self.leaves - 1, 0, -1):
            self.first_receipt[node] = min(self.first_receipt[2 * node], self.first_receipt[2 * node + 1])

    def _rightmost(self, node, start, end, lower, upper, cutoff):
        if end <= lower or upper <= start or self.first_receipt[node] > cutoff:
            return None
        if end - start == 1:
            return start
        middle = (start + end) // 2
        right = self._rightmost(2 * node + 1, middle, end, lower, upper, cutoff)
        if right is not None:
            return right
        return self._rightmost(2 * node, start, middle, lower, upper, cutoff)

    def latest(self, event_ms, max_age_ms, cutoff):
        upper = bisect_right(self.events, event_ms)
        if upper == 0:
            return (), "no_backward_source"
        lower = bisect_left(self.events, event_ms - max_age_ms, hi=upper)
        if lower == upper:
            return (), "stale_sources"
        index = self._rightmost(1, 0, self.leaves, lower, upper, cutoff)
        if index is None:
            return (), "all_received_late"
        end = bisect_right(self.receipts[index], cutoff)
        return self.groups[index][:end], None


def _audit_row(decision, original, series_index, max_age_ms, processing_ms):
    cutoff = decision.decision_ms - processing_ms
    age = margin = None
    issues = []
    if original is None:
        status = "missing_feature" if decision.feature_id else "missing_link"
        issues.append(status)
    else:
        age = decision.event_ms - original.event_ms
        margin = cutoff - original.received_ms
        if original.series != decision.series:
            issues.append("wrong_series")
        if age < 0:
            issues.append("future_source")
        elif age > max_age_ms:
            issues.append("stale_source")
        if margin < 0:
            issues.append("late_receipt")
        status = "ineligible" if issues else "eligible"

    candidates, replacement_issue = (), "missing_series"
    if series_index is not None:
        candidates, replacement_issue = series_index.latest(decision.event_ms, max_age_ms, cutoff)
    replacement_status = "none"
    replacement_event = replacement_age = minimum = maximum = outside = None
    if candidates:
        low = min(row.amount for row in candidates)
        high = max(row.amount for row in candidates)
        replacement_status = "unique"
        if len(candidates) > 1:
            replacement_status = "identical_tie" if low == high else "ambiguous_tie"
        replacement_event = candidates[0].event_ms
        replacement_age = decision.event_ms - replacement_event
        minimum, maximum = format_amount(low), format_amount(high)
        if original is not None and original.series == decision.series:
            outside = not low <= original.amount <= high

    return {
        "decision_id": decision.id,
        "series": decision.series,
        "event_ms": decision.event_ms,
        "decision_ms": decision.decision_ms,
        "receipt_cutoff_ms": cutoff,
        "original_feature_id": decision.feature_id or None,
        "original_series": original.series if original else None,
        "original_event_ms": original.event_ms if original else None,
        "original_received_ms": original.received_ms if original else None,
        "original_value": original.value if original else None,
        "original_age_ms": age,
        "original_receipt_margin_ms": margin,
        "original_status": status,
        "original_issues": issues,
        "replacement_status": replacement_status,
        "replacement_issue": replacement_issue,
        "replacement_event_ms": replacement_event,
        "replacement_age_ms": replacement_age,
        "replacement_candidates": [
            {"id": row.id, "event_ms": row.event_ms, "received_ms": row.received_ms, "value": row.value}
            for row in candidates
        ],
        "replacement_min_value": minimum,
        "replacement_max_value": maximum,
        "original_outside_replacement_range": outside,
    }


def audit_links(decisions_path, features_path, *, max_age_ms: int, processing_ms: int = 0) -> dict:
    """Return a JSON-ready audit of provided links and closest eligible values."""
    max_age_ms = _clock_bound(max_age_ms, "max_age_ms")
    processing_ms = _clock_bound(processing_ms, "processing_ms")
    decisions, decision_input = _read_csv(decisions_path, _DECISIONS, _decision)
    features, feature_input = _read_csv(features_path, _FEATURES, _feature)
    series_rows = defaultdict(list)
    for row in features.values():
        series_rows[row.series].append(row)
    indexes = {series: _SeriesIndex(rows) for series, rows in series_rows.items()}

    rows = [
        _audit_row(decision, features.get(decision.feature_id), indexes.get(decision.series),
                   max_age_ms, processing_ms)
        for decision in decisions.values()
    ]
    summary = {
        "decisions": len(rows),
        "distinct_original_feature_ids": len({row["original_feature_id"] for row in rows
                                               if row["original_feature_id"] is not None}),
        "original_status_counts": dict(Counter(row["original_status"] for row in rows)),
        "original_issue_counts": dict(Counter(issue for row in rows for issue in row["original_issues"])),
        "replacement_status_counts": dict(Counter(row["replacement_status"] for row in rows)),
        "replacement_issue_counts": dict(Counter(row["replacement_issue"] for row in rows
                                                  if row["replacement_issue"] is not None)),
        "original_values_compared": sum(row["original_outside_replacement_range"] is not None for row in rows),
        "original_outside_replacement_range": sum(row["original_outside_replacement_range"] is True for row in rows),
        "late_source_eligible_originals": sum(row["original_issues"] == ["late_receipt"] for row in rows),
    }
    return {
        "schema_version": 1,
        "inputs": {"decisions": decision_input, "features": feature_input},
        "policy": {
            "clock_unit": "milliseconds",
            "max_age_ms": max_age_ms,
            "processing_ms": processing_ms,
            "bounds": "decision event - max_age <= feature event <= decision event and "
                      "feature receipt <= decision time - processing",
            "replacement": "latest eligible feature event in the same series, keeping all eligible ties",
        },
        "summary": summary,
        "rows": rows,
    }


def write_link_rows(rows, stream):
    """Write audit rows as CSV, with nested cells encoded as JSON."""
    writer = csv.DictWriter(stream, fieldnames=LINK_ROW_FIELDS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({
            key: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            if isinstance(value, (list, dict, bool)) else value
            for key, value in row.items()
        })
