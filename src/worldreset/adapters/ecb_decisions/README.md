# ECB monetary policy decisions (`ecb-decisions`)

The ECB Governing Council's monetary policy decision press releases from 2017 on, and for each scheduled decision one row of the three key ECB interest rates as announced. Archetype `text_documents`, form `documents` with `table_kinds: ["key_rates"]` and `table_link: "decision_day"` (the structure of `tests/fixture_sources/fixture_statement_rates`).

## Records

- **Releases.** The 77 scheduled decisions of 2017-01..2026-08 (type 92 in the ECB publications database, titled "Monetary policy decisions") each give a `press_release` Record and a `key_rates` row. Four more releases are documents only (`DOCUMENT_ONLY` in `adapter.py`), each a `press_release` with no rates row:
  - PEPP, `ecb.pr200318_1`, 2020-03-18 23:45 CET, `scheduled: false`;
  - TLTRO III recalibration (`ecb.pr200430`) and PELTRO (`ecb.pr200430_1`), 2020-04-30 15:30 CEST, `scheduled: true`: 30 April 2020 was a scheduled meeting and these follow up on it;
  - the statement after the ad hoc meeting, `ecb.pr220615~2aa3900e0a`, 2022-06-15 14:10 CEST, `scheduled: false`. It is filed as type 1, so `acquire.py` keeps it by name: a type-92 filter alone misses it.
  - Every other release listed under type 92 (collateral, liquidity lines, strategy) is a raw-only row `not_a_decision_release`, no Record.
- **`press_release`** payload: `decision_day` (`YYYY-MM-DD`, from the page name), `scheduled` (boolean, from the release itself; there is no meeting calendar), `release` (e.g. `mp240912`, `pr200318_1`), `title` (the listing's title), `rates_decision` (true for the 77 decisions), `note` (why a document-only release is in) and `text` (the page's `<main>` text up to the contact block). `logical_key` = `release`; `record_id` = `ecb-decisions:<release>`, e.g. `ecb-decisions:mp240912`.
- **`key_rates`** payload, one row per decision: `dfr`, `mro`, `mlf` (the printed decimals as strings, % per annum), `change_bp` (the change in basis points the release prints for the decision, signed; 0 when the rates stay unchanged), `effective_date` (`YYYY-MM-DD` from "with effect from ..." / "take effect from ...", null for an unchanged decision and for 2019-09-12, which prints none), `unit` and `label`. Codes and labels: DFR = deposit facility rate, MRO = main refinancing operations rate, MLF = marginal lending facility rate. `record_id` = `ecb-decisions:<release>:key_rates`.
  - Rates are read from the sentences that set or keep them, names matched to percentages in the order they appear. 2019-09-12 and 2024-09-12 give the DFR in one sentence and MRO + MLF in a second "respectively" sentence; this reads them as one. A rate sentence naming rates and percentages in different numbers, or a decision that leaves a rate unstated, fails closed: the document stays and the row is a Gap.
  - `change_bp` comes from a sentence that decides ("decided to", "will be"), never from guidance on a later meeting ("intends to raise ... by 25 basis points", 2022-06-09) and never from a spread sentence. On 2024-09-12 it is the printed DFR cut (-25); MRO and MLF fell 60 bp with the spread change, which the row's rates show.
  - Checked on all 77 decision pages plus the two after the window (captured 2026-11-11): every page parses, and each `change_bp` equals the DFR's difference from the previous decision.
- Filters: `decision_day` (date), `scheduled` (boolean), `release` (lower-cased). Default search finds the press releases; `payload_kind: "key_rates"` with `source: "ecb-decisions"` lists the rates table. `versions` is None: one Vintage per release (`vintage_key` `published`), its digest kept in provenance.

## Available-at

- Scheduled decision, press release and rates row alike (precision `exact`, basis `source_declared_time`): 13:45 Europe/Berlin on the decision day up to the meeting of 2022-06-09, 14:15 from the meeting of 2022-07-21. Reference: `<page URL>#rule=decision-day-13:45-Europe/Berlin;sha256=<digest>` (or `14:15`).
- Evidence: the ECB's press release of 2022-06-27, "ECB to publish monetary policy decisions at 14:15 CET", moving the release from 13:45; the foedb `pub_timestamp` of every decision from 2017-10-26 matches the rule (11:45/12:45 UTC, then 12:15/13:15 UTC). The January–September 2017 `pub_timestamp`s are midnight and are never used.
- Document-only releases (precision `exact`, basis `direct_public_time`): their own foedb `pub_timestamp`. Reference: `<page URL>#rule=foedb-pub_timestamp=<UTC time>;sha256=<digest>`.
- Never the gate: the effective date of the rates, the press conference time, or our capture time.

## Selection and Raw captures

- `acquire.py` reads `https://www.ecb.europa.eu/foedb/dbs/foedb/publications.en/versions.json` on every run, since the database's path (`<version>/<hash>`) changes on each rebuild of the site, then `metadata.json` and every `data/0/chunk_<n>.json` (13 values per release, in the order of metadata's `header`; an HTML error page instead of a chunk stops the run, and the chunks must add up to `total_records`). It keeps the type-92 releases and those of `DOCUMENT_ONLY` whose page name holds a day inside `start_day..end_day` (and inside `days`, when given), captures each page under `pages/`, and writes them into `selection.json` with the listing's id, `pub_timestamp`, type, title and path.
- `EcbDecisionsAdapter` reads `start_day`, `end_day`, optional `days` and `releases`. A selection of whole days declares a window of days (each ending at midnight Frankfurt) and so a complete-coverage frontier; one naming `days` states none. `discovery_cursor` is `end_day`.
- Backfill selection: `{"start_day": "2017-01-01", "end_day": "2026-08-31"}`: 81 Records of `press_release` and 77 `key_rates` rows.
- The sample (`SAMPLE`, in `samples/ecb-decisions/`): the PEPP release, 2022-06-09 (the last 13:45 decision), 2022-07-21 (the first 14:15 one) and 2024-09-12 (rates in two sentences); 7 Records, 436 KB. The listing chunks (15 MB) are not shipped; `selection.json` holds their entries for the four releases.

## License and use

- `license_tag`: `ecb:free-use-cite-source:reproduce-accurately-cite-ecb-state-changes`.
- The ECB's [copyright notice](https://www.ecb.europa.eu/home/disclaimer/html/index.en.html) (read 2026-11-11): users "may make free use of the information obtained directly from" the website; reproduced information "must appear accurately and the ECB must be cited as the source"; a modification by the user must be stated explicitly. Each press release also says "Reproduction is permitted provided that the source is acknowledged."
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligations: keep the text and printed rates unchanged and the ECB named as the source (provenance URL, the rates row's `label`).

## Gaps and limits

- Gap reasons: `page_unavailable:<error>` (a page missing, changed or without readable `<main>` text), `key_rates_not_recognised:<detail>` (the rates row only; the document stays), and raw-only rows `not_a_decision_release` and `no_decision_day_in_name`.
- There is no meeting calendar (scheduled vs held): `scheduled` comes from the release itself, as agreed with Xinyue (2026-11-10).
- The pages are today's copies. The ECB does not revise these releases; a page changed after publication would be served as today's text from the decision time.
