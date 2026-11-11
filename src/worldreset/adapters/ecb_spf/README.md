# ECB Survey of Professional Forecasters (`ecb-spf`)

The European Central Bank's quarterly Survey of Professional Forecasters asks some 50–60 forecasters in the EU for their euro area expectations of HICP inflation, core HICP inflation, real GDP growth and the unemployment rate: a point forecast and a probability for each outcome range, for the current and next calendar years, a rolling month or quarter one and two years ahead, and the longer term (four or five years ahead). The ECB publishes every round's anonymous replies in one zip. One Record is the consensus of one round for one variable and target period, computed from those replies. Archetype `numeric_releases`.

## Records

- `payload_kind` is `survey_consensus`. The payload holds:
  - `round` (`2024:Q4`), `topic` (`HICP`, `CORE`, `RGDP`, `UNEM`) with `topic_label` ("HICP inflation (all items), % change year on year", "Core HICP inflation (excluding energy, food, alcohol and tobacco), % change year on year", "Real GDP growth, % change year on year", "Unemployment rate, % of the labour force"), `target_period` as the round labels it (`2025`, `2025Jun`, `2025Q2`), and `horizon`: `calendar year`, `rolling` (a month or quarter) or `longer term` (a year four or more years after the round's year).
  - `mean_point` (mean of the point forecasts), `n_point` (forecasters with a point), `p25_point` and `p75_point` (25th and 75th percentiles of the points, linear interpolation as numpy's default).
  - `buckets`: the mean probability of each bin, in the round's own bin codes, a list of `{"source_range": "F1_8T2_2", "range": "1.8 to 2.2", "probability_percent": 10.40}` in the order printed, as in `fixture_survey_distribution`. A bin is averaged over the `n_distribution` forecasters who gave a distribution (a positive probability in some bin); a blank bin inside a given distribution counts as 0, and a reply of zeros in every bin is no distribution. The bin sets changed in 2020Q2, 2021Q1, 2022Q3 and 2024Q4 (and the unemployment bins in 2018Q1); bins are never remapped across rounds.
  - `unit` (`% y/y`, or `% of labour force`), `probability_unit` (`percent`), `aggregate` (the consensus is a mean across the round's forecasters) and `results_published` (the day in the calendar).
- All values are the rates the survey asks for (the growth and inflation rates are year-on-year rates as the forecasters give them), so nothing is computed from levels.
- `logical_key` is `<round>:<topic>:<target>` (e.g. `2024Q4:HICP:2025`), `vintage_key` is `published`, `native_order` is null; `record_id` is `ecb-spf:<logical_key>`. Each round is its own forecast, not a new version of the previous round's: `versions` is None and `round` is a plain filter, so `target_period=2025` lists every round's view of 2025 and `round=2024Q4` that round's targets.
- Filters: `round` (format `quarter`, so `2024Q4` also works), `topic` (upper-cased), `target_period`, `horizon`. `form: "table"`, `SPEC.shape` is `values`.
- The assumptions section (ECB policy rate, oil price, USD/EUR, compensation per employee) is read and recognised but gives no Records yet; the individual replies are not served.

## Available-at

- Rule (precision `day`, basis `source_declared_time`, zone `Europe/Berlin`): the end of the round's results-published day in Frankfurt, from the "Results published" column of the ECB's round calendar [`SPF_rounds_dates.pdf`](https://www.ecb.europa.eu/stats/prices/indic/forecast/shared/files/SPF_rounds_dates.pdf). 2024Q4 (published 18/10/2024) opens at 2024-10-18T21:59:59.999999Z; a winter round such as 2025Q1 (31/01/2025) at 2025-01-31T22:59:59.999999Z. Reference: `<calendar URL>#round=<round>;results_published=<day>`.
- The ECB publishes each round's results on its SPF pages that day; the individual replies may be added to the zip later, but they are the same replies the published averages are made of (checked below), so the consensus is public on the results day.
- Never the gate: the questionnaire or reply-deadline dates, the zip's `Last-Modified` or member timestamps, SDMX `VALID_FROM`, or our capture time. The SDMX history is never used for as-of values.
- Check against the ECB's own averages (SDMX dataset `SPF`, series `Q.U2.<topic>.<bin or POINT>.<year>.Q.AVG`, read 2026-11-11): for every round 2017Q1–2026Q3, every calendar-year mean point matches (to 1e-6; e.g. 2026Q3 HICP 2026: 2.7317), and 9,676 of 9,688 calendar-year means and bins match. The 12 others are the bins of 2023Q1 core HICP 2024, off by at most 0.0005 points. SDMX also lists 44 bins, one per Q2-round target, that the round's CSV header does not have; they were not compared. Leaving out all-zero replies is what the ECB does too (2018Q1, forecaster 52). SDMX's rolling series (`P9M`, `P21M`) are not the round's labelled rolling targets, so rolling Records were not compared.

## Selection and Raw captures

- `EcbSpfAdapter` reads `start_round` and `end_round` (inclusive, `YYYYQn`) and two Raw captures: `SPF_individual_forecasts.zip` (one `<round>.csv` per round since 1999Q1, each holding sections with their own header) and `SPF_rounds_dates.pdf` (read with pypdf). The run declares one window of rounds, each ending at its results day, so it states a complete-coverage frontier; `discovery_cursor` is `end_round`.
- `acquire.py` captures both from `https://www.ecb.europa.eu/stats/prices/indic/forecast/shared/files/` and writes the selection unchanged; the backfill selection is `{"start_round": "2017Q1", "end_round": "2026Q3"}` (39 rounds, 936 Records, no Gaps on the capture of 2026-11-11). The ECB also publishes `SPF_individual_forecasts_by_round.zip`, which already holds 2026Q4; the Adapter reads the name the plan names.
- The sample (`SAMPLE`, in `samples/ecb-spf/`): rounds 2024Q3 and 2024Q4, between which the HICP and core HICP bins change from one point to half a point wide; 48 Records.

## License and use

- `license_tag`: `ecb:free-use-cite-source:reproduce-accurately-cite-ecb-state-changes`.
- The ECB's [copyright notice](https://www.ecb.europa.eu/home/disclaimer/html/index.en.html) (read 2026-10-28): users "may make free use of the information obtained directly from" the website; reproduced information "must appear accurately and the ECB must be cited as the source"; a modification by the user "must be stated explicitly".
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligations: name the ECB SPF as the source (provenance URL) and say that the consensus values are our averages of the ECB's individual replies (each Record's `aggregate`), which match the ECB's published averages.

## Gaps and limits

- Gap reasons: `capture_unavailable:<error>` (the zip or the calendar missing, changed or unreadable), `no_results_day_in_calendar` (a selected round the calendar does not date), `round_csv_missing` (a dated round with no CSV in the zip) and `unrecognised_round:<detail>` (an unknown section title, a header not starting `TARGET_PERIOD,FCT_SOURCE,POINT`, a cell that is not a number, or an unknown bin code: the whole round fails closed).
- A target period no forecaster answered gives no Record. A forecaster's reply is never shown, so no Record names a forecaster.
