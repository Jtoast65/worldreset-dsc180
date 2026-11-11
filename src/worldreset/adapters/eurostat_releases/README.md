# Eurostat euro-indicator releases and HICP first prints (`eurostat-releases`)

Eurostat's euro-indicator news releases (inflation, GDP, unemployment, industry, trade ...), each published at 11:00 Luxembourg, and the HICP rows the inflation flash and final releases print. A release and the numbers it publishes stay one documents Source with `table_kinds` (README, Adding a Source, step 5): default search finds the releases; `payload_kind=hicp` lists the HICP rows. Archetype `text_documents`. GDP vintages are the `eurostat-gdp` Source.

## Records

- `payload_kind` `release`: one per euro-indicator release in the feed. Payload: `release_code` (`2-19012026-ap`), `release` (`FLS` flash HICP, `FIN` final HICP, `t+30`/`t+45`/`t+65` GDP estimate, else null), `release_day`, `title`, `text` (title, the feed's summary and, where a PDF capture is listed, the PDF's text layer), `url` (the release page) and `version`. One Record per release, read with plain exact BM25 (no section split).
- `payload_kind` `hicp`: one per coicop × geo × reference month and release, for the ten aggregates the flash prints (`CP00` All-items HICP, `TOT_X_NRG`, `TOT_X_NRG_FOOD_NP`, `TOT_X_NRG_FOOD` core, `FOOD`, `FOOD_P`, `FOOD_NP`, `NRG`, `IGD_NNRG`, `SERV`) and every geo the dataset holds. Columns: `annual_rate` (y/y %), `monthly_rate` (m/m %) and `index` (2015=100), as Eurostat prints them, with `coicop_label` and `geo_label` next to the codes, `status` (the dataset's flags per column, e.g. `e` estimate), `notes`, `dataset` (`prc_hicp_fp` to 2025-12, `prc_hicp_fpd` from 2026-01, where the all-items code `TOTAL` is stored as `CP00` and kept in `coicop_published`), and the `release` (`FLS`/`FIN`) and `release_code` of the release that printed it.
- Release types come from the title: "Euro area annual inflation …" is a flash, for the release month when released on the 25th or later, else for the month before; "Annual inflation … in the euro area" is a final, for the month before. A GDP release's estimate comes from the days since its quarter's end: ≤35 t+30, ≤55 t+45, otherwise t+65. On feed pages 1–9 this gives exactly one flash and one final per month and one of each GDP estimate per quarter (checked 2026-11-11).
- Keys: a release is `release:<code>`; an HICP row is `hicp:<coicop>:<geo>:<month>`. `vintage_key` is the version: `feed`, `pdf`, `wayback-pdf` or `pdf-reupload` for a release; `FLS`, `FIN` or `<release>-corrected-<day>` for an HICP row. `versions: "replace"` with `version_fields: ["release", "release_code"]`: FLS then FIN are versions of one row, and a filter on either shows that release's rows even after a later one replaces them.
- General news releases filed in the same collection in 2017–2020 (theme prefixes 1, 5, 7, 8 and 9, which stop after 2020) are left out.

## Available-at

- Every release and its HICP rows (precision `exact`, basis `source_declared_time`): the feed entry's `<published>` time, 11:00 Luxembourg written in UTC (10:00Z in winter, 09:00Z in summer). Evidence: Eurostat's [release calendar](https://ec.europa.eu/eurostat/news/release-calendar), "Euro indicators are released at 11:00 CET", and the feed itself.
- A re-uploaded PDF: the `t=` of a PDF's URL is its upload time in epoch milliseconds. If it is before publication, today's PDF is the published one and opens with the release. If it is after, today's PDF opens at `t=` (basis `direct_public_time`), and the first version is the Wayback copy from before `t=` when one is captured, else the feed's title and summary. 2-08122020-ap (GDP, 2020Q3) was re-uploaded 2020-12-17T08:03:43.941Z to fix Sweden's y/y sign.
- First prints: each HICP row is checked against the figure the release prints. Today only the title is checked (the euro area all-items annual rate). On a mismatch the printed value is the first print (`notes: annual_rate_as_printed_in_title`), and the dataset value is a later version only at a dated correction (`CORRECTIONS` in `adapter.py`); undated, it gets no Record and a Gap. The known cases:
  - 2018-12 FIN (printed 1.6, dataset 1.5), 2019-02 FIN (1.5 vs 1.8) and 2019-09 FLS (0.9 vs 0.8): undated, so Gaps.
  - 2025-12 FIN (1.9 vs 2.0): updated 2026-02-06 per `prc_hicp_fp`'s description; the dataset value opens at the end of 2026-02-06 Luxembourg (2026-02-06T22:59:59.999999Z).
  - 2026-01 FLS: five euro area cells corrected by the 2026-02-05 11:00 corrigendum on the release page (flagged `r` in table 1: FOOD m/m, FOOD_NP y/y and m/m, IGD_NNRG m/m, SERV m/m). Their corrected values open at 2026-02-05T10:00:00Z.
  - 2026-01 FIN: TOT_X_NRG_FOOD_NP y/y updated 2026-03-03 per `prc_hicp_fpd`'s description (end of that day, Luxembourg).
  - For the last two, the first-printed value is in no capture yet: the first-print row leaves that column null (`notes: first_print_not_captured:<column>`) and a Gap names it.
- Never the gate: dataset `updated` stamps, PDF creation dates, the `t=` of a PDF uploaded before publication, or our capture time. The fpd back-cast (periods before 2026-01 in `prc_hicp_fpd`) is never read.

## Selection and Raw captures

- Selection keys: `feed_pages` (Atom feed captures), `start_day`/`end_day` (release days whose documents are emitted), optional `codes` (only these releases' documents), `hicp` (`filename`, `month`) and `pdfs` (`code`, `filename`, `url`, optional `wayback`). The feed also supplies the release of each HICP month, whatever the window.
- `acquire.py` captures each feed page (`_eurostat/feed.py`, `FEED_URL`, 500 entries a page, pages 1–9 cover 2017 on; no session token needed, a 4 s pause between pages since it rate-limits), the HICP responses from the dissemination API (`prc_hicp_fp`/`prc_hicp_fpd`, the ten aggregates, units RCH_A, RCH_M, I15, every geo) and the listed PDFs.
- Wayback copies of PDFs: web.archive.org refuses this cloud environment. Fetch them on a laptop with `Accept-Encoding: identity`, save the body from `iter_raw()` with `record_capture`, save the response headers as a small JSON capture next to it, and accept a file only if it parses to the end (a capture can stop at exactly 1 MiB and still match its CDX digest).
- The sample (`SAMPLE`, in `samples/eurostat-releases/`): feed pages 1 and 2 (2020-11..2026-11), the HICP responses for 2025-12 and 2026-01, and today's 2-08122020-ap PDF; five releases' documents.

## License and use

- `license_tag`: `eurostat:cc-by-4.0:cite-eurostat`.
- Eurostat's [copyright and reuse policy](https://ec.europa.eu/eurostat/about-us/policies/copyright) (Commission Decision 2011/833/EU), read 2026-11-11: Eurostat data and texts may be reused free of charge, for commercial or non-commercial purposes, under CC BY 4.0, with Eurostat acknowledged as the source and changes indicated.
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligations: cite Eurostat (each Record's provenance URL) and state any value we derive.

## Gaps and limits

- Gap reasons: `feed_unavailable:<error>`, `hicp_unavailable:<error>`, `release_not_in_feed:<FLS|FIN>` (an HICP month whose release the feed pages do not hold), `pdf_unavailable:<error>`, `wayback_pdf_unavailable:<error>`, `dataset_value_undated:<release>:<geo>:<coicop>:annual_rate=<value>` and `first_print_not_captured:<release>:<geo>:<coicop>:<unit>`.
- Not built yet: the first-print check against the HTML tables (from 2024-02) and the euro area rows of the PDF tables before that; the release text from the HTML page (from 2024-02-20) rather than the feed summary; the Jan–Jul 2017 flash components from the PDF table (those months are not in `prc_hicp_fp`); the Wayback first versions of re-uploaded PDFs (2-08122020-ap, 2-16112021-ap).
