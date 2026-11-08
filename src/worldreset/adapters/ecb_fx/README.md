# ECB euro reference rates (`ecb-fx`)

The European Central Bank's euro foreign exchange reference rates: one rate per currency and TARGET working day, in units of the currency per euro, set by the daily concertation between central banks (around 14:10 CET) and published "for information purposes only". One Record is one currency on one rate date, as printed in the ECB's history file. Archetype `numeric_releases`.

## Records

- `payload_kind` is `reference_rate`. The payload holds `currency` (ISO 4217, e.g. `USD`), `rate_date` (`YYYY-MM-DD`), `value` (the printed decimal string, e.g. `"1.1162"`; null for `N/A`), `unit` (`<currency> per EUR`), `kind` (`value`, or `missing` for `N/A`), `flag` (`not_published` for a missing value, else null) and `label` (`ECB euro reference rate (not a market close)`): a reference rate, never to be read as a market close.
- A currency opens on its first rate on or after the replay window's first day, 2017-01-01 (`WINDOW_START` in `adapter.py`; judged on the file, not on the selection, so every run treats a currency alike; a selection past 2026-08 reads its days like any other). From then on `N/A` is a Record of kind `missing`, never 0 and never the last rate: RUB from 2022-03-02 (after the suspension; the last rate is 2022-03-01), HRK from 2023-01-02 (Croatia joined the euro) and BGN from 2026-01-02 (Bulgaria joined). Days before a currency's first rate give no Records: ISK, `N/A` until the ECB quoted it again on 2018-02-01, opens that day, since `missing` rows in 2017 would tell an agent that ISK comes back. A currency `N/A` on every day from 2017-01-01 gives no Records (CYP, EEK, LTL, LVL, MTL, ROL, SIT, SKK, TRL), listed in `extras.currencies_never_quoted_in_window`.
- `logical_key` is `<currency>:<rate_date>`, `vintage_key` is `published`, `native_order` is null; `record_id` is `ecb-fx:<currency>:<rate_date>`, e.g. `ecb-fx:USD:2022-03-01`. `observed_at` is 14:10 Frankfurt time on the rate date, the concertation.
- The catalog declares `versions: None`, `form: "table"` and the filters `currency` (upper-cased) and `rate_date` (a date). `SPEC.shape` is `values`.

## Available-at

- Rule, for every Record (precision `exact`, basis `source_declared_time`): 16:00 Europe/Berlin on the rate date (15:00 UTC in winter, 14:00 UTC in summer). Reference: `<file URL>#rate_date=<day>;rule=rate-date-16:00-Europe/Berlin`.
- Evidence: the ECB's [reference rates page](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html) (read 2026-10-28): "The reference rates are usually updated at around 16:00 CET every working day, except on TARGET closing days. They are based on the daily concertation procedure between central banks across Europe, which normally takes place around 14:10 CET."
- No vintages: the ECB's framework bars amending a rate after the next business day, and 868 of 868 archived 2017 rates match today's file (checked for the Sources sheet). The residual risk, an amendment published before the next business day's rates, is accepted; such an amendment would be served from the rate date's 16:00.
- Never the gate: rate-date midnight, the 14:10 concertation time, the zip's `Last-Modified` or the member's timestamp, or our capture time.

## Selection and Raw captures

- `EcbFxAdapter` reads `start_day` and `end_day` (rate dates, inclusive) and one Raw capture, `eurofxref-hist.zip`, holding `eurofxref-hist.csv`: a row per rate date (newest first, 1999 on) and a column per currency, with a trailing comma. The run declares one window of days (each ending at its 16:00 Frankfurt gate), so it states a complete-coverage frontier; `discovery_cursor` is `end_day`; `expected_records` is unknown (null).
- `acquire.py` captures `https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip` once and writes the selection unchanged; the same file serves the backfill selection `{"start_day": "2017-01-01", "end_day": "2026-08-31"}`.
- The sample (`SAMPLE`, in `samples/ecb-fx/`): 2022-02-24..2022-03-04, the rouble's last rate and its first missing days, read from the history file captured 2026-10-28 (642 KB, the largest single file a sample here holds, since the ECB serves the history only whole).

## License and use

- `license_tag`: `ecb:free-use-cite-source:reproduce-accurately-cite-ecb-state-changes`.
- The ECB's [copyright notice](https://www.ecb.europa.eu/home/disclaimer/html/index.en.html) (read 2026-10-28): users "may make free use of the information obtained directly from" the website; when it is distributed or reproduced it "must appear accurately and the ECB must be cited as the source"; a modification by the user (seasonal adjustment, growth rates) "must be stated explicitly"; information incorporated in documents that are sold must say it is free on the ECB's site. The ECB accepts no liability for decisions made in reliance on the reference rates.
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligations: keep the printed value unchanged and the ECB named as the source (each Record's `label` and provenance URL); say so when an agent or a question uses a value derived from the rates.

## Gaps and limits

- Gap reasons: `capture_unavailable:<error>` (the history file missing or changed, or not a zip holding `eurofxref-hist.csv`), `unrecognised_header` (a CSV not starting with `Date`), and raw-only rows `invalid_date:<text>` and `row_does_not_fit_file` (a row of the selection with another number of cells than the header, or a cell that is neither a rate nor `N/A`).
- TARGET closing days have no row and give no Record and no Gap.
