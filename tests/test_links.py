import csv
import hashlib
import io
import json
import random
import tempfile
import unittest
from pathlib import Path

from marketfill_audit.links import LINK_ROW_FIELDS, audit_links, write_link_rows


DECISIONS_HEADER = "id,series,event_ms,decision_ms,feature_id\n"
FEATURES_HEADER = "id,series,event_ms,received_ms,value\n"


class FeatureLinkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.decisions = Path(directory.name) / "decisions.csv"
        self.features = Path(directory.name) / "features.csv"

    def audit(self, decisions, features, **options):
        self.decisions.write_bytes((DECISIONS_HEADER + decisions).encode())
        self.features.write_bytes((FEATURES_HEADER + features).encode())
        return audit_links(self.decisions, self.features, **{"max_age_ms": 30, **options})

    def test_receipt_cutoff_source_window_and_all_tied_candidates(self):
        report = self.audit(
            "0001,btc,100,120,late\n0002,btc,100,120,late\n",
            "late,btc,99,113,2.51\nlate-tie,btc,96,112,9\nfuture,btc,101,100,9\n"
            "old,btc,95,110,9\nexpensive,btc,96,110,2.50\ncheap,btc,96,107,2.49\n",
            processing_ms=10,
        )
        row, repeated = report["rows"]
        self.assertEqual(repeated, {**row, "decision_id": "0002"})
        self.assertEqual(row["decision_id"], "0001")
        self.assertEqual(row["receipt_cutoff_ms"], 110)
        self.assertEqual(row["original_feature_id"], "late")
        self.assertEqual(row["original_status"], "ineligible")
        self.assertEqual(row["original_issues"], ["late_receipt"])
        self.assertEqual(row["original_age_ms"], 1)
        self.assertEqual(row["original_receipt_margin_ms"], -3)
        self.assertEqual(row["replacement_status"], "ambiguous_tie")
        self.assertEqual(row["replacement_event_ms"], 96)
        self.assertEqual(row["replacement_age_ms"], 4)
        self.assertEqual(row["replacement_candidates"], [
            {"id": "cheap", "event_ms": 96, "received_ms": 107, "value": "2.49"},
            {"id": "expensive", "event_ms": 96, "received_ms": 110, "value": "2.50"},
        ])
        self.assertEqual(row["replacement_min_value"], "2.49")
        self.assertEqual(row["replacement_max_value"], "2.5")
        self.assertIs(row["original_outside_replacement_range"], True)
        self.assertEqual(report["summary"]["distinct_original_feature_ids"], 1)
        self.assertEqual(report["summary"]["late_source_eligible_originals"], 2)
        self.assertEqual(report["summary"]["original_outside_replacement_range"], 2)

    def test_identical_ties_and_ages_at_inclusive_boundary(self):
        report = self.audit(
            "a,btc,15,20,b\nb,btc,10,19,a\n",
            "b,btc,10,20,+0.100\na,btc,10,19,0.1\nold,btc,9,18,1\n",
            max_age_ms=5,
        )
        first, second = report["rows"]
        self.assertEqual(first["original_status"], "eligible")
        self.assertEqual(first["original_receipt_margin_ms"], 0)
        self.assertIs(first["original_outside_replacement_range"], False)
        self.assertEqual(first["replacement_status"], "identical_tie")
        self.assertEqual(first["replacement_min_value"], "0.1")
        self.assertEqual(first["replacement_max_value"], "0.1")
        self.assertEqual([row["id"] for row in first["replacement_candidates"]], ["a", "b"])
        self.assertEqual(second["replacement_status"], "unique")
        self.assertEqual(second["replacement_age_ms"], 0)

    def test_original_identity_and_absent_replacement_reasons(self):
        report = self.audit(
            "a,btc,12,20,foreign\nb,btc,100,20,missing\nc,btc,9,20,\n"
            "d,missing,10,20,\ne,btc,10,10,same\nf,btc,8,20,same\n"
            "g,btc,12,20,future\nh,btc,40,30,future\n",
            "foreign,eth,11,11,0\nsame,btc,10,11,0\nfuture,btc,30,31,1\n",
            max_age_ms=5,
        )
        rows = {row["decision_id"]: row for row in report["rows"]}
        self.assertEqual(rows["a"]["original_issues"], ["wrong_series"])
        self.assertEqual(rows["a"]["original_series"], "eth")
        self.assertIsNone(rows["a"]["original_outside_replacement_range"])
        self.assertEqual(rows["b"]["original_status"], "missing_feature")
        self.assertEqual(rows["b"]["original_feature_id"], "missing")
        self.assertIsNone(rows["b"]["original_event_ms"])
        self.assertEqual(rows["b"]["replacement_issue"], "stale_sources")
        self.assertEqual(rows["c"]["original_status"], "missing_link")
        self.assertEqual(rows["c"]["replacement_issue"], "no_backward_source")
        self.assertEqual(rows["d"]["replacement_issue"], "missing_series")
        self.assertEqual(rows["e"]["replacement_issue"], "all_received_late")
        self.assertEqual(rows["f"]["original_issues"], ["future_source"])
        self.assertEqual(rows["f"]["original_age_ms"], -2)
        self.assertEqual(rows["g"]["original_issues"], ["future_source", "late_receipt"])
        self.assertEqual(rows["h"]["original_issues"], ["stale_source", "late_receipt"])
        self.assertEqual(report["summary"]["original_issue_counts"]["late_receipt"], 3)

    def test_hashes_and_csv_witnesses(self):
        report = self.audit('a,"btc,usd",5,10,00\n', '00,"btc,usd",5,10,0.3\n')
        for path, name in ((self.decisions, "decisions"), (self.features, "features")):
            file = path.read_bytes()
            self.assertEqual(report["inputs"][name], {
                "sha256": hashlib.sha256(file).hexdigest(), "bytes": len(file), "rows": 1,
            })
        json.dumps(report, allow_nan=False)
        stream = io.StringIO()
        write_link_rows(report["rows"], stream)
        reader = csv.DictReader(io.StringIO(stream.getvalue()))
        self.assertEqual(reader.fieldnames, list(LINK_ROW_FIELDS))
        row = next(reader)
        self.assertEqual(row["series"], "btc,usd")
        self.assertEqual(row["original_feature_id"], "00")
        self.assertEqual(row["original_outside_replacement_range"], "false")
        self.assertEqual(json.loads(row["original_issues"]), [])
        self.assertEqual(json.loads(row["replacement_candidates"])[0]["id"], "00")

    def test_rejects_malformed_data_and_policy(self):
        for decisions, features, error in (
            ("a,btc,5,10,\na,btc,5,10,\n", "", "duplicate id"),
            ("a,btc,5,10,\n", "x,btc,1,1,1\nx,other,1,1,1\n", "duplicate id"),
            ("a,btc,-1,10,\n", "", "event_ms"),
            ("a,btc,1,9223372036854775808,\n", "", "decision_ms"),
            ("a,btc,5,10,\n", "x,btc,1,1.0,1\n", "received_ms"),
            ("a,btc,5,10,\n", "x,btc,1,1,NaN\n", "decimal"),
            ("a,btc,5,10,\n", "x,btc,1,1,infinity\n", "decimal"),
            ("a,btc,5,10,\n", "x,btc,1,1,1e3\n", "decimal"),
            ("a,btc,5,10,\n", "x,btc,1,1,1,extra\n", "expected 5 columns"),
            ('"a,btc,5,10,\n', "", "malformed CSV"),
            ("a, btc,5,10,\n", "", "identifier"),
        ):
            with self.subTest(decisions=decisions, features=features):
                with self.assertRaisesRegex(ValueError, error):
                    self.audit(decisions, features)
        for argument in ({"max_age_ms": True}, {"max_age_ms": -1}, {"processing_ms": 0.1}):
            with self.subTest(argument=argument), self.assertRaises(ValueError):
                self.audit("", "", **argument)

        self.decisions.write_bytes(b"wrong,header\n")
        with self.assertRaisesRegex(ValueError, "expected header"):
            audit_links(self.decisions, self.features, max_age_ms=10)

    def test_index_agrees_with_an_exhaustive_search(self):
        sample = random.Random(6)
        features = [(str(i), sample.choice("ab"), sample.randrange(100), sample.randrange(130), str(i))
                    for i in range(250)]
        decisions = [(str(i), sample.choice("abc"), sample.randrange(100), sample.randrange(130), "0")
                     for i in range(300)]
        sample.shuffle(features)
        sample.shuffle(decisions)

        def render(rows):
            return "".join(",".join(map(str, row)) + "\n" for row in rows)

        report = self.audit(render(decisions), render(features), max_age_ms=17, processing_ms=7)
        for (_, series, event, decision, _), actual in zip(decisions, report["rows"], strict=True):
            eligible = [row for row in features if row[1] == series and event - 17 <= row[2] <= event
                        and row[3] <= decision - 7]
            latest = max((row[2] for row in eligible), default=None)
            expected = sorted((row for row in eligible if row[2] == latest), key=lambda row: (row[3], row[0]))
            self.assertEqual([row["id"] for row in actual["replacement_candidates"]],
                             [row[0] for row in expected])
            self.assertEqual(actual["replacement_event_ms"], latest)
