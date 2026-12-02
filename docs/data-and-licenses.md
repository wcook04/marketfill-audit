# Data and licenses

The [Apache-2.0 license](../LICENSE) covers this project's original source, tests, documentation and hypothetical example material. The wheel includes the inputs for the three offline demos. The OpenMarket reproduction in the source checkout downloads its inputs from the publisher.

| Included inputs or material | Source and rights |
| --- | --- |
| [`paired-quote.json`](../examples/paired-quote.json) and [`rule-risk.json`](../examples/rule-risk.json) | Original synthetic markets, prices, depth, clocks, fees and payout states. Apache-2.0. |
| [`payroll-vintages/decisions.csv`](../examples/payroll-vintages/decisions.csv) | Hypothetical decisions that demonstrate what a join could have known at each cutoff. Apache-2.0. |
| [`payroll-vintages/features.csv`](../examples/payroll-vintages/features.csv) | Two January 2024 payroll estimates and their embargo times from the U.S. Bureau of Labor Statistics. The public-domain data come from the [February 2 release](https://www.bls.gov/news.release/archives/empsit_02022024.htm) and [March 8 release](https://www.bls.gov/news.release/archives/empsit_03082024.htm). The example uses the scheduled embargo time as its availability proxy. [BLS copyright information](https://www.bls.gov/opub/copyright-information.htm) |

## OpenMarket timing study

Gregory Young published the BTC/USDT ticks, Polymarket observations and original pairings used by the [timing study](../examples/openmarket-btc/README.md). The dataset card identifies the public sample and declares Apache-2.0. The repository includes an original adapter, the input checksums and aggregate results. Each run reads three Parquet files from the pinned public release or a user-supplied copy. [Dataset card at the tested revision](https://huggingface.co/datasets/gregyoung14/openmarket-btc-polymarket/blob/74502466d1a7cef56395bfd8d0b465fbebc849cf/README.md) · [Young’s OpenMarket paper](https://arxiv.org/abs/2607.26245)

## Venue and archive inputs

Venue data follow the terms for the feed, export or dataset that supplied them. No Polymarket or Kalshi captures ship with the project. Use files you have permission to process, and check the specific terms before sharing inputs or reports derived from them.

- Polymarket publishes [deployed contract details](https://docs.polymarket.com/resources/contracts) and [venue terms](https://polymarket.com/tos). Its [legacy exchange source](https://github.com/Polymarket/ctf-exchange/blob/ed5c7708b7be3aa98bf5f0c6602b57cc498e2ef4/LICENSE.md) is MIT. Its [CTF Exchange V2 source](https://github.com/Polymarket/ctf-exchange-v2/blob/ccc0596074f4dfd62c944fbca4de252893b82b4b/LICENSE.md) and [Protocol V2 source](https://github.com/Polymarket/polymarket-v2-external/blob/741f8bbe88c3f29a1c55d1248a3dd411f622f111/LICENSE.md) use Business Source License 1.1 with a March 27, 2030 change date. None of those source licenses grants permission to redistribute the hosted data.
- Kalshi offers [account transaction exports](https://help.kalshi.com/en/articles/13823848-trading-history), publishes an [API developer agreement](https://kalshi-public-docs.s3.amazonaws.com/Kalshi-Developer-Agreement.pdf) and applies separate [website data terms](https://kalshi-public-docs.s3.amazonaws.com/kalshi-data-terms-of-service.pdf). Its [institutional data offering](https://institutional.kalshi.com/data) has its own access route.
- An archive may have its own license or reuse terms. For example, [TimeSeventeen's Polymarket V2 dataset card](https://huggingface.co/datasets/TimeSeventeen/Polymarket-v2/blob/5eac953924f61b252129bb692105c0a81dfa4b76/README.md) declares CC BY 4.0 for that release. The [PMXT SDK's MIT license](https://github.com/pmxt-dev/pmxt/blob/4a367d812541154002eedda36b0916a3cf68e0f2/LICENSE) applies to its code. Check the terms of the [historical archive](https://archive.pmxt.dev/Polymarket/v2) separately.
