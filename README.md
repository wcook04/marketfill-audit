# MarketFill Audit

MarketFill Audit is a Python tool for finding trades that look profitable in a backtest because it used a price **before that price arrived**. Give it your recorded quotes, the time your strategy made its decision, and the number of shares it wanted. It shows which prices were available, how many shares were offered at each price, and what the trade would have cost after fees.

## How a 40¢ gain becomes a 30¢ loss

Imagine buying both Yes and No in a market where exactly one ticket pays $1. Ten pairs pay $10 either way. The backtest sees Yes at 47¢ and No at 48¢. With 1¢ in fees per pair, it looks like you could pay $9.60 and collect $10.

**The 48¢ quote arrived 80 milliseconds after the decision.** The last No price your system had actually received was 55¢.

| Buying ten pairs | Yes ask | No ask | Fees | Total cost | Net on a $10 payout |
| --- | ---: | ---: | ---: | ---: | ---: |
| Using the timestamps printed on the quotes | 47¢ | 48¢ | 10¢ | $9.60 | **+$0.40** |
| Using the quotes received by the decision | 47¢ | 55¢ | 10¢ | $10.30 | **−$0.30** |

Once the cheaper quote arrives, ten pairs do show a 40¢ gain on paper. At fifty pairs, the cheapest levels run out and the modeled trade loses $1.60. These are invented quotes chosen so you can check the arithmetic yourself. A recorded book shows displayed prices and quantities. Confirming an actual trade requires fills. [Inspect the input](examples/paired-quote.json)

## Run it

With Python 3.11 or later:

```sh
git clone https://github.com/wcook04/marketfill-audit.git
cd marketfill-audit
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
marketfill-audit demo
```

All three examples run offline. Two further commands illustrate different ways a backtest can go wrong.

| Command | What it checks |
| --- | --- |
| `marketfill-audit demo payroll` | BLS first reported **353,000** jobs added in January 2024 and later revised the figure to **229,000**. One second before the revision was released, a model using 229,000 was looking ahead. This example uses official publication times as a proxy for availability. [Reproduce from the BLS releases](examples/payroll-vintages/README.md) |
| `marketfill-audit demo rule-risk` | Two fictional tickets use the same threshold, but one settles on the first reading and the other on the final reading. A revision from 9 to 11 can leave both tickets paying zero. [Inspect the payout rules](examples/rule-risk.json) |

## Check your own backtest

**Have a proposed trade?** Export full order-book snapshots from your recorder to CSV. Enter your leg names, cutoffs, sizes, fee assumptions and settlement payouts in the claim template. The audit returns the price levels used and the net result in every state you supplied. [Claim fields](docs/quote-claims.md) · [Book CSV format](docs/book-csv.md)

```sh
marketfill-audit example paired-quote --without-books > claim.json
# Edit claim.json to match your contracts and decision times.
marketfill-audit audit claim.json --books books.csv --format json > result.json
```

**Have a signal built from another feed?** Supply two CSVs: the decision rows with the feature IDs your pipeline selected, and the timestamped feature observations. The audit flags values that arrived too late and shows which earlier values were eligible. The example below runs against the included payroll files. [Input and output columns](docs/feature-links.md)

```sh
marketfill-audit links --decisions examples/payroll-vintages/decisions.csv \
  --features examples/payroll-vintages/features.csv --max-age-ms 3456000000 \
  --format csv > audited-links.csv
```

Both checks support terminal, JSON and CSV output. For a notebook or pipeline, import `audit_case` or `audit_links` from `marketfill_audit`. The package uses the Python standard library and reads local files.

[Source](src/marketfill_audit/) · [Tests](tests/) · [Examples](examples/) · [Related quant tools, Polymarket and Kalshi](docs/prior-art.md) · [Contributing](CONTRIBUTING.md) · [Apache 2.0 license](LICENSE) · [Data sources and rights](docs/data-and-licenses.md)
