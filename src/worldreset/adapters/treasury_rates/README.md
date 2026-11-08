# Treasury daily par yield curve (`treasury-rates`)

The U.S. Treasury's daily par yield curve rates: one yield per tenor (1 Mo to 30 Yr) and business day, in percent, derived from indicative bid-side quotations the Federal Reserve Bank of New York collects at about 3:30 PM. One Record is one tenor on one rate date, as Treasury prints it in its yearly CSV file. Archetype `numeric_releases`.

## Records

- `payload_kind` is `par_yield`. The payload holds `tenor` (Treasury's label: `1 Mo`, `1.5 Month`, `2 Mo`, `3 Mo`, `4 Mo`, `6 Mo`, `1 Yr`, `2 Yr`, `3 Yr`, `5 Yr`, `7 Yr`, `10 Yr`, `20 Yr`, `30 Yr`), `rate_date` (`YYYY-MM-DD`), `value` (the printed decimal string, e.g. `"3.16"`; null when the cell is empty), `unit` (`percent`), `kind` (`value`, or `missing` for an empty cell) and `flag` (`not_published` for a missing value, else null).
- An empty cell is a Record of kind `missing`, never 0 and never a carried-forward value. A tenor gives no Record before the day Treasury started it (`TENOR_STARTS` in `adapter.py`): `2 Mo` on 2018-10-16, `4 Mo` on 2022-10-19, `1.5 Month` on 2025-02-18; its empty cells before then are not missing values.
- A row whose every printed value is zero is a non-trading day's placeholder (2017-04-14, Good Friday, in archived copies of the 2017 file; today's file has no such row): no Record and no Gap, listed in `extras.all_zero_rows_skipped`.
- `logical_key` is `<tenor>:<rate_date>`, `vintage_key` is `published`, `native_order` is null; `record_id` is `treasury-rates:<tenor>:<rate_date>`, e.g. `treasury-rates:10 Yr:2018-10-16`. `observed_at` is the start of the rate date in New York.
- The catalog declares `versions: None` (no vintages; Available-at), `form: "table"` and the filters `tenor` and `rate_date` (a date). `SPEC.shape` is `values`: a Record is only a table row, found by naming the Source.
- Treasury changed the curve's method on 2021-12-06 (from a quasi-cubic Hermite spline to a monotone convex method). Values on either side of that day are as printed; the Source does not mark the change in each Record.

## Available-at

- Rule, for every Record (precision `exact`, basis `source_declared_time`): 18:00 America/New_York on the rate date (22:00 or 23:00 UTC by daylight time). Reference: `<file URL>#rate_date=<day>;rule=rate-date-18:00-America/New_York`.
- Evidence: Treasury's [yield curve methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology) (revised 2025-02-18, read 2026-11-06): "Yield curve rates are usually available at Treasury's interest rate website by 6:00 PM Eastern Time each trading day, but may be delayed due to system problems or other issues." The same sentence is in the 2017 version of the page ([Wayback copy 20170120064917](https://web.archive.org/web/20170120064917/https://www.treasury.gov/resource-center/data-chart-center/interest-rates/Pages/yieldmethod.aspx)), so the rule holds for the whole window. The input prices are collected at about 3:30 PM, so a rate is never public before that day's afternoon.
- No vintages: Wayback copies of the yearly files equal today's file (0 of 2,750 cells differ in 2017, checked for the Sources sheet), so today's file serves as the first print.
- Never the gate: the XML feed's `<updated>` element, the 3:30 PM quote time, the HTTP `Last-Modified`, or our capture time.

## Selection and Raw captures

- `TreasuryRatesAdapter` reads `start_day` and `end_day` (rate dates, inclusive). For each calendar year the range touches it reads `<year>.csv` under the raw root, with its `.capture.json` sidecar. The run declares one window of days (each ending at its 18:00 New York gate), so it states a complete-coverage frontier; `discovery_cursor` is `end_day`; `expected_records` is unknown (null), since holidays and tenors are only known from the file.
- `acquire.py` captures `https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/<year>/all?type=daily_treasury_yield_curve&field_tdr_date_value=<year>&page&_format=csv` once per year and writes the selection unchanged. The backfill selection is `{"start_day": "2017-01-01", "end_day": "2026-08-31"}` (ten files, the first rate date is 2017-01-03).
- The sample (`SAMPLE`, in `samples/treasury-rates/`): October 2018 from the 2018 file (17 KB), so the `2 Mo` tenor opens on 2018-10-16.

## License and use

- `license_tag`: `us-treasury:us-government-public-domain:no-obligations`.
- The yield curve is a work of the U.S. Government (17 U.S.C. §105), not protected by copyright; Treasury's [site policies and notices](https://home.treasury.gov/subfooter/site-policies-and-notices) (read 2026-10-28) set no terms on reusing its data. All seven internal uses in DATA-LICENSES.md are allowed; no obligation binds them, though each Record keeps the file URL it came from.

## Gaps and limits

- Gap reasons: `capture_unavailable:<error>` (a year's file missing or changed; it blocks the frontier from that year's first selected day), `unrecognised_header` (a file that does not start with `Date`), and raw-only rows `invalid_date:<text>` and `row_does_not_fit_file` (a row of another year or with the wrong number of cells).
