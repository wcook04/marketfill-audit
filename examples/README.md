# Examples

| Example | Input | How to run it |
| --- | --- | --- |
| [Did a BTC price arrive before the Polymarket decision?](openmarket-btc/README.md) | Three public OpenMarket Parquet files, downloaded on demand | `python examples/openmarket-btc/reproduce.py` after installing `.[openmarket]` |
| [January U.S. payroll revisions](payroll-vintages/README.md) | Two published BLS estimates and three hypothetical decisions | `marketfill-audit demo payroll` |
| [Buying both outcomes](paired-quote.json) | Fictional Yes and No order books, with one late quote | `marketfill-audit demo paired-quote` |
| [When both tickets lose](rule-risk.json) | Fictional contracts that settle on different editions of a reading | `marketfill-audit demo rule-risk` |

The three `demo` commands work offline after installation. To adapt a book example, run `marketfill-audit example paired-quote > claim.json` and edit the file. [Claim format](../docs/quote-claims.md)
