"""Exact costs and state-contingent payouts for an equal-quantity buy basket."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction


_DECIMAL = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")
_MAX_DECIMAL_LENGTH = 128
_ZERO = Fraction(0)


def parse_decimal(value: str) -> Fraction:
    """Parse a plain decimal string without rounding."""
    if (
        not isinstance(value, str)
        or len(value) > _MAX_DECIMAL_LENGTH
        or _DECIMAL.fullmatch(value) is None
    ):
        raise ValueError("expected a plain decimal string of at most 128 characters")
    return Fraction(value)


def format_amount(value: Fraction) -> str:
    """Render an exact terminating decimal in fixed-point form."""
    denominator = value.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        raise ValueError("amount does not have a terminating decimal expansion")

    places = max(twos, fives)
    if not places:
        return str(value.numerator)
    scaled = abs(value.numerator) * 2 ** (places - twos) * 5 ** (places - fives)
    digits = str(scaled).rjust(places + 1, "0")
    sign = "-" if value < 0 else ""
    return f"{sign}{digits[:-places]}.{digits[-places:]}"


@dataclass(frozen=True)
class _Fee:
    model: str
    rate: Fraction = _ZERO

    def estimate(self, price: Fraction, size: Fraction) -> Fraction | None:
        if self.model == "unknown":
            return None
        if self.model == "quadratic":
            return self.rate * price * (1 - price) * size
        return self.rate * size


@dataclass(frozen=True)
class Terms:
    legs: tuple[str, ...]
    states: Mapping[str, Mapping[str, Fraction]]
    fees: Mapping[str, _Fee]


def _read_amount(value: object, label: str) -> Fraction:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a decimal string")
    try:
        return parse_decimal(value)
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc


def prepare_terms(legs: Sequence[str], states: object, fees: object) -> Terms:
    """Validate the leg sets, payout matrix, and explicitly declared fee models."""
    if (
        not isinstance(legs, Sequence)
        or isinstance(legs, str)
        or not legs
        or any(not isinstance(leg, str) or not leg.strip() for leg in legs)
        or len(set(legs)) != len(legs)
    ):
        raise ValueError("legs must contain distinct, nonempty strings")
    leg_names = set(legs)
    if not isinstance(states, dict) or not states:
        raise ValueError("states must contain at least one settlement state")
    if any(not isinstance(name, str) or not name.strip() for name in states):
        raise ValueError("settlement state names must be nonempty strings")

    payouts = {}
    for state, amounts in sorted(states.items()):
        if not isinstance(amounts, dict) or amounts.keys() != leg_names:
            raise ValueError(f"state {state!r} must specify payouts for exactly the requested legs")
        payouts[state] = {}
        for leg in legs:
            label = f"payout for leg {leg!r} in state {state!r}"
            amount = _read_amount(amounts[leg], label)
            if not 0 <= amount <= 1:
                raise ValueError(f"{label} must be between 0 and 1")
            payouts[state][leg] = amount

    if not isinstance(fees, dict) or fees.keys() != leg_names:
        raise ValueError("fees must specify a model for exactly the requested legs")
    models = {}
    for leg in legs:
        spec = fees[leg]
        if not isinstance(spec, dict):
            raise ValueError(f"fee for leg {leg!r} must be an object")
        model = spec.get("model")
        if model in ("none", "unknown") and spec.keys() == {"model"}:
            models[leg] = _Fee(model)
        elif model in ("per_share", "quadratic") and spec.keys() == {"model", "rate"}:
            rate = _read_amount(spec["rate"], f"fee rate for leg {leg!r}")
            if rate < 0:
                raise ValueError(f"fee rate for leg {leg!r} must be nonnegative")
            models[leg] = _Fee(model, rate)
        else:
            raise ValueError(f"invalid fee model or parameters for leg {leg!r}")
    return Terms(tuple(legs), payouts, models)


@dataclass(frozen=True)
class _Fill:
    price: Fraction
    size: Fraction
    gross_cost: Fraction
    estimated_fee: Fraction | None

    def receipt(self) -> dict:
        return {
            "price": format_amount(self.price),
            "size": format_amount(self.size),
            "gross_cost": format_amount(self.gross_cost),
            "estimated_fee": _amount_or_none(self.estimated_fee),
        }


def _amount_or_none(value: Fraction | None) -> str | None:
    return None if value is None else format_amount(value)


@dataclass(frozen=True)
class _LegResult:
    fills: list[_Fill]
    filled_size: Fraction
    depth_available: Fraction
    top_of_book_cost: Fraction | None
    gross_cost: Fraction
    estimated_fees: Fraction | None

    def receipt(self) -> dict:
        return {
            "fills": [fill.receipt() for fill in self.fills],
            "filled_size": format_amount(self.filled_size),
            "depth_available": format_amount(self.depth_available),
            "top_of_book_cost": _amount_or_none(self.top_of_book_cost),
            "gross_cost": format_amount(self.gross_cost),
            "estimated_fees": _amount_or_none(self.estimated_fees),
        }


def _walk_asks(asks: Sequence[tuple[Fraction, Fraction]], size: Fraction, fee: _Fee) -> _LegResult:
    fills = []
    remaining = size
    gross = _ZERO
    fees = _ZERO
    for price, available in asks:
        if not remaining:
            break
        amount = min(remaining, available)
        line_cost = price * amount
        line_fee = fee.estimate(price, amount)
        fills.append(_Fill(price, amount, line_cost, line_fee))
        gross += line_cost
        if line_fee is not None:
            fees += line_fee
        remaining -= amount
    return _LegResult(
        fills,
        size - remaining,
        sum((available for _, available in asks), _ZERO),
        asks[0][0] * size if asks else None,
        gross,
        None if fee.model == "unknown" else fees,
    )


def _sum_known(values: Sequence[Fraction | None]) -> Fraction | None:
    total = _ZERO
    for value in values:
        if value is None:
            return None
        total += value
    return total


def evaluate_size(
    books: Mapping[str, Sequence[tuple[Fraction, Fraction]]],
    legs: Sequence[str],
    terms: Terms,
    size: Fraction,
) -> dict:
    """Walk normalized, ascending asks and report costs and payouts for the basket.

    Each leg retains its modeled fill levels even at insufficient basket depth.
    Binding states minimize payout, which also minimizes net when fees are known.
    """
    if size <= 0:
        raise ValueError("size must be positive")
    if tuple(legs) != terms.legs:
        raise ValueError("legs must match the prepared terms in order")

    receipts = {leg: _walk_asks(books[leg], size, terms.fees[leg]) for leg in legs}
    top = _sum_known([leg.top_of_book_cost for leg in receipts.values()])
    complete = all(leg.filled_size == size for leg in receipts.values())
    gross = fees = modeled_cost = depth_cost = worst_payout = worst_net = None
    binding_states = []
    per_state = {state: {"payout": None, "net": None} for state in terms.states}
    status = "insufficient_depth"
    if complete:
        gross = sum((leg.gross_cost for leg in receipts.values()), _ZERO)
        depth_cost = gross - top if top is not None else None
        fees = _sum_known([leg.estimated_fees for leg in receipts.values()])
        payouts = {
            state: size * sum(rates.values(), _ZERO) for state, rates in terms.states.items()
        }
        worst_payout = min(payouts.values())
        status = "fees_unknown"
        if fees is not None:
            modeled_cost = gross + fees
            worst_net = worst_payout - modeled_cost
            status = "modeled_surplus" if worst_net > 0 else "no_modeled_surplus"
        binding_states = [name for name, payout in payouts.items() if payout == worst_payout]
        per_state = {
            state: {
                "payout": format_amount(payout),
                "net": _amount_or_none(payout - modeled_cost if modeled_cost is not None else None),
            }
            for state, payout in payouts.items()
        }

    return {
        "size": format_amount(size),
        "status": status,
        "top_of_book_cost": _amount_or_none(top),
        "gross_cost": _amount_or_none(gross),
        "depth_cost_increase": _amount_or_none(depth_cost),
        "estimated_fees": _amount_or_none(fees),
        "modeled_cost": _amount_or_none(modeled_cost),
        "worst_payout": _amount_or_none(worst_payout),
        "worst_net": _amount_or_none(worst_net),
        "binding_states": binding_states,
        "per_leg": {leg: receipt.receipt() for leg, receipt in receipts.items()},
        "per_state": per_state,
    }
