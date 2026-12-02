# Import your order book snapshots

Export the displayed price levels from your local captures to a UTF-8, comma-separated file. Put the legs, payout assumptions, fees, and audit settings in `CLAIM.json` and omit `snapshots` from that file.

```sh
marketfill-audit audit CLAIM.json --books YOUR.csv
```

The file represents full book snapshots. If your source records updates such as a level being added, replaced, or removed, reconstruct the book as of each observation before exporting. Export just the displayed depth you have. The audit evaluates that depth and can report that the requested size exceeds it.

| Column | Value |
| --- | --- |
| `snapshot_id` | A nonempty label unique to each captured book for one leg. All levels for that book use the same label. Distinct captures get distinct labels even when timestamps match. For a poll with multiple legs, use one label per leg, such as `poll-1-yes` and `poll-1-no`. |
| `leg` | The exact leg identifier used in `CLAIM.json`, with the same capitalization. |
| `event_ms` | Source-reported timestamp in integer Unix milliseconds. Leave it blank if the source gives no book timestamp. |
| `received_ms` | Timestamp in integer Unix milliseconds when your collector received the snapshot. Include it even if it equals `event_ms`. |
| `side` | `bid` or `ask` for a price level, or `empty` for an explicit book with no displayed levels. |
| `price` | Decimal currency units per contract, between `0` and `1` inclusive. Enter `0.65` for 65 cents. |
| `size` | Positive decimal number of contracts available at this price level. Fractional sizes are supported. |

Rows can be in any order. Columns can be reordered, and extra columns are ignored. Spaces around field values are trimmed. All rows for the same `snapshot_id` must agree on the leg and both timestamps. Each side can have one row per price. Bid and ask prices and sizes are read as exact decimals, with `.` as the decimal separator.

The example contains one two-sided book, one ask-only book and a later capture of an explicitly empty book. The first two books came from the same poll and have different snapshot IDs.

```csv
snapshot_id,leg,event_ms,received_ms,side,price,size
poll-1-yes,yes,1700000000000,1700000000100,bid,0.60,30
poll-1-no,no,1700000000000,1700000000100,ask,0.42,20
poll-1-yes,yes,1700000000000,1700000000100,ask,0.64,25.5
poll-1-yes,yes,1700000000000,1700000000100,ask,0.62,10
poll-2-no,no,1700000001000,1700000001100,empty,,
```

Use one `empty` row with blank price and size when a capture explicitly returned an empty book. Omit all rows for a leg when you have no capture. To represent a one-sided book, supply only its available levels. A file with just the header represents a capture with no books. If you have only receipt timestamps, leave `event_ms` blank. Receipt replay can use those times when the selected books share that basis. Event-time replay requires source timestamps.
