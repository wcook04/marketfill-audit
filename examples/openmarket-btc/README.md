# Auditing the Bitcoin price paired with a Polymarket quote

Gregory Young’s OpenMarket sample pairs Binance BTC/USDT ticks with Polymarket Bitcoin Up/Down observations. A pair can be useful for measuring lead and lag after both feeds have arrived. For a strategy acting when the Polymarket observation reaches the recorder, the Binance input must already have arrived. Here we test the existing pairs under that assumption. [OpenMarket paper](https://arxiv.org/abs/2607.26245) · [Recorder matching logic](https://github.com/gregyoung14/openmarket/blob/0acbbff81d19d13b2ac99529fd663c3aa19963b2/crates/recorder/src/lag.rs#L45-L61)

## Run from the repository root

```sh
python -m pip install '.[openmarket]'
python examples/openmarket-btc/reproduce.py
```

```text
Published pairs: 1,769 across 4 markets in 49.7 seconds
Linked BTC ticks within the source-time window: 1,034
Already received: 450
Received too late: 584
Late links with an eligible replacement: 552
Original price outside the replacement range: 336
Pair 308155: Binance source time preceded Polymarket source time by 14 ms; Binance receipt followed Polymarket receipt by 78 ms.
Linked BTC/USDT price: 80947.47; eligible range: [80949.29, 80949.29].
```

To inspect individual decisions, run `python examples/openmarket-btc/reproduce.py --rows > pairs.csv`. Row `308155` links to Binance tick `937535`. On May 14, 2026, the two feeds recorded the following times in UTC:

| Record | Source time | Recorder receipt |
| --- | --- | --- |
| Binance tick at 80,947.47 USDT | 14:58:27.893 | 14:58:27.994 |
| Polymarket observation | 14:58:27.907 | 14:58:27.916 |

At 14:58:27.916 the linked Binance tick was still 78 ms away. Among ticks eligible at that instant, the latest Binance source timestamp gave 80,949.29 USDT. The row export includes the candidate tick IDs so you can look them up in the original files.

## Method

- Each published pair is one hypothetical decision. Its source cutoff is the Polymarket observation’s `source_ts_ms`. Its decision time is that observation’s `ingest_ts_ms`, the time recorded by OpenMarket. We allow zero additional processing delay.
- A Binance tick qualifies if its source time falls in the 750 ms ending at the Polymarket source time **and** its receipt time is at or before the decision. Both bounds are inclusive at millisecond precision.
- The audit first checks the Binance tick named by the published pair. For replacements it keeps every eligible tick at the latest eligible Binance source timestamp. If tied prices differ, it reports the range. The 336 count includes only late originals with prices strictly outside that range.
- The 1,769 pairs reuse 194 distinct original Binance tick IDs. The 49.7 seconds span the first and last linked Polymarket receipt. All price comparisons are between BTC/USDT ticks. The run measures input availability for this recorder, not fill quality, P&L or the frequency of look-ahead in other datasets.

## Public inputs

The runner fetches the three root-level Parquet files from Young’s **v0.1-sample** split at revision `74502466d1a7cef56395bfd8d0b465fbebc849cf`. They total 64,015 bytes. It checks each file against the publisher’s Git LFS SHA-256 before reading it. It writes the normalized inputs to a temporary directory, calls `marketfill_audit.audit_links`, then removes that directory. [Pinned dataset and citation](https://huggingface.co/datasets/gregyoung14/openmarket-btc-polymarket/blob/74502466d1a7cef56395bfd8d0b465fbebc849cf/README.md) · [Runner and checksums](reproduce.py)

| Public file | Fields used |
| --- | --- |
| `lag_pairs_ms.parquet` | Pair ID and linked Polymarket and Binance tick IDs |
| `polymarket_ticks_ms.parquet` | Tick ID, market slug, source time and receipt time |
| `binance_ticks_ms.parquet` | Tick ID, BTC/USDT price, source time and receipt time |

For an offline rerun, download the same three files from the pinned revision and pass `--source-dir /path/to/files`. Both input routes enforce the same hashes. The publisher labels this dataset Apache-2.0. The example distributes code and aggregate findings, and reads the public sample separately. [Source and data rights](../../docs/data-and-licenses.md)
