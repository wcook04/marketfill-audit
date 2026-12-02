# January 2024 U.S. payroll vintages

The Bureau of Labor Statistics first reported that seasonally adjusted total nonfarm payroll employment rose by **353,000 jobs** in January 2024. The next Employment Situation release revised that estimate to **229,000 jobs**. A historical analysis that uses the revised value before the second release uses information from the future. [February 2 release, USDL-24-0148](https://www.bls.gov/news.release/archives/empsit_02022024.htm) · [March 8 release, USDL-24-0451](https://www.bls.gov/news.release/archives/empsit_03082024.htm)

| Release | Published embargo time | January change (jobs) |
| --- | --- | ---: |
| February 2, 2024 | 08:30 EST (13:30 UTC) | +353,000 |
| March 8, 2024 | 08:30 EST (13:30 UTC) | +229,000 |

## Run the audit offline

From the repository root with `marketfill-audit` installed, run the feature-link audit using the two CSVs. Allow 40 days of source age so the February release remains eligible on March 8.

```sh
marketfill-audit links \
  --decisions examples/payroll-vintages/decisions.csv \
  --features examples/payroll-vintages/features.csv \
  --max-age-ms 3456000000
```

| Hypothetical decision | Value linked (jobs) | Audit result | Latest eligible value (jobs) |
| --- | ---: | --- | ---: |
| `early-revised`, March 8 at 13:29:59 UTC | +229,000 | `future_source`, `late_receipt` | +353,000 |
| `early-original`, March 8 at 13:29:59 UTC | +353,000 | Eligible | +353,000 |
| `late-revised`, March 8 at 13:30:01 UTC | +229,000 | Eligible | +229,000 |

Both feature rows refer to the same January observation, identified by `series`. The official embargo time distinguishes the vintages in `event_ms` and serves as a proxy for public availability in `received_ms`. The fixture assumes zero collection and processing delay and contains no collector receipt log. All clock fields contain UTC Unix milliseconds. The hypothetical decision rows use the same timestamp for the decision's source-time bound (`event_ms`) and its receipt-time bound (`decision_ms`).

## Verify the public inputs

Run `python3 examples/payroll-vintages/reproduce.py` from the repository root. It retrieves the two official HTML archives, checks the embargo times and payroll values, and verifies both local CSVs. The script keeps the HTML in memory and uses only the Python standard library. If either archive is unavailable to the script, save the originals as `empsit_02022024.htm` and `empsit_03082024.htm` in a local directory and rerun with `--source-dir /path/to/archive`.

The Bureau of Labor Statistics is the source of the statistics and published embargo times in `features.csv`. Its copyright policy makes these public-domain data available for reuse with a request to cite the agency. The repository license covers the authored example code and hypothetical decisions. [BLS copyright information](https://www.bls.gov/opub/copyright-information.htm)
