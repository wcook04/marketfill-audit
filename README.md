# MarketFill Audit

MarketFill Audit compares the prices in a backtest with the prices your recorder had received at each decision. You can also use it to check how much a proposed prediction-market trade would cost at a given size, including fees.

## The Bitcoin price arrived late in 584 Polymarket matches

On May 14, 2026, Gregory Young’s OpenMarket recorder captured quotes from four Polymarket Bitcoin markets alongside Binance BTC/USDT prices. We tested a simple backtest assumption: **if you made a decision when a Polymarket quote reached the recorder, could you have used the Bitcoin price paired with it?**

In one pair, the Binance timestamp was **14 milliseconds earlier** than the Polymarket timestamp. Yet the Binance price of **80,947.47 USDT** reached the recorder **78 milliseconds after** the Polymarket quote. The latest eligible Bitcoin price was **80,949.29**.

Of 1,769 published pairs, **1,034** linked to a Binance tick timestamped at or within 750 milliseconds before the Polymarket observation. Here is what the recorder had received for those 1,034 pairs.

| At the decision time | Pairs |
| --- | ---: |
| Binance price had reached the recorder by the time the Polymarket quote arrived | 450 |
| Binance price arrived too late | **584** |

For **552 of those 584** late matches, the recorder already had another BTC price within the window. In **336** cases, the original price fell outside the entire range of replacements tied for the latest eligible timestamp. Checking delivery time changed the price a backtest could use.

The paired observations span 49.7 seconds on one recorder. Several contracts share the same Bitcoin ticks. OpenMarket published the pairs for studying timing across feeds. We tested their use as inputs to a decision, without simulating trades or estimating profit. [Public dataset at the tested revision](https://huggingface.co/datasets/gregyoung14/openmarket-btc-polymarket/tree/74502466d1a7cef56395bfd8d0b465fbebc849cf) · [Method and full output](examples/openmarket-btc/README.md)

### Reproduce the result

With Git and Python 3.11 or newer, run these commands in a virtual environment:

```sh
git clone https://github.com/wcook04/marketfill-audit.git
cd marketfill-audit
python -m pip install '.[openmarket]'
python examples/openmarket-btc/reproduce.py
```

The script downloads three small public files, verifies their SHA-256 hashes and runs the same feature audit you can use on your own data. Add `--rows` for a CSV with every pair, both clocks and the eligible replacement prices. The inputs come directly from the publisher and are removed when the run ends.

## Use your own data

**Check a signal for look-ahead.** Supply two CSVs: the observation ID your model used for each decision, and the timestamped observations it could have used. The output names each late input and any eligible replacement within your chosen window. [CSV columns and timing rules](docs/feature-links.md)

```sh
marketfill-audit links --decisions decisions.csv --features observations.csv \
  --max-age-ms 750 --format csv > audited-links.csv
```

**Check the cost of a trade.** The offline demo starts with a fictional market where buying ten Yes/No pairs pays $10. A backtest priced the purchase at $9.60. The quotes received by the decision priced it at $10.30. To check a trade of your own, edit the claim template and supply the price levels from your recorder. [Claim fields](docs/quote-claims.md) · [Book CSV format](docs/book-csv.md)

```sh
marketfill-audit demo
marketfill-audit example paired-quote --without-books > claim.json
# Edit claim.json to match your contracts, fees, sizes and decision times.
marketfill-audit audit claim.json --books books.csv --format json > result.json
```

Both commands support text, JSON and CSV. For the CLI and offline demos alone, install with `python -m pip install .` from the checkout. The core package uses the standard library. DuckDB reads Parquet for the OpenMarket example.

[Examples](examples/README.md) · [Documentation](docs/README.md) · [Source](src/marketfill_audit/) · [Tests](tests/) · [Contributing](CONTRIBUTING.md) · [Apache 2.0 license](LICENSE) · [Data rights](docs/data-and-licenses.md)
