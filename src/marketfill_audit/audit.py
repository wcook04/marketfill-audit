"""Audit quote claims under receipt-time and event-time book replay."""

import hashlib
import json
from collections import Counter
from fractions import Fraction

from .books import prepare_books, select_books
from .economics import evaluate_size, format_amount, parse_decimal, prepare_terms


_CASE_FIELDS = {
    "schema_version", "title", "currency", "assumptions", "legs", "states", "fees",
    "max_age_ms", "max_skew_ms", "snapshots", "decisions",
}
_DECISION_FIELDS = {"id", "at_ms", "sizes"}
_STATUS_VALUES = (
    "unavailable", "insufficient_depth", "fees_unknown", "no_modeled_surplus", "modeled_surplus",
)


def _check_fields(value, label, required, optional=frozenset()):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    missing = required - value.keys()
    if missing:
        raise ValueError(f"{label} is missing fields: {', '.join(sorted(missing))}")
    unexpected = value.keys() - required - optional
    if unexpected:
        raise ValueError(f"{label} has unexpected fields: {', '.join(sorted(map(repr, unexpected)))}")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _array(value, label):
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a nonempty array")
    return value


def _milliseconds(value, label):
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def _decisions(value):
    output = []
    seen_ids = set()
    for index, row in enumerate(_array(value, "decisions")):
        label = f"decisions[{index}]"
        _check_fields(row, label, _DECISION_FIELDS)
        identifier = _text(row["id"], f"{label}.id")
        if identifier in seen_ids:
            raise ValueError(f"duplicate decision id {identifier!r}")
        seen_ids.add(identifier)
        at_ms = _milliseconds(row["at_ms"], f"{label}.at_ms")

        sizes = []
        seen_sizes = set()
        for position, supplied in enumerate(_array(row["sizes"], f"{label}.sizes")):
            try:
                size = parse_decimal(supplied)
            except ValueError as exc:
                raise ValueError(f"{label}.sizes[{position}]: {exc}") from exc
            if size <= 0 or size in seen_sizes:
                raise ValueError(f"{label}.sizes must contain unique, positive quantities")
            seen_sizes.add(size)
            sizes.append(size)
        output.append((identifier, at_ms, sizes))
    return output


def _levels(levels):
    return [[format_amount(price), format_amount(size)] for price, size in levels]


def _normalized_snapshots(index):
    normalized = []
    for leg, rows in index.items():
        for row in sorted(rows, key=lambda row: (
            row.event_ms is None, row.event_ms, row.received_ms, row.bids, row.asks,
        )):
            normalized.append({
                "leg": leg,
                "event_ms": row.event_ms,
                "received_ms": row.received_ms,
                "bids": _levels(row.bids),
                "asks": _levels(row.asks),
            })
    return normalized


def _sha256(value):
    canonical = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _replay(index, terms, at_ms, sizes, policy, clock):
    selected, issues = select_books(index, terms.legs, at_ms, **policy, clock=clock)
    books = {
        leg: {**book, "bids": _levels(book["bids"]), "asks": _levels(book["asks"])}
        for leg, book in selected.items()
    }
    results = []
    if not issues and len(selected) == len(terms.legs):
        asks = {leg: book["asks"] for leg, book in selected.items()}
        results = [evaluate_size(asks, terms.legs, terms, size) for size in sizes]
    return {"books": books, "issues": issues, "results": results}


def _clock_difference(legs, at_ms, receipt, event):
    ambiguous = {
        issue["leg"]: issue for issue in event["issues"] if issue["code"] == "ambiguous_book"
    }
    first_differing_leg = None
    for leg in legs:
        visible = receipt["books"].get(leg, {})
        hindsight = event["books"].get(leg, {})
        if visible == hindsight:
            continue
        if first_differing_leg is None:
            first_differing_leg = leg

        evidence = hindsight
        conflict = ambiguous.get(leg)
        if conflict and visible.get("event_ms") == conflict["event_ms"]:
            first, different = conflict["book_versions"]
            if first["received_ms"] == visible["received_ms"]:
                evidence = {"event_ms": conflict["event_ms"], "received_ms": different["received_ms"]}
        if not evidence or evidence["received_ms"] <= at_ms:
            continue
        witness = {
            "leg": leg,
            "at_ms": at_ms,
            "event_ms": evidence["event_ms"],
            "received_ms": evidence["received_ms"],
            "late_by_ms": evidence["received_ms"] - at_ms,
            "receipt_event_ms": visible.get("event_ms"),
            "receipt_received_ms": visible.get("received_ms"),
        }
        if conflict:
            witness["kind"] = "late_book_conflict"
        return first_differing_leg, witness
    return first_differing_leg, None


def _compare(size, receipt, event, first_differing_leg, clock_witness):
    result = {
        "size": format_amount(size),
        "receipt_status": receipt.get("status", "unavailable"),
        "event_status": event.get("status", "unavailable"),
        "first_differing_leg": first_differing_leg,
        "clock_witness": clock_witness,
    }
    for field in ("gross_cost", "modeled_cost", "worst_net"):
        visible = receipt.get(field)
        hindsight = event.get(field)
        result[f"receipt_{field}"] = visible
        result[f"event_{field}"] = hindsight
        result[f"event_minus_receipt_{field}"] = (
            format_amount(Fraction(hindsight) - Fraction(visible))
            if visible is not None and hindsight is not None else None
        )
    return result


def _audit_decision(identifier, at_ms, sizes, index, terms, policy):
    receipt = _replay(index, terms, at_ms, sizes, policy, "receipt")
    event = _replay(index, terms, at_ms, sizes, policy, "event")
    first_differing_leg, clock_witness = _clock_difference(terms.legs, at_ms, receipt, event)
    comparisons = [
        _compare(
            size,
            receipt["results"][position] if receipt["results"] else {},
            event["results"][position] if event["results"] else {},
            first_differing_leg,
            clock_witness,
        )
        for position, size in enumerate(sizes)
    ]
    return {
        "id": identifier,
        "at_ms": at_ms,
        "receipt": receipt,
        "event": event,
        "comparisons": comparisons,
    }


def _summarize(decisions):
    receipt = Counter(dict.fromkeys(_STATUS_VALUES, 0))
    event = Counter(dict.fromkeys(_STATUS_VALUES, 0))
    lost = Counter(dict.fromkeys(_STATUS_VALUES[:-1], 0))
    for decision in decisions:
        for comparison in decision["comparisons"]:
            visible, hindsight = comparison["receipt_status"], comparison["event_status"]
            receipt[visible] += 1
            event[hindsight] += 1
            if hindsight == "modeled_surplus" and visible != "modeled_surplus":
                lost[visible] += 1
    return {
        "decision_count": len(decisions),
        "decision_size_count": receipt.total(),
        "receipt_status_counts": dict(receipt),
        "event_status_counts": dict(event),
        "event_positive_lost_on_receipt": lost.total(),
        "event_positive_lost_on_receipt_by_status": dict(lost),
    }


def audit_case(case: dict) -> dict:
    """Audit a version 1 case and return a JSON-compatible result."""
    _check_fields(case, "case", _CASE_FIELDS, {"notes"})
    if type(case["schema_version"]) is not int or case["schema_version"] != 1:
        raise ValueError("schema_version must be 1")
    title = _text(case["title"], "title")
    currency = _text(case["currency"], "currency")
    assumptions = [
        _text(note, f"assumptions[{index}]")
        for index, note in enumerate(_array(case["assumptions"], "assumptions"))
    ]
    legs = list(_array(case["legs"], "legs"))
    terms = prepare_terms(legs, case["states"], case["fees"])
    states = {
        state: {leg: format_amount(amount) for leg, amount in payouts.items()}
        for state, payouts in terms.states.items()
    }
    supplied_notes = case.get("notes", {})
    if not isinstance(supplied_notes, dict) or supplied_notes.keys() - states.keys():
        raise ValueError("notes must map declared settlement states to text")
    notes = {state: _text(note, f"notes[{state!r}]") for state, note in supplied_notes.items()}
    fees = {}
    for leg, fee in terms.fees.items():
        fees[leg] = {"model": fee.model}
        if fee.model in ("per_share", "quadratic"):
            fees[leg]["rate"] = format_amount(fee.rate)
    policy = {name: _milliseconds(case[name], name) for name in ("max_age_ms", "max_skew_ms")}
    decisions = _decisions(case["decisions"])
    index = prepare_books(case["snapshots"], legs)
    metadata = {
        "schema_version": 1,
        "title": title,
        "currency": currency,
        "assumptions": assumptions,
        "notes": notes,
        "legs": legs,
        "states": states,
        "fees": fees,
    }
    case_sha256 = _sha256({
        **metadata,
        **policy,
        "snapshots": _normalized_snapshots(index),
        "decisions": [
            {"id": identifier, "at_ms": at_ms, "sizes": [format_amount(size) for size in sizes]}
            for identifier, at_ms, sizes in decisions
        ],
    })
    results = [
        _audit_decision(identifier, at_ms, sizes, index, terms, policy)
        for identifier, at_ms, sizes in decisions
    ]
    return {
        **metadata,
        "kind": "book_audit",
        "policy": policy,
        "case_sha256": case_sha256,
        "summary": _summarize(results),
        "decisions": results,
    }
