# Eurostat GDP vintages (`eurostat-gdp`)

Euro area and EU quarterly real GDP as each Eurostat vintage printed it, from the dataset `ei_na_q_vtg` ("Gross domestic product (GDP) - quarterly data - vintages based on ESA 2010"). Eurostat stores a vintage per REVDATE: the day it wrote values to the database, either with a GDP news release (the t+30 preliminary flash, the t+45 update with employment, the t+65 estimate) or as a plain database update with no release. One Record is one area × adjustment × unit × quarter at a REVDATE where its value changed. Archetype `numeric_releases`.

## Records

- `payload_kind` is `gdp_vintage`. The payload holds each code with a readable label next to it: `geo` (`EA` Euro area, `EU` European Union, both in their changing composition) and `geo_label`; `s_adj` (`SCA` seasonally and calendar adjusted, `NSA` unadjusted) and `s_adj_label`; `unit` (`CLV05_MEUR`, chain-linked volumes (2005), million euro) and `unit_label`; `na_item` (`B1GQ`, gross domestic product at market prices) and `na_item_label`; `quarter` (`2025:Q1`); `revdate` (`YYYY-MM-DD`); `value` (the level as stored); `growth_qoq_pct` and `growth_yoy_pct`; `change` (`first_print`, `revision`, or `first_in_capture` when a selection names only some REVDATEs); `revdate_kind` (`gdp_release` or `database_update`); `estimate` (`t+30`, `t+45`, `t+65`, null on a database update) and `release_code` (the release's code, e.g. `2-05092025-ap`, null on a database update).
- Growth is computed inside each vintage: q/q against the previous quarter and y/y against the same quarter a year earlier, both from that REVDATE's own levels, rounded to one decimal as Eurostat prints growth. It uses the same inputs and the same `available_at` as the level, so it cannot leak a later revision; on a release day it reproduces the printed growth (2025-Q1 at 2025-09-05: 0.6% q/q, as printed). When the base quarter is not in the vintage, the growth is null.
- Emitted on change: a quarter's Record appears at the first REVDATE that prints it and again only when its level, q/q or y/y changed (a revision of the base quarter changes the growth and is a new version even when the level did not change). An unchanged REVDATE gives no Record.
- `logical_key` is `<geo>:<s_adj>:<unit>:B1GQ:<quarter>`, `vintage_key` is the REVDATE, `record_id` is `eurostat-gdp:<logical_key>:<revdate>`, e.g. `eurostat-gdp:EA:SCA:CLV05_MEUR:B1GQ:2025:Q1:2025-10-20`.
- The catalog declares `form: "table"`, `versions: "replace"` with `version_fields: ["revdate"]` (each REVDATE is a new value for the same number), and the filters `geo`, `s_adj`, `unit`, `na_item`, `quarter`, `revdate`, `revdate_kind` and `estimate`. Search shows the latest visible vintage; a `revdate` filter or `versions: "all"` shows earlier ones. `SPEC.shape` is `values`.
- HICP and the release texts are the `eurostat-releases` Source; this Source holds no release text.

## Available-at

- On a GDP release day (precision `exact`, basis `source_declared_time`): 11:00 Europe/Luxembourg on the REVDATE (09:00 UTC in summer, 10:00 UTC in winter). A REVDATE is a GDP release day when the euro-indicators Atom feed lists a release that day whose title starts with "GDP" ("GDP up by 0.1% ...", "GDP and employment both up ..."; not "Government debt at 88.2% of GDP"). Its estimate follows from the days since the quarter end: ≤35 is t+30, ≤55 is t+45, otherwise t+65, which gives one of each per quarter. Reference: `<release URL>#published=<feed time>;estimate=<t+N>;rule=gdp-release-day-11:00-Europe/Luxembourg`.
- Otherwise, a database update with no release (precision `day`, zone Europe/Luxembourg): the end of the REVDATE in Luxembourg. Reference: `<API URL>#revdate=<day>;rule=database-update-end-of-day-Europe/Luxembourg`.
- Evidence: the feed's `<published>` is the release time, 11:00 Luxembourg ("Euro indicators are released at 11:00 CET", [release calendar](https://ec.europa.eu/eurostat/news/release-calendar)); the REVDATE is the day the vintage was stored. Never the gate: the dataset's `updated` stamp, PDF dates, or our capture time.
- A feed page that cannot be read is a Gap, and its release days then read as database updates: later, never early.

## Selection and Raw captures

- A selection names `geos`, `s_adj`, `quarters` (`from`, `to`, e.g. `2025-Q1`), `revdates` (null for every REVDATE; a list captures only those) and `feed_pages` (pages of the euro-indicators feed, 500 entries each; pages 1–9 cover 2017 on).
- `acquire.py` captures `ei_na_q_vtg.json`, the dissemination API's JSON-stat answer (`https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/ei_na_q_vtg?format=JSON&lang=EN&geo=..&s_adj=..&sinceTimePeriod=..&untilTimePeriod=..`, starting four quarters before `quarters.from` so the first quarter's y/y can be computed), and `feed/page-<n>.xml`, the feed pages, pausing 3 s between them (the feed rate-limits). `BACKFILL` in `acquire.py` is the full selection: both areas and adjustments, 2016-Q1..2026-Q2, every REVDATE (about 190 KB), feed pages 1–9.
- The sample (`SAMPLE`, in `samples/eurostat-gdp/`): euro area SCA real GDP for 2025-Q1 at two REVDATEs, 2025-09-05 (the t+65 release of 2025-Q2, 11:00 Luxembourg) and 2025-10-20 (a database update with no release, which revised every quarter), with 2024-Q1..2024-Q4 for the growth, and feed page 1 (2023-07..2026-11), captured 2026-11-11. Since the sample names only two REVDATEs, its first Record is `first_in_capture`, not the first print.

## License and use

- `license_tag`: `eurostat:cc-by-4.0:cite-eurostat`.
- Eurostat's [copyright and reuse policy](https://ec.europa.eu/eurostat/about-us/policies/copyright) (Commission Decision 2011/833/EU): Eurostat data may be reused free of charge for any purpose, commercial or not, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), provided the source is acknowledged and changes are indicated.
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligations: cite Eurostat as the source (each Record's provenance URL) and state that the growth rates are computed by us from Eurostat's levels.

## Gaps and limits

- The t+30 preliminary flashes of 2025-04-30 and 2026-04-30 have no vintage in `ei_na_q_vtg`: the dataset's first REVDATE for 2025-Q1 is 2025-05-15 (t+45) and for 2026-Q1 2026-05-13. Their figures are only in the release text (`eurostat-releases`).
- Gap reasons: `capture_unavailable:<error>` (the vintages answer missing, changed or not the expected JSON-stat dimensions) and `feed_unavailable:<error>` (a feed page missing or not an Atom feed).
- A quarter missing from a later vintage gives no Record and no tombstone; the earlier value stays the latest.
- The areas change composition (EA20 to EA21 in 2026); `ei_na_q_vtg` stores the euro area as `EA` in its composition at each REVDATE, so a level jump at a composition change is not growth. The growth inside one vintage uses one composition.
