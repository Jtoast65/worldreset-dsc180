# Iowa Electronic Markets prices and prospectuses (`iem-markets`)

The Iowa Electronic Markets (IEM, University of Iowa Tippie College of Business) run real-money prediction markets on elections and a few other events. Each contract pays $1 if its outcome happens, so its price reads as the market's probability of that outcome. This Source holds each market's prospectus and its daily prices, 2017 on (3 to 8 markets a year; Congress26, House26 and Senate26 trade into 2026). Archetype `prediction_market_prices`, form `documents` with table rows (`table_kinds: ["daily_price"]`, `table_link: market`), `versions: None`.

## Records

- `daily_price`: one row per market x contract x trade day, from the market's price-history page (`/iem_pricehistory/pricehistory/?Market_ID=<id>&Month=<Month>&Year=<YYYY>`).
  - `units` and `dollar_volume` traded; `low`, `high` and `last` price in dollars. `*_printed` keep the prices as printed.
  - A price printed 0.000 is null: the IEM prints 0.000 for a day with no quote.
  - `carried`: true for a row with zero units, whose last price is carried from an earlier day. No fill of our own.
  - Rows dated before the market's Open Date are dropped (a raw-only row).
  - `contract_terms`: the contract's payoff as the info page states it.
  - `logical_key`: `<market>:<contract>:<trade day>`. `vintage_key`: `as_published`.
  - Vertical `forecasts`. Naming `{key: [payload_kind, market, contract], label: "{market} {contract}"}`.
- `prospectus`: one per market, the prospectus page's text (contracts and payoff rules), with the info page's description, contract list and open and close dates. Vertical `documents`. Filter `market`.

## Available-at

- A `daily_price` row opens at 23:59:59.999999 America/Chicago on its trade day (precision `day`, basis `source_declared_time`). The low and high span the whole day and the last price is the last trade before midnight, Iowa City time.
- A prospectus opens at the first copy of it we hold (precision `exact`, basis `exact_payload_capture`):
  - the Archive's first capture of the prospectus page, or of the old `/markets/pr_<market>.html` page (now 404), whichever is earlier;
  - else the time we captured today's page.
- Never the gate: the info page's Open Date (it only drops earlier rows).

## Selection and Raw captures

- Selection: `start_day`, `end_day`, `markets` (per market: `slug`, `info`, `prospectus`, `prices` by month, `wayback`) and `probed`.
- `acquire.py`:
  - Reads the list pages (`/markets/current-markets/`, `/markets/recent-markets/`, `/markets/historical-data/`) and their group pages for the info pages (`/iem_market_info/<slug>/`). A market whose open-to-close span misses the selection's days, or whose name starts "Test", is skipped.
  - Captures one price page per month from the market's open to its close, inside the selection's days. The page takes the month by name (`Month=November`); a number is ignored and gives January.
  - Probes the Market_IDs between listed ones that no info page gives (CAN25_SS and CAN25_WTA, 439 and 440, are on no list page). It walks months from the lower neighbour's open to the first month with rows, and on until a month without rows.
  - Unless `wayback` is false, saves the Archive's listing of each prospectus URL and of the old `pr_<market>.html`, with each one's first successful copy.
- `BACKFILL`: 2017-01-01 to 2026-08-31, all listed markets, probing on, Wayback on.
- Sample (`SAMPLE`, 316 KB in `samples/iem-markets/`), captured 2026-12-02 with `wayback: false` from the cloud, which the Archive refuses:
  - PRES20_WTA (Market_ID 384), November 2020: 8 rows (two contracts, 11/01 to 11/04; the page prints no later day). Its info page links no prospectus: a Gap.
  - Congress26 (442), November 2025: 150 rows, and its prospectus, opening at our capture time.
  - Rerun `acquire.py` with `SAMPLE` and `wayback: true` where the Archive answers to date the prospectus by its first Wayback copy.
- The IEM asks for no contact header. Avoid the `/wp-admin/` form posts: the price page answers a plain GET.

## License and use

- `license_tag`: `uiowa-iem:no-license-stated:cite-iem-short-quotes-of-prospectus`.
- The site states no license or terms of use for its data; its pages print "©2026 The University of Iowa". Read 2026-12-02.
- Internal use only, as in [DATA-LICENSES.md](../../../../DATA-LICENSES.md); cite the Iowa Electronic Markets. Quote no more of a prospectus than short passages in public material.

## Gaps and limits

- `info_page_unreadable:<error>`, `price_page_unreadable:<market>:<month>:<error>`, `price_page_names_other_market:<market>:<month>:<name>`, `no_rows:<market>:<month>`.
- `no_prospectus:<market>`: no prospectus link and no Wayback copy; every probed market (no info page).
- `prospectus_page_unavailable`, `prospectus_copy_unavailable`, `prospectus_unreadable:<error>`.
- Raw-only rows: `row_without_seven_cells:<text>` (the pages leave `<td>` unclosed, so each row's cells are counted), `row_before_open_date:<day>`, `row_outside_month:<day>`.
- Prices are not revised, so `versions` is None. One Wayback copy of a price page should still be compared with today's where the Archive answers.
- Thin markets: trader caps of $500 and many no-trade days. Rows are kept as printed and flagged `carried`, never filled.
- No trader data: the pages print market totals only.
