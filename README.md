# MarketFill Audit

MarketFill Audit checks whether a trading strategy could have seen a price or a piece of data when it made a decision. It replays recorded quotes at the requested trade size and flags data that arrived too late for a backtest to use.

## How a late quote turns a 40¢ gain into a 30¢ loss

Suppose you buy one **Yes** share and one **No** share on the same question. Exactly one pays $1. In this fictional market, Yes costs 47¢ and the exchange timestamps a new No price of 48¢ just before your strategy decides to buy. Add 1¢ in fees and the pair appears to cost 96¢.

Your recorder received the 48¢ quote **80 milliseconds after the decision**. The No price it had at the time was 55¢. For ten pairs, that changes the result:

| Quotes used for ten pairs | Yes | No | Total fees | Cost | Payout | Net |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Latest by exchange timestamp | 47¢ | 48¢ | 10¢ | $9.60 | $10.00 | **+$0.40** |
| Latest received by the strategy | 47¢ | 55¢ | 10¢ | $10.30 | $10.00 | **−$0.30** |

The cheaper quote eventually arrives, but only ten No shares are offered at 48¢. Buying fifty pairs at the displayed prices would lose $1.60 after fees. The calculation uses the recorded book. To establish what an order actually filled at, you need execution records. [See every price, quantity and timestamp](examples/paired-quote.json)

## Quick start

With Git and Python 3.11 or newer, run these commands in a virtual environment. The examples run offline after installation.

```sh
python -m pip install "git+https://github.com/wcook04/marketfill-audit.git"
marketfill-audit demo
```

The first two rows show the difference between the clocks. Amounts are net dollars for the whole purchase.

```text
Decision         Shares/leg  Event time          Received by cutoff
before-delivery  10          +0.4                -0.3
before-delivery  50          -1.6                -3.1
```

Two other examples run from the same installation:

- `marketfill-audit demo payroll` checks the January 2024 U.S. payroll estimate. One second before the revision was published, the available figure was **353,000 jobs added**. A model using **229,000** at that moment had used the later release. The example uses BLS publication times as a proxy for availability. [Original releases and reproduction steps](examples/payroll-vintages/README.md)
- `marketfill-audit demo rule-risk` checks two tickets with the same threshold. One pays if the first reading exceeds ten. The other pays if the final reading is ten or less. A revision from 9 to 11 leaves both tickets worthless. [Payouts for all four outcomes](examples/rule-risk.json)

## Use your own data

**To check a trade**, export your recorder's full order-book snapshots to CSV. Fill in the claim template with the contracts, decision times, sizes, fees and possible payouts. The JSON result lists the price levels used for each purchase and the net amount in each settlement state. [Claim template fields](docs/quote-claims.md) · [Snapshot CSV format](docs/book-csv.md)

```sh
marketfill-audit example paired-quote --without-books > claim.json
# Edit claim.json to match your contracts and decision times.
marketfill-audit audit claim.json --books books.csv --format json > result.json
```

**To check a data feed**, supply the observation ID your model used for each decision and the time each observation arrived. The output names each late observation and any earlier value the model could have used within your time window. This command allows observations up to 750 milliseconds old. [CSV columns and timing rules](docs/feature-links.md)

```sh
marketfill-audit links --decisions decisions.csv --features observations.csv \
  --max-age-ms 750 --format csv > audited-links.csv
```

Both commands support text, JSON and CSV. In Python, import `audit_case` or `audit_links` from `marketfill_audit`. The package uses the standard library.

[Source](src/marketfill_audit/) · [Examples](examples/) · [Tests](tests/) · [Related quant tools and venue data](docs/prior-art.md) · [Contributing](CONTRIBUTING.md) · [Apache 2.0 license](LICENSE) · [Data sources and rights](docs/data-and-licenses.md)
