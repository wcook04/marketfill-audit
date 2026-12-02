import json
import random
import unittest
from fractions import Fraction
from hashlib import sha256
from itertools import permutations

from marketfill_audit.books import prepare_books, select_books


def snapshot(leg="a", event=10, received=12, *, bids=None, asks=None):
    return {
        "leg": leg,
        "event_ms": event,
        "received_ms": received,
        "bids": [["0.40", "5"]] if bids is None else bids,
        "asks": [["0.65", "10"]] if asks is None else asks,
    }


def version(row):
    levels = [
        [[str(price), str(quantity)] for price, quantity in side]
        for side in [row.bids, row.asks]
    ]
    canonical = json.dumps(levels, separators=(",", ":"))
    return {"received_ms": row.received_ms, "levels_sha256": sha256(canonical.encode()).hexdigest()}


def scan_books(index, legs, cutoff, max_age, max_skew, clock):
    """Small reference selector that inspects each supplied snapshot."""
    selected = {}
    times = {}
    issues = []
    for leg in legs:
        rows = list(index[leg])
        if clock == "receipt":
            rows = [row for row in rows if row.received_ms <= cutoff]

        known = [row for row in rows if row.event_ms is not None]
        eligible = [row for row in known if row.event_ms <= cutoff]
        untimed = [row for row in rows if row.event_ms is None]
        basis = "event"
        reason = None
        if clock == "receipt" and untimed:
            if eligible:
                reason = "incomparable_clocks"
            else:
                basis = "receipt"
                eligible = untimed
        elif not eligible:
            if known:
                reason = "future_event"
            else:
                reason = "missing_event_time" if untimed else "no_book"
        if reason:
            issues.append({"code": reason, "leg": leg})
            continue

        field = "event_ms" if basis == "event" else "received_ms"
        latest = max(getattr(row, field) for row in eligible)
        tied = sorted(
            (row for row in eligible if getattr(row, field) == latest),
            key=lambda row: (row.received_ms, row.bids, row.asks),
        )
        winner = tied[0]
        conflicts = [row for row in tied[1:] if (row.bids, row.asks) != (winner.bids, winner.asks)]
        if conflicts:
            issues.append(
                {
                    "code": "ambiguous_book",
                    "leg": leg,
                    field: latest,
                    "book_versions": [version(winner), version(conflicts[0])],
                }
            )
            continue

        age = cutoff - latest
        selected[leg] = {
            "leg": leg,
            "event_ms": winner.event_ms,
            "received_ms": winner.received_ms,
            "bids": list(winner.bids),
            "asks": list(winner.asks),
            "time_basis": basis,
            "age_ms": age,
        }
        times.setdefault(basis, []).append(latest)
        if not winner.asks:
            issues.append({"code": "missing_asks", "leg": leg})
        elif winner.bids and winner.bids[0][0] >= winner.asks[0][0]:
            issues.append({"code": "crossed_or_locked_book", "leg": leg})
        if age > max_age:
            issues.append({"code": "stale_book", "leg": leg, "age_ms": age, "time_basis": basis})

    if len(times) > 1:
        issues.append({"code": "incomparable_clocks"})
    elif times:
        (basis, timestamps), = times.items()
        skew = max(timestamps) - min(timestamps)
        if skew > max_skew:
            issues.append({"code": "excessive_interleg_skew", "skew_ms": skew, "time_basis": basis})
    return selected, issues


class BookReplayTests(unittest.TestCase):
    def select(self, snapshots, legs=("a",), at=20, age=50, skew=50, clock="receipt"):
        index = prepare_books(snapshots, legs)
        return select_books(index, legs, at, age, skew, clock=clock)

    def test_exact_levels_and_leg_order(self):
        book = snapshot(
            bids=[["0.10", "8"], ["0.30", "5"]],
            asks=[["1", "0.25"], ["0.65", "2e-1"]],
        )
        books, issues = self.select([book, snapshot("b")], ("b", "a"))
        self.assertEqual(issues, [])
        self.assertEqual(list(books), ["b", "a"])
        self.assertEqual(books["a"]["bids"], [(Fraction(3, 10), 5), (Fraction(1, 10), 8)])
        self.assertEqual(books["a"]["asks"], [(Fraction(13, 20), Fraction(1, 5)), (1, Fraction(1, 4))])
        self.assertEqual(books["a"]["time_basis"], "event")

    def test_receipt_replay_ignores_future_records_and_out_of_order_arrivals(self):
        base = [snapshot(event=15, received=17)]
        older_late = snapshot(event=9, received=20, asks=[["0.75", "10"]])
        future_event = snapshot(event=25, received=19, asks=[["0.90", "10"]])
        future_receipt = snapshot(event=19, received=21, asks=[["0.80", "10"]])
        future_untimed = snapshot(event=None, received=30)
        extended = [future_untimed, older_late, *base, future_receipt, future_event]

        self.assertEqual(self.select(base), self.select(extended))
        books, issues = self.select(extended, clock="event")
        self.assertEqual(issues, [])
        self.assertEqual(books["a"]["event_ms"], 19)
        self.assertEqual(books["a"]["received_ms"], 21)

    def test_late_candidate_does_not_change_receipt_diagnostics(self):
        rows = [snapshot(event=15, received=21)]
        self.assertEqual(self.select(rows), self.select([]))
        self.assertEqual(self.select(rows), ({}, [{"code": "no_book", "leg": "a"}]))
        books, issues = self.select(rows, clock="event")
        self.assertEqual(issues, [])
        self.assertEqual(books["a"]["age_ms"], 5)

    def test_missing_and_future_books_are_distinct(self):
        self.assertEqual(self.select([]), ({}, [{"code": "no_book", "leg": "a"}]))
        future = snapshot(event=21, received=19)
        late = snapshot(event=15, received=21)
        self.assertEqual(
            self.select([future, late]),
            ({}, [{"code": "future_event", "leg": "a"}]),
        )
        self.assertEqual(self.select([future]), self.select([future, late]))

    def test_histories_iterate_in_original_input_order(self):
        rows = [snapshot(event=15), snapshot("b"), snapshot(event=5), snapshot(event=None)]
        index = prepare_books(rows, ("a", "b"))
        self.assertEqual([row.event_ms for row in index["a"]], [15, 5, None])
        self.assertEqual([row.event_ms for row in index["b"]], [10])

    def test_earliest_receipt_and_original_age_for_equivalent_repeats(self):
        rows = [
            snapshot(event=5, received=19, bids=[["0.4", "5.0"]]),
            snapshot(event=5, received=7),
        ]
        books, issues = self.select(rows, age=0)
        self.assertEqual(books["a"]["received_ms"], 7)
        self.assertEqual(books["a"]["age_ms"], 15)
        self.assertEqual(
            issues, [{"code": "stale_book", "leg": "a", "age_ms": 15, "time_basis": "event"}]
        )

    def test_conflicting_tie_only_blocks_when_both_arrive(self):
        original = snapshot(event=15, received=19)
        repeat = snapshot(event=15, received=20, asks=[["0.6500", "10"]])
        conflicting = snapshot(event=15, received=21, asks=[["0.80", "10"]])
        alternate = snapshot(event=15, received=22, asks=[["0.60", "10"]])
        rows = [repeat, conflicting, original, alternate]
        self.assertEqual(self.select([original]), self.select(rows))
        witnesses = prepare_books([original, conflicting], ["a"])["a"]
        expected = ({}, [{
            "code": "ambiguous_book",
            "leg": "a",
            "event_ms": 15,
            "book_versions": [version(row) for row in witnesses],
        }])
        self.assertEqual(self.select(rows, at=21), expected)
        self.assertEqual(self.select(rows, at=22), expected)
        self.assertEqual(self.select(rows, clock="event"), expected)

        later = snapshot(event=17, received=20)
        chosen, issues = self.select([*rows, later], at=21)
        self.assertEqual(issues, [])
        self.assertEqual(chosen["a"]["event_ms"], 17)

    def test_same_receipt_witness_is_canonical_and_covers_depth(self):
        rows = [
            snapshot(asks=[["0.65", "10"], ["0.90", "3"]]),
            snapshot(asks=[["0.90", "1"], ["0.65", "10"]]),
            snapshot(asks=[["0.650", "10"], ["0.90", "1.00"]]),
            snapshot(asks=[["0.65", "10"], ["0.90", "2"]]),
        ]
        witnesses = prepare_books([rows[1], rows[3]], ["a"])["a"]
        versions = [version(row) for row in witnesses]
        expected = ({}, [{
            "code": "ambiguous_book",
            "leg": "a",
            "event_ms": 10,
            "book_versions": versions,
        }])
        self.assertNotEqual(versions[0]["levels_sha256"], versions[1]["levels_sha256"])
        for permutation in permutations(rows):
            for clock in ("receipt", "event"):
                self.assertEqual(self.select(list(permutation), clock=clock), expected)

    def test_receipt_only_selection_reports_its_age_and_skew_basis(self):
        rows = [snapshot("a", None, 13), snapshot("b", None, 20), snapshot("a", None, 11)]
        books, issues = self.select(rows, ("b", "a"), age=7, skew=7)
        self.assertEqual(issues, [])
        self.assertIsNone(books["a"]["event_ms"])
        self.assertEqual(books["a"]["time_basis"], "receipt")
        self.assertEqual(books["a"]["age_ms"], 7)
        _, issues = self.select(rows, ("b", "a"), age=7, skew=6)
        self.assertEqual(
            issues, [{"code": "excessive_interleg_skew", "skew_ms": 7, "time_basis": "receipt"}]
        )
        _, issues = self.select(rows, ("b", "a"), clock="event")
        self.assertEqual(
            issues,
            [{"code": "missing_event_time", "leg": "b"}, {"code": "missing_event_time", "leg": "a"}],
        )

    def test_conflicting_receipt_only_tie_is_ambiguous(self):
        rows = [snapshot(event=None), snapshot(event=None, asks=[["0.72", "10"]])]
        expected = ({}, [{
            "code": "ambiguous_book",
            "leg": "a",
            "received_ms": 12,
            "book_versions": [version(row) for row in prepare_books(rows, ["a"])["a"]],
        }])
        self.assertEqual(self.select(list(reversed(rows))), expected)

    def test_clock_bases_cannot_be_mixed(self):
        rows = [snapshot(), snapshot("b", None, 13)]
        books, issues = self.select(rows, ("a", "b"), skew=0)
        self.assertEqual(list(books), ["a", "b"])
        self.assertEqual(issues, [{"code": "incomparable_clocks"}])
        self.assertEqual(
            self.select([snapshot(), snapshot(event=None, received=13)]),
            ({}, [{"code": "incomparable_clocks", "leg": "a"}]),
        )

    def test_quality_gates_distinguish_missing_asks_and_locked_books(self):
        rows = [
            snapshot("no-bids", bids=[]),
            snapshot("no-asks", asks=[]),
            snapshot("locked", asks=[["0.4", "1"]]),
            snapshot("crossed", asks=[["0.3", "1"]]),
        ]
        legs = [row["leg"] for row in rows]
        books, issues = self.select(rows, legs)
        self.assertEqual(list(books), legs)
        self.assertEqual(
            issues,
            [
                {"code": "missing_asks", "leg": "no-asks"},
                {"code": "crossed_or_locked_book", "leg": "locked"},
                {"code": "crossed_or_locked_book", "leg": "crossed"},
            ],
        )

    def test_event_skew_is_independent_of_receipt_skew(self):
        rows = [snapshot("a", 15, 20), snapshot("b", 20, 20)]
        _, issues = self.select(rows, ("a", "b"), age=5, skew=5)
        self.assertEqual(issues, [])
        _, issues = self.select(rows, ("a", "b", "c"), age=5, skew=4)
        self.assertEqual(
            issues,
            [
                {"code": "no_book", "leg": "c"},
                {"code": "excessive_interleg_skew", "skew_ms": 5, "time_basis": "event"},
            ],
        )

    def test_index_matches_scanning_reference_for_shuffled_histories(self):
        rng = random.Random(7211)
        legs = ("b", "a", "c")
        for trial in range(100):
            rows = []
            for leg in legs:
                undated_rate = rng.choice((0, 0.25, 1))
                for _ in range(rng.randrange(0, 24)):
                    event = None if rng.random() < undated_rate else rng.randrange(20)
                    received = rng.randrange(24)
                    bids = rng.choice(([], [["0.5", "10"]], [["0.35", "4"]]))
                    asks = rng.choice(([], [["0.5", "8"]], [["0.70", "10"]]))
                    rows.append(snapshot(leg, event, received, bids=bids, asks=asks))
            rng.shuffle(rows)
            index = prepare_books(rows, legs)
            for cutoff in range(25):
                age = rng.randrange(10)
                skew = rng.randrange(10)
                for clock in ("receipt", "event"):
                    with self.subTest(trial=trial, cutoff=cutoff, clock=clock):
                        self.assertEqual(
                            select_books(index, legs, cutoff, age, skew, clock=clock),
                            scan_books(index, legs, cutoff, age, skew, clock),
                        )

                # Prune the capture at the receipt cutoff and re-run the
                # same decision on the resulting evidence prefix.
                if trial < 10:
                    visible = [row for row in rows if row["received_ms"] <= cutoff]
                    with self.subTest(trial=trial, cutoff=cutoff, clock="prefix"):
                        self.assertEqual(
                            select_books(index, legs, cutoff, age, skew),
                            self.select(visible, legs, cutoff, age, skew),
                        )

    def test_bad_inputs_raise_value_errors(self):
        invalid_rows = [
            None,
            {},
            {**snapshot(), "sequence": 3},
            snapshot(leg="other"),
            snapshot(leg=[]),
            snapshot(event=True),
            snapshot(event="0"),
            snapshot(received=None),
            snapshot(received=-1),
            snapshot(bids={}),
            snapshot(asks=[["0.5"]]),
            snapshot(asks=[[0.5, "1"]]),
            snapshot(asks=[["-0.1", "1"]]),
            snapshot(asks=[["1.0001", "1"]]),
            snapshot(asks=[["0.5", "0"]]),
            snapshot(asks=[["0.5", "-2"]]),
            snapshot(asks=[["0.5", "nan"]]),
            snapshot(asks=[["0.5", "inf"]]),
            snapshot(asks=[["0.5", " 1"]]),
            snapshot(asks=[["0.5", "1/2"]]),
            snapshot(asks=[["0.5", "1_000"]]),
            snapshot(asks=[["0.5", "1e10000"]]),
            snapshot(asks=[["0.5", "1" * 140]]),
            snapshot(asks=[["0.5", "1"], ["0.50", "2"]]),
        ]
        for row in invalid_rows:
            with self.subTest(row=row), self.assertRaises(ValueError):
                prepare_books([row], ["a"])

        for legs in ([], "a", ["a", "a"], [False]):
            with self.subTest(legs=legs), self.assertRaises(ValueError):
                prepare_books([], legs)

        index = prepare_books([], ["a"])
        with self.assertRaises(ValueError):
            select_books(index, ["a"], True, 0, 0)
        with self.assertRaises(ValueError):
            select_books(index, ["a"], 0, 0, 0, clock="local")
        with self.assertRaises(ValueError):
            select_books(index, ["missing"], 0, 0, 0)
