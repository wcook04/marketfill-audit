import copy
import hashlib
import json
import unittest

from marketfill_audit.audit import audit_case


def snapshot(leg, event_ms, received_ms, price):
    return {
        "leg": leg,
        "event_ms": event_ms,
        "received_ms": received_ms,
        "bids": [],
        "asks": [[price, "10"]],
    }


def quote_case():
    return {
        "schema_version": 1,
        "title": "Synthetic quote claim",
        "currency": "USD",
        "assumptions": ["The listed settlement states cover all payouts in this example."],
        "notes": {"left": "The left contract pays one unit."},
        "legs": ["left", "right"],
        "states": {"left": {"left": "1", "right": "0"}, "right": {"left": "0", "right": "1"}},
        "fees": {"left": {"model": "none"}, "right": {"model": "none"}},
        "max_age_ms": 30,
        "max_skew_ms": 10,
        "snapshots": [
            snapshot("left", 90, 98, "0.54"),
            snapshot("left", 92, 108, "0.4"),
            snapshot("right", 90, 90, "0.5"),
        ],
        "decisions": [
            {"id": "before", "at_ms": 95, "sizes": ["1"]},
            {"id": "interim", "at_ms": 100, "sizes": ["1", "20"]},
            {"id": "after", "at_ms": 108, "sizes": ["1"]},
        ],
    }


class AuditTests(unittest.TestCase):
    def test_comparison_distinguishes_unavailable_and_evaluated_loss(self):
        result = audit_case(quote_case())
        before, interim, after = result["decisions"]
        self.assertEqual(before["receipt"]["results"], [])
        self.assertEqual(before["receipt"]["issues"], [{"code": "no_book", "leg": "left"}])
        self.assertEqual(before["comparisons"][0]["receipt_status"], "unavailable")
        self.assertEqual(before["comparisons"][0]["event_status"], "modeled_surplus")

        comparison = interim["comparisons"][0]
        self.assertEqual(comparison["receipt_status"], "no_modeled_surplus")
        self.assertEqual(comparison["receipt_worst_net"], "-0.04")
        self.assertEqual(comparison["event_worst_net"], "0.1")
        self.assertEqual(comparison["event_minus_receipt_worst_net"], "0.14")
        self.assertEqual(comparison["event_minus_receipt_modeled_cost"], "-0.14")
        self.assertEqual(comparison["first_differing_leg"], "left")
        self.assertEqual(comparison["clock_witness"], {
            "leg": "left", "at_ms": 100, "event_ms": 92, "received_ms": 108,
            "late_by_ms": 8, "receipt_event_ms": 90, "receipt_received_ms": 98,
        })
        self.assertEqual(interim["event"]["books"]["left"]["asks"], [["0.4", "10"]])
        self.assertEqual(interim["comparisons"][1]["receipt_status"], "insufficient_depth")
        self.assertEqual(after["receipt"], after["event"])
        self.assertIsNone(after["comparisons"][0]["clock_witness"])
        self.assertIsNone(after["comparisons"][0]["first_differing_leg"])

        summary = result["summary"]
        self.assertEqual(summary["decision_count"], 3)
        self.assertEqual(summary["decision_size_count"], 4)
        self.assertEqual(summary["receipt_status_counts"], {
            "unavailable": 1, "insufficient_depth": 1, "fees_unknown": 0,
            "no_modeled_surplus": 1, "modeled_surplus": 1,
        })
        self.assertEqual(summary["event_status_counts"]["modeled_surplus"], 3)
        self.assertEqual(summary["event_positive_lost_on_receipt"], 2)
        self.assertEqual(summary["event_positive_lost_on_receipt_by_status"], {
            "unavailable": 1, "insufficient_depth": 0, "fees_unknown": 0,
            "no_modeled_surplus": 1,
        })

    def test_same_status_preserves_long_exact_cost_and_net_deltas(self):
        case = quote_case()
        case["snapshots"][0]["asks"][0][0] = "1e-128"
        case["snapshots"][1]["asks"][0][0] = "0"
        case["decisions"] = [{"id": "same-status", "at_ms": 100, "sizes": ["0.01"]}]
        comparison = audit_case(case)["decisions"][0]["comparisons"][0]
        epsilon = "0." + "0" * 129 + "1"
        self.assertEqual(comparison["receipt_status"], "modeled_surplus")
        self.assertEqual(comparison["event_status"], "modeled_surplus")
        self.assertEqual(comparison["event_minus_receipt_gross_cost"], "-" + epsilon)
        self.assertEqual(comparison["event_minus_receipt_modeled_cost"], "-" + epsilon)
        self.assertEqual(comparison["event_minus_receipt_worst_net"], epsilon)

    def test_a_bad_selected_book_remains_as_evidence_and_blocks_scoring(self):
        case = quote_case()
        crossed = case["snapshots"][0]
        crossed["bids"] = [["0.6", "5"]]
        decision = audit_case(case)["decisions"][1]
        self.assertEqual(decision["receipt"]["books"]["left"]["bids"], [["0.6", "5"]])
        self.assertEqual(decision["receipt"]["issues"], [
            {"code": "crossed_or_locked_book", "leg": "left"},
        ])
        self.assertEqual(decision["receipt"]["results"], [])
        self.assertEqual(decision["comparisons"][0]["receipt_status"], "unavailable")
        self.assertEqual(decision["comparisons"][0]["event_status"], "modeled_surplus")

    def test_future_receipt_leaves_the_receipt_replay_unchanged(self):
        case = quote_case()
        complete = audit_case(case)
        case["snapshots"] = [row for row in case["snapshots"] if row["received_ms"] <= 95]
        prefix = audit_case(case)
        old_decision, full_decision = prefix["decisions"][0], complete["decisions"][0]
        self.assertEqual(old_decision["receipt"], full_decision["receipt"])
        self.assertEqual(old_decision["comparisons"][0]["event_status"], "unavailable")
        self.assertEqual(full_decision["comparisons"][0]["event_status"], "modeled_surplus")
        self.assertIsNone(old_decision["comparisons"][0]["clock_witness"])
        self.assertEqual(full_decision["comparisons"][0]["clock_witness"]["late_by_ms"], 13)

    def test_clock_witness_can_be_a_later_leg_than_first_difference(self):
        case = quote_case()
        case["snapshots"] = [snapshot("left", None, 95, "0.4"), snapshot("right", 90, 110, "0.5")]
        decision = audit_case(case)["decisions"][1]
        comparison = decision["comparisons"][0]
        self.assertEqual(comparison["first_differing_leg"], "left")
        self.assertEqual(comparison["clock_witness"]["leg"], "right")
        self.assertEqual(comparison["clock_witness"]["late_by_ms"], 10)
        self.assertEqual(comparison["receipt_status"], "unavailable")
        self.assertEqual(comparison["event_status"], "unavailable")

    def test_late_conflicting_version_names_ambiguity_without_scoring_event_replay(self):
        case = quote_case()
        case["snapshots"][1]["event_ms"] = 90
        before, interim, after = audit_case(case)["decisions"]
        comparison = interim["comparisons"][0]
        self.assertEqual(comparison["first_differing_leg"], "left")
        self.assertEqual(comparison["clock_witness"], {
            "kind": "late_book_conflict",
            "leg": "left", "at_ms": 100, "event_ms": 90, "received_ms": 108,
            "late_by_ms": 8, "receipt_event_ms": 90, "receipt_received_ms": 98,
        })
        self.assertEqual(comparison["receipt_status"], "no_modeled_surplus")
        self.assertEqual(comparison["event_status"], "unavailable")
        self.assertEqual(interim["event"]["results"], [])
        self.assertEqual(interim["event"]["issues"][0]["code"], "ambiguous_book")
        self.assertIsNone(before["comparisons"][0]["clock_witness"])
        self.assertEqual(after["receipt"], after["event"])
        self.assertIsNone(after["comparisons"][0]["clock_witness"])

    def test_conflicting_versions_of_a_newer_book_do_not_label_an_older_book_as_a_version(self):
        case = quote_case()
        case["snapshots"].append(snapshot("left", 92, 109, "0.6"))
        decision = audit_case(case)["decisions"][1]
        comparison = decision["comparisons"][0]
        self.assertEqual(decision["receipt"]["books"]["left"]["event_ms"], 90)
        self.assertEqual(decision["event"]["issues"][0]["event_ms"], 92)
        self.assertEqual(comparison["first_differing_leg"], "left")
        self.assertIsNone(comparison["clock_witness"])

    def test_unknown_fees_preserve_observed_cost_changes(self):
        case = quote_case()
        case["fees"]["right"] = {"model": "unknown"}
        comparison = audit_case(case)["decisions"][1]["comparisons"][0]
        self.assertEqual(comparison["event_status"], "fees_unknown")
        self.assertEqual(comparison["receipt_status"], "fees_unknown")
        self.assertEqual(comparison["event_minus_receipt_gross_cost"], "-0.14")
        self.assertIsNone(comparison["event_minus_receipt_modeled_cost"])
        self.assertIsNone(comparison["event_minus_receipt_worst_net"])

    def test_normalized_case_hash_and_json_result(self):
        original = quote_case()
        original["snapshots"][0]["asks"].append(["0.63", "20"])
        case = copy.deepcopy(original)
        case["snapshots"].reverse()
        case["snapshots"][-1]["asks"].reverse()
        case["snapshots"][-1]["asks"][-1][0] = "0.54000"
        case["states"]["left"]["left"] = "1.000"
        case["decisions"][1]["sizes"][0] = "+01.0"
        before_call = copy.deepcopy(case)
        result = audit_case(case)
        self.assertEqual(result, audit_case(original))
        self.assertEqual(case, before_call)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        case["snapshots"][0]["event_ms"] += 1
        self.assertNotEqual(audit_case(case)["case_sha256"], result["case_sha256"])

    def test_hash_uses_compact_sorted_utf8_for_normalized_input(self):
        case = quote_case()
        case["title"] = "Marché"
        case["snapshots"] = []
        contents = json.dumps(case, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(
            audit_case(case)["case_sha256"], hashlib.sha256(contents.encode("utf-8")).hexdigest(),
        )

    def test_empty_notes_are_the_normalized_default(self):
        case = quote_case()
        del case["notes"]
        self.assertEqual(audit_case(case), audit_case({**case, "notes": {}}))

    def test_rejects_bad_case_fields_and_values(self):
        invalid_fields = (
            ("schema_version", True, "schema_version must be 1"),
            ("schema_version", 1.0, "schema_version must be 1"),
            ("title", " ", "title must be a nonempty string"),
            ("currency", 3, "currency must be a nonempty string"),
            ("assumptions", [], "assumptions must be a nonempty array"),
            ("legs", ["left", "left"], "distinct, nonempty strings"),
            ("max_skew_ms", False, "max_skew_ms must be a nonnegative integer"),
            ("max_age_ms", -1, "max_age_ms must be a nonnegative integer"),
            ("notes", {"unknown": "text"}, "notes must map declared settlement states"),
            ("notes", {"left": None}, "must be a nonempty string"),
            ("decisions", [], "decisions must be a nonempty array"),
            ("other", "x", "case has unexpected fields"),
        )
        for field, value, message in invalid_fields:
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, message):
                audit_case({**quote_case(), field: value})

    def test_rejects_bad_or_duplicate_decision_inputs(self):
        case = quote_case()
        case["decisions"][1]["id"] = "before"
        with self.assertRaisesRegex(ValueError, "duplicate decision id 'before'"):
            audit_case(case)
        row = {"id": "a", "at_ms": 1, "sizes": ["1"]}
        for replacement, message in (
            ({"id": []}, "id must be a nonempty string"),
            ({"at_ms": True}, "at_ms must be a nonnegative integer"),
            ({"size": "2"}, "unexpected fields"),
            ({"sizes": [1]}, "expected a plain decimal string"),
            ({"sizes": ["1", "1.000"]}, "unique, positive quantities"),
            ({"sizes": ["0"]}, "unique, positive quantities"),
        ):
            with self.subTest(row=replacement), self.assertRaisesRegex(ValueError, message):
                audit_case({**case, "decisions": [{**row, **replacement}]})
