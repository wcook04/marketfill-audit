import unittest
from fractions import Fraction

from marketfill_audit.economics import evaluate_size, format_amount, parse_decimal, prepare_terms


LEGS = ("yes", "no")
BINARY_STATES = {"event": {"yes": "1", "no": "0"}, "other": {"yes": "0", "no": "1"}}
NO_FEES = {leg: {"model": "none"} for leg in LEGS}


def _levels(*levels):
    return [(parse_decimal(price), parse_decimal(size)) for price, size in levels]


class TestAmounts(unittest.TestCase):
    def test_plain_decimals_round_trip_without_rounding(self):
        for supplied, canonical in (
            ("+001.23000", "1.23"),
            ("-000.00", "0"),
            ("-0.001", "-0.001"),
            ("0.999999999999999999999999999999999999", "0.999999999999999999999999999999999999"),
        ):
            with self.subTest(supplied=supplied):
                self.assertEqual(format_amount(parse_decimal(supplied)), canonical)

    def test_rejects_non_plain_decimals(self):
        invalid_values = (1, " .5", ".5", "5.", "1e-2", "1/2", "1_000", "1\n", "１", "NaN", "0" * 129)
        for invalid in invalid_values:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_decimal(invalid)

    def test_rejects_nonterminating_fraction_at_output_boundary(self):
        with self.assertRaisesRegex(ValueError, "terminating decimal"):
            format_amount(Fraction(1, 3))


class TestEconomics(unittest.TestCase):
    def test_depth_walk_and_state_receipts(self):
        books = {"yes": _levels(("0.25", "1.5"), ("0.35", "3")), "no": _levels(("0.55", "3"))}
        states = {**BINARY_STATES, "mixed": {"yes": "0.75", "no": "0.5"}}
        fees = {
            "yes": {"model": "quadratic", "rate": "0.2"},
            "no": {"model": "per_share", "rate": "0.01"},
        }
        result = evaluate_size(books, LEGS, prepare_terms(LEGS, states, fees), Fraction(2))

        self.assertEqual(result["status"], "modeled_surplus")
        self.assertEqual(result["top_of_book_cost"], "1.6")
        self.assertEqual(result["gross_cost"], "1.65")
        self.assertEqual(result["depth_cost_increase"], "0.05")
        self.assertEqual(result["estimated_fees"], "0.099")
        self.assertEqual(result["modeled_cost"], "1.749")
        self.assertEqual(result["worst_payout"], "2")
        self.assertEqual(result["worst_net"], "0.251")
        self.assertEqual(result["binding_states"], ["event", "other"])
        self.assertEqual(result["per_state"]["mixed"], {"payout": "2.5", "net": "0.751"})
        self.assertEqual(
            result["per_leg"]["yes"]["fills"],
            [
                {"price": "0.25", "size": "1.5", "gross_cost": "0.375", "estimated_fee": "0.05625"},
                {"price": "0.35", "size": "0.5", "gross_cost": "0.175", "estimated_fee": "0.02275"},
            ],
        )

    def test_fees_can_flip_a_top_level_discount_or_produce_break_even(self):
        books = {leg: _levels(("0.49", "10")) for leg in LEGS}
        for rate, status, net in (
            ("0", "modeled_surplus", "0.02"),
            ("0.01", "no_modeled_surplus", "0"),
            ("0.011", "no_modeled_surplus", "-0.002"),
        ):
            with self.subTest(rate=rate):
                fees = {leg: {"model": "per_share", "rate": rate} for leg in LEGS}
                terms = prepare_terms(LEGS, BINARY_STATES, fees)
                result = evaluate_size(books, LEGS, terms, Fraction(1))
                self.assertEqual(result["status"], status)
                self.assertEqual(result["worst_net"], net)

    def test_void_state_can_bind_despite_profitable_binary_states(self):
        books = {leg: _levels(("0.45", "10")) for leg in LEGS}
        states = {**BINARY_STATES, "void": {"yes": "0.25", "no": "0.25"}}
        result = evaluate_size(books, LEGS, prepare_terms(LEGS, states, NO_FEES), Fraction(1))
        self.assertEqual(result["status"], "no_modeled_surplus")
        self.assertEqual(result["binding_states"], ["void"])
        self.assertEqual(result["per_state"]["event"]["net"], "0.1")
        self.assertEqual(result["worst_net"], "-0.4")

    def test_unknown_fee_keeps_gross_payout_and_known_leg_receipts(self):
        books = {leg: _levels(("0.45", "10")) for leg in LEGS}
        fees = {"yes": {"model": "unknown"}, "no": {"model": "per_share", "rate": "0.01"}}
        result = evaluate_size(books, LEGS, prepare_terms(LEGS, BINARY_STATES, fees), Fraction(2))
        self.assertEqual(result["status"], "fees_unknown")
        self.assertEqual(result["gross_cost"], "1.8")
        self.assertEqual(result["per_leg"]["no"]["estimated_fees"], "0.02")
        self.assertIsNone(result["per_leg"]["yes"]["fills"][0]["estimated_fee"])
        self.assertEqual(result["per_state"]["event"], {"payout": "2", "net": None})
        self.assertIsNone(result["modeled_cost"])
        self.assertIsNone(result["worst_net"])

    def test_partial_fills_do_not_produce_a_completed_basket(self):
        books = {"yes": _levels(("0.2", "1")), "no": _levels(("0.3", "2"))}
        terms = prepare_terms(LEGS, BINARY_STATES, NO_FEES)
        result = evaluate_size(books, LEGS, terms, Fraction(2))
        self.assertEqual(result["status"], "insufficient_depth")
        self.assertEqual(result["top_of_book_cost"], "1")
        self.assertEqual(result["per_leg"]["yes"]["filled_size"], "1")
        self.assertEqual(result["per_leg"]["yes"]["gross_cost"], "0.2")
        self.assertEqual(result["per_leg"]["no"]["filled_size"], "2")
        self.assertEqual(result["per_state"]["event"], {"payout": None, "net": None})
        for field in ("gross_cost", "estimated_fees", "modeled_cost", "worst_payout", "worst_net"):
            self.assertIsNone(result[field])

    def test_empty_ask_side_is_insufficient_depth(self):
        books = {"yes": [], "no": _levels(("0.3", "2"))}
        terms = prepare_terms(LEGS, BINARY_STATES, NO_FEES)
        result = evaluate_size(books, LEGS, terms, Fraction(2))
        self.assertEqual(result["status"], "insufficient_depth")
        self.assertIsNone(result["top_of_book_cost"])
        self.assertEqual(result["per_leg"]["yes"]["fills"], [])
        self.assertEqual(result["per_leg"]["yes"]["depth_available"], "0")

    def test_tiny_exact_surplus_survives_high_precision_products(self):
        books = {
            "yes": _levels((("0." + "9" * 35), "1")),
            "no": _levels(("0", "1")),
        }
        size = parse_decimal("0." + "0" * 34 + "1")
        result = evaluate_size(books, LEGS, prepare_terms(LEGS, BINARY_STATES, NO_FEES), size)
        self.assertEqual(result["status"], "modeled_surplus")
        self.assertEqual(result["worst_net"], "0." + "0" * 69 + "1")

    def test_split_identical_ask_prices_preserves_economics(self):
        fees = {leg: {"model": "quadratic", "rate": "0.015"} for leg in LEGS}
        terms = prepare_terms(LEGS, BINARY_STATES, fees)
        combined = {leg: _levels(("0.48", "5")) for leg in LEGS}
        split = {leg: _levels(("0.48", "1"), ("0.48", "4")) for leg in LEGS}
        combined_result = evaluate_size(combined, LEGS, terms, Fraction(3))
        split_result = evaluate_size(split, LEGS, terms, Fraction(3))
        for field in ("gross_cost", "estimated_fees", "worst_net", "per_state", "status"):
            self.assertEqual(combined_result[field], split_result[field])

    def test_rejects_missing_or_invalid_terms(self):
        cases = (
            ({}, NO_FEES, "at least one settlement state"),
            ({"event": {"yes": "1"}}, NO_FEES, "exactly the requested legs"),
            ({"event": {"yes": "1.01", "no": "0"}}, NO_FEES, "between 0 and 1"),
            ({"event": {"yes": True, "no": "0"}}, NO_FEES, "decimal string"),
            (BINARY_STATES, {"yes": {"model": "none"}}, "exactly the requested legs"),
            (BINARY_STATES, {**NO_FEES, "yes": {"model": "per_share"}}, "invalid fee model"),
            (
                BINARY_STATES,
                {**NO_FEES, "yes": {"model": "quadratic", "rate": "-1"}},
                "nonnegative",
            ),
            (
                BINARY_STATES,
                {**NO_FEES, "yes": {"model": "none", "rate": "0"}},
                "invalid fee model",
            ),
        )
        for states, fees, error in cases:
            with self.subTest(states=states, fees=fees), self.assertRaisesRegex(ValueError, error):
                prepare_terms(LEGS, states, fees)
