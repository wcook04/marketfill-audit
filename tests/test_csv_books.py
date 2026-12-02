import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from marketfill_audit.books import prepare_books, select_books
from marketfill_audit.csv_books import load_book_csv


HEADER = "snapshot_id,leg,event_ms,received_ms,side,price,size\n"


class BookCsvTests(unittest.TestCase):
    def load_csv(self, content):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "depth-export.csv"
            path.write_bytes(content.encode("utf-8"))
            return load_book_csv(path)

    def test_interleaved_rows_reordered_columns_and_exact_decimals(self):
        rows = self.load_csv(
            "\ufeffleg,size,side,event_ms,snapshot_id,received_ms,source,price\r\n"
            '"west, yes",12.125,ask,1710000000000,poll-a,1710000000050,feed,0.65000000001\r\n'
            "west-no,5,ask,1710000000001,poll-b,1710000000050,feed,0.40\r\n"
            '"west, yes",2e-1,ASK,1710000000000,poll-a,1710000000050,feed,0.60\r\n'
            "west-no,2,bid,1710000000001,poll-b,1710000000050,feed,0.31\r\n"
            '"west, yes",13,bid,1710000000000,poll-a,1710000000050,feed,0.57\r\n'
        )
        self.assertEqual(rows, [
            {
                "leg": "west, yes", "event_ms": 1710000000000, "received_ms": 1710000000050,
                "bids": [["0.57", "13"]], "asks": [["0.65000000001", "12.125"], ["0.60", "2e-1"]],
            },
            {
                "leg": "west-no", "event_ms": 1710000000001, "received_ms": 1710000000050,
                "bids": [["0.31", "2"]], "asks": [["0.40", "5"]],
            },
        ])
        legs = ["west, yes", "west-no"]
        selected, issues = select_books(prepare_books(rows, legs), legs, 1710000000050, 50, 1)
        self.assertEqual(issues, [])
        self.assertEqual(selected["west, yes"]["asks"], [
            (Fraction("0.60"), Fraction("0.2")),
            (Fraction("0.65000000001"), Fraction("12.125")),
        ])

    def test_explicit_empty_books_and_missing_legs_are_distinct(self):
        rows = self.load_csv(HEADER + "a,empty-leg,,15,empty,,\nb,bid-only,,15,bid,.4,7\n")
        legs = ["empty-leg", "bid-only", "absent-leg"]
        selected, issues = select_books(prepare_books(rows, legs), legs, 15, 0, 0)
        self.assertEqual(rows[0], {
            "leg": "empty-leg", "event_ms": None, "received_ms": 15, "bids": [], "asks": [],
        })
        self.assertEqual(selected["bid-only"]["bids"], [(Fraction("0.4"), 7)])
        self.assertEqual(issues, [
            {"code": "missing_asks", "leg": "empty-leg"},
            {"code": "missing_asks", "leg": "bid-only"},
            {"code": "no_book", "leg": "absent-leg"},
        ])

    def test_conflicting_book_tie_is_preserved_for_replay(self):
        rows = self.load_csv(HEADER + "first,yes,12,13,ask,0.57,10\nsecond,yes,12,13,ask,0.58,10\n")
        index = prepare_books(rows, ["yes"])
        self.assertEqual(len(rows), 2)
        selected, issues = select_books(index, ["yes"], 13, 1, 0)
        self.assertEqual(selected, {})
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assertEqual((issue["code"], issue["leg"], issue["event_ms"]), ("ambiguous_book", "yes", 12))
        self.assertEqual(len({row["levels_sha256"] for row in issue["book_versions"]}), 2)

    def test_header_only_is_a_valid_empty_capture(self):
        self.assertEqual(self.load_csv(HEADER), [])

    def test_schema_and_rows_fail_with_context(self):
        cases = [
            ("", "header missing required columns"),
            (HEADER.rstrip() + ",leg\n", "duplicate column names"),
            (HEADER + 'a,yes,12,13,ask,"0.5,1\n', "CSV line 2"),
            (HEADER + "a,yes,12,13,ask,0.5\n", "line 2: expected 7 columns"),
            (HEADER + "a,yes,12,13,ask,0.5,1,x\n", "line 2: expected 7 columns"),
            (HEADER + ",yes,12,13,ask,0.5,1\n", "snapshot_id and leg must be nonempty"),
            (HEADER + "a,yes,-12,13,ask,0.5,1\n", "event_ms must be a nonnegative integer"),
            (HEADER + "a,yes,12,,ask,0.5,1\n", "received_ms must be a nonnegative integer"),
            (HEADER + "a,yes,12,13.9,ask,0.5,1\n", "received_ms must be a nonnegative integer"),
            (HEADER + "a,yes,12,13,sell,0.5,1\n", "side must be bid, ask or empty"),
            (HEADER + "a,yes,12,13,ask,,1\n", "bid and ask rows require price and size"),
            (HEADER + "a,yes,12,13,ask,0.5,\n", "bid and ask rows require price and size"),
            (HEADER + "a,yes,12,13,ask,NaN,2\n", "snapshot 'a'.*finite decimal string"),
            (HEADER + "a,yes,12,13,ask,1.2,2\n", "snapshot 'a'.*price must be in"),
            (HEADER + "a,yes,12,13,ask,0.5,0\n", "snapshot 'a'.*quantity must be positive"),
            (HEADER + "a,yes,12,13,empty,0.5,\n", "requires one row with blank price and size"),
            (HEADER + "a,yes,12,13,empty,,\na,yes,12,13,empty,,\n", "must have exactly one row"),
            (HEADER + "a,yes,12,13,empty,,\na,yes,12,13,bid,0.4,2\n", "must have exactly one row"),
            (HEADER + "a,yes,12,13,bid,0.4,2\na,yes,12,13,empty,,\n", "requires one row with blank"),
        ]
        for content, message in cases:
            with self.subTest(content=content):
                with self.assertRaisesRegex(ValueError, message):
                    self.load_csv(content)

    def test_snapshot_identity_and_duplicate_levels_are_checked(self):
        original = "a,yes,12,13,ask,0.50,1\n"
        changes = ["a,no,12,13,bid,0.44,1\n", "a,yes,11,13,bid,0.44,1\n",
                   "a,yes,12,14,bid,0.44,1\n", "a,yes,,13,bid,0.44,1\n"]
        for changed in changes:
            with self.subTest(changed=changed):
                with self.assertRaisesRegex(ValueError, "line 3: inconsistent leg or timestamps for snapshot 'a'"):
                    self.load_csv(HEADER + original + changed)
        with self.assertRaisesRegex(ValueError, "snapshot 'a'.*duplicate price level"):
            self.load_csv(HEADER + original + "a,yes,12,13,ask,5e-1,2\n")
