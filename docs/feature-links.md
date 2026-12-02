# Audit decision–feature links

Use the feature-link audit on an existing join to see which feature values met the declared source and receipt cutoffs. Start with the [January payroll vintage example](../examples/payroll-vintages/README.md). It links a revised figure to hypothetical decisions before and after the revision was published.

From the repository root with the package installed, run:

```sh
marketfill-audit links \
  --decisions examples/payroll-vintages/decisions.csv \
  --features examples/payroll-vintages/features.csv \
  --max-age-ms 3456000000
```

The first decision links `229000` just before that vintage was published. The report flags `future_source` and `late_receipt` under the example's availability proxy. An earlier publication gives an eligible value of `353000`.

## Input files

Supply UTF-8 CSV files with these headers in order. Standard CSV quoting and a UTF-8 byte order mark are accepted.

```text
id,series,event_ms,decision_ms,feature_id
id,series,event_ms,received_ms,value
```

| File | Field | Meaning |
| --- | --- | --- |
| Both | `id` | Unique text identifier within this file. Leading zeroes and case are preserved. Distinct decision IDs may have identical times or refer to the same feature ID. |
| Both | `series` | Exact text key identifying the same comparable feature across both files. Include identity, units and variant in the key when they matter. |
| Decisions | `event_ms` | The target's source-time bound. |
| Decisions | `decision_ms` | The time at which the recorded observer would make the decision. |
| Decisions | `feature_id` | The feature ID the supplied join chose. Leave this cell empty for a decision without an original link. |
| Features | `event_ms` | Source time of this feature observation or publication. |
| Features | `received_ms` | When this observation became available to the observer. |
| Features | `value` | Exact decimal text such as `42`, `-0.75`, or `+7.200`. Use digits on both sides of a decimal point and at most 128 characters. |

Clock fields carry nonnegative integer UTC Unix milliseconds, through `9223372036854775807`. Enter them as ASCII digits. Source and receipt timestamps remain separate even when they disagree about event order. Use one comparable receipt and decision clock for the run, and document any availability proxy when sharing results. Identifiers must have text without surrounding whitespace or control characters. An invalid field, duplicate ID, or malformed row rejects the batch and identifies its input. An unknown or wrong-series link becomes a row diagnosis.

## Eligibility and replacement

The feature must have the decision's `series`. Its source time must be between `event_ms - max_age_ms` and `event_ms`, inclusive. Its receipt time must be at or before `decision_ms - processing_ms`, where processing defaults to zero. Treat all values at an equal timestamp according to the stated millisecond boundaries. Data recorded at this precision provide only millisecond ordering.

The audit keeps every eligible feature at the latest eligible source timestamp. A `unique` replacement has a single candidate. `identical_tie` means all tied values agree numerically and each original ID remains in the report. `ambiguous_tie` means the ties disagree and the report gives their range with every candidate. `none` has a reason in `replacement_issue`.

## Reports

`audit_links(...)` yields a JSON-ready object with `schema_version`, `inputs`, `policy`, `summary` and `rows`. Input SHA-256 digests identify the bytes parsed. The summary counts decisions, distinct referenced feature IDs, original and replacement statuses and issues, and comparable original values outside the replacement range. Original issues can overlap on one decision. The `late_source_eligible_originals` count covers links in the correct series and source window that fail the receipt cutoff.

Rows remain in input decision order. `LINK_ROW_FIELDS` defines the CSV header in order:

```text
decision_id,series,event_ms,decision_ms,receipt_cutoff_ms,original_feature_id,original_series,original_event_ms,original_received_ms,original_value,original_age_ms,original_receipt_margin_ms,original_status,original_issues,replacement_status,replacement_issue,replacement_event_ms,replacement_age_ms,replacement_candidates,replacement_min_value,replacement_max_value,original_outside_replacement_range
```

- `original_status` is `eligible`, `ineligible`, `missing_link` for an empty link, or `missing_feature` for an unknown ID. A present feature can carry `wrong_series`, `future_source`, `stale_source` and `late_receipt` issues. A negative `original_age_ms` indicates a future source. A negative `original_receipt_margin_ms` indicates lateness relative to the processing cutoff.
- `replacement_issue` is `missing_series`, `no_backward_source`, `stale_sources`, `all_received_late`, or null if candidates exist. `replacement_candidates` contains `id`, `event_ms`, `received_ms` and the exact input `value` for each row. Candidates are ordered by receipt time and then ID for presentation.
- `original_outside_replacement_range` compares exact decimals and is null when either side is missing or when the original belongs to another series. The range can contain the original value even if no tied candidate equals it.
- CSV uses empty cells for nulls and compact JSON for lists and booleans. Import identifier columns as text when using a spreadsheet.

For direct use from Python, the same example emits a CSV with all three decisions:

```python
from pathlib import Path
from marketfill_audit.links import audit_links, write_link_rows

example = Path("examples/payroll-vintages")
report = audit_links(example / "decisions.csv", example / "features.csv", max_age_ms=3456000000)
with Path("audit-rows.csv").open("w", encoding="utf-8", newline="") as output:
    write_link_rows(report["rows"], output)
```
