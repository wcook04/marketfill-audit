# Auditing a quoted basket

Copy the [paired quote](../examples/paired-quote.json) for a complete, editable claim. The [rule revision](../examples/rule-risk.json) uses the same calculation with a different payout table. Both examples use invented prices and terms.

## Claim file

| Field | Input |
| --- | --- |
| `schema_version` | Integer `1`. |
| `title`, `currency` | Nonempty strings. Express all prices, fees and payouts in the same currency unit per share. A 47¢ price on a $1 ticket is `"0.47"`. |
| `assumptions` | Nonempty list of statements explaining the instruments, relevant rule editions, modeled fees and execution assumptions. Identify the rules supporting each payout. |
| `legs` | Ordered list of distinct identifiers for the contracts or outcomes being bought. One requested unit buys one share of every leg. |
| `states` | Map each possible settlement state to the payout per share for **every** leg. Enter decimal strings between zero and one. Explicitly include any void, partial or divergent settlement relevant to the claim. |
| `notes` | Optional map from a state name to the clause, rationale or example that supports it. |
| `fees` | One fee assumption per leg. The supported models are listed below. |
| `max_age_ms`, `max_skew_ms` | Inclusive nonnegative bounds on snapshot age at the decision and the difference between selected leg timestamps. |
| `snapshots` | List of full books, each with `leg`, `event_ms`, `received_ms`, `bids` and `asks`. Each level is a pair of price and positive size as decimal strings. Omit the field when using [CSV input](book-csv.md). |
| `decisions` | List of objects with unique string `id`, UTC Unix millisecond `at_ms`, and `sizes` containing positive decimal strings. Each size is a separate hypothetical purchase. |

For each leg, use `{"model":"none"}` for explicitly zero fees, `{"model":"unknown"}` when costs are unknown, or supply `rate` as a decimal string. The `per_share` model charges `size × rate`. The `quadratic` model charges `size × rate × price × (1 − price)` at each level. Enter an appropriate model for your data. Venue-specific order minimums, per-fill fee rounding, rebates, latency of order submission, funding and FX require separate evidence. An unknown fee leaves the gross cost visible and the net indeterminate.

## Reading the two clocks

The receipt replay admits updates received by the decision cutoff. When a venue timestamp exists, the update must also have occurred by that cutoff. Of those eligible, the newest venue timestamp wins. A late older update cannot rewind the book. The event-time replay ignores delivery latency and deliberately shows the hindsight comparison. Conflicting snapshots at a tied time, missing asks, crossed or locked books, stale quotes and excessive interleg skew block valuation. The JSON includes the specific issues.

An undated full snapshot can be used in the receipt replay, with age measured from receipt. The event-time comparison then lacks the timestamp it needs. Receipt times belong to a common observer. The audit blocks a comparison of incompatible clock bases. Millisecond ties describe the file's time resolution.

## Reading the economics

For each leg the engine walks asks from cheapest upwards. For a complete basket the gross amount is the sum of price times quantity at the consumed levels. Adding modeled fees gives the total modeled cost. In each declared state:

```text
state payout = requested size × sum of the payouts per share across the legs
state net    = state payout − total modeled cost
```

A positive minimum state net earns `modeled_surplus`. A zero or negative minimum earns `no_modeled_surplus`. With insufficient size, partial per-leg calculations remain inspectable and the completed basket has no modeled net. The result summarizes decision–size pairs, which can reuse the same book repeatedly. Their surpluses cannot be added as successive trades.

JSON includes both sets of selected ladders, all consumed levels, state outcomes, and the first leg whose selected evidence differs. The case SHA-256 identifies the normalized economic inputs, including the decision parameters and assumptions. Numeric spelling, JSON key order and snapshot row order do not change it. It provides a reproducibility check, while the measurement provenance comes from the input supplier.
