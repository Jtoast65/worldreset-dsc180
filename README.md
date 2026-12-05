# WorldReset

WorldReset is a chronological-replay environment for forecasting agents. At a simulated time `t`
it serves only what was publicly knowable at `t` from heterogeneous historical Sources (news,
statistical releases with revisions, expert surveys, filings, reference pages, discussions,
market data, advisories and images). Agents and their harnesses live outside it and use it through
an HTTP API with thin MCP, Python and CLI clients.

One rule governs everything: a Record is visible only when `available_at <= As-of time`, where
`available_at` is the evidence-backed moment its information became public. Future Records must not
change anything an earlier query can observe: results, counts, rankings, snippets or errors.
Read [CONTEXT.md](CONTEXT.md) before writing code; it defines these terms and the synonyms to avoid.

## Status

| Built | Not built yet |
|---|---|
| Typed Records, Lance storage in month segments, atomic Published head | Episodes (Clock, Budget, Forecast state) |
| Source Adapters on small bounded samples (see Sources) | Forecasts, Resolutions and Scores; the QA question format |
| The question file format and its checks, for judgmental and quant Questions (see Questions) | |
| Time-gated HTTP, Python, MCP and CLI reads | Historical backfill beyond the samples, rolling ingestion |
| Research Tools for agents: `sources`, `search` (exact visible-set BM25; a BM25 + dense hybrid for news by configuration), `read` | Persistent deployment, CI, backup |

## Quick start

Python 3.11+ and [uv](https://docs.astral.sh/uv/):

```bash
uv sync --dev
uv run pytest -q
uv run ruff check src scripts tests
```

Working with a coding agent: [AGENTS.md](AGENTS.md) holds the rules it should follow (Codex and
Cursor read it; for Claude Code, put `@AGENTS.md` in your own `CLAUDE.md`, which git ignores).

The tests need no download or network: they build synthetic Raw captures, and
`tests/integration/test_mini_world.py` uses the real ones in `samples/`.

### Try the mini world

`samples/` holds a small real sample of each Source, Raw captures exactly as their
Adapters read them; [samples/README.md](samples/README.md) says what each holds, where it came
from and on what terms. One command publishes them all into a new store and searches it, with no
download and no embedding server (every Source is served with exact BM25):

```bash
uv run python scripts/build-mini-world.py --data-root /tmp/mini-world
```

It prints each Source's Records and Gaps (the expected counts are in
[samples/README.md](samples/README.md)), one example search per Source with its
top results and the same search one microsecond before the found Record became visible, and the
`export` line that serves the store as shown below. Running it again on that store reuses every
segment and index.

### Capture, publish and serve

To capture the bounded samples yourself (data goes to the git-ignored `data/` directory) and run
an Adapter without publishing anything:

```bash
uv run python scripts/acquire-samples.py --source all --contact-email you@ucsd.edu
uv run python scripts/run-adapter.py --source reddit-comment-bundles \
    --raw-root data/raw/reddit-comment-bundles --records 2
```

`scripts/publish-source.py` publishes one run of any registered Source into a store (Adding a
Source, below) through `worldreset.publication`, which builds the indexes before the head moves
and refuses a head that another publication moved meanwhile. Each Source version is stored as
month segments, one immutable Lance dataset per UTC month of `available_at`: a run published
against the current Source version (`--mode merge`) writes only the months it adds or changes,
and older Environment versions keep reading their own files. Indexes are keyed by what shapes
them, including each Source's title function and payload shape, so a stale one is never reused:
the next publication builds it again.

Every Source is ranked by exact BM25 except news, whose SPEC names `news-hybrid`: BM25 fused with
dense vectors, which needs an OpenAI-compatible embedding server (`WORLDRESET_EMBEDDER`) and
vector segments. On a machine without them, serve news with exact BM25, for publication and
search alike. `WORLDRESET_RETRIEVERS` maps Source ids to Retrievers; a Source it does not list
keeps the Retriever its SPEC names, so this is enough:

```bash
export WORLDRESET_RETRIEVERS='{"forecast-news": "exact-bm25"}'
```

Then serve the store and query it:

```bash
export WORLDRESET_DATA_ROOT=/path/to/store WORLDRESET_API_KEY=dev-key
uv run python -m worldreset.api                    # HTTP on 127.0.0.1:18780 (WORLDRESET_PORT)
uv run python -m worldreset.clients.cli browse --source-id reddit-comment-bundles --as-of 2019-06-16T00:00:00Z
WORLDRESET_AS_OF=2019-06-16T00:00:00Z uv run python -m worldreset.clients.mcp   # MCP over stdio
```

## Reproducing our Q1 results

Our Q1 project has two results: a baseline forecasting pilot and the Politics QA question
pilot. Both run from the repository root after the Quick start setup (`uv sync --dev`, Python
3.11+). The baseline pilot needs no download and no API keys.

### Baseline pilot: two naive forecasters

The pilot generates quant Questions from the Treasury par yield and ECB exchange rate samples
(the value 1, 3 and 5 business days ahead), then scores two naive forecasters, a random walk and
climatology, with mean pinball loss. Every read goes through the time-gated HTTP API.

1. Build the mini world from `samples/` (no download):

   ```bash
   uv run python scripts/build-mini-world.py --data-root /tmp/mini-world
   ```

2. Serve it, in a first terminal:

   ```bash
   export WORLDRESET_DATA_ROOT=/tmp/mini-world WORLDRESET_API_KEY=dev-key
   export WORLDRESET_RETRIEVERS='{"forecast-news": "exact-bm25"}'
   uv run python -m worldreset.api
   ```

3. In a second terminal, generate the Questions and score the forecasters:

   ```bash
   uv run python scripts/generate_pilot_questions.py --out pilot_questions.jsonl
   uv run python scripts/baseline_pilot.py pilot_questions.jsonl --out losses.csv
   ```

The first command writes 194 treasury-rates and 93 ecb-fx Questions. The second prints mean
pinball loss per Treasury tenor and per currency for both forecasters, and writes every
per-forecast loss to `losses.csv`. `uv run pytest -q tests/test_baseline_pilot.py` tests the
pilot without a server.

### Politics QA pilot

[docs/qa-pilot-reproduction.md](docs/qa-pilot-reproduction.md) gives the full steps and the
expected counts. The summary of the saved November run makes no model requests:

```bash
python3 scripts/summarize-qa-pilot.py data/questions/politics-qa-pilots-2026-11-10
```

The saved pilot bundle is not in git (`data/` is git-ignored); ask the pilot owner for it. Without
it, this test runs the whole pipeline with a fake model and fake reviews:

```bash
uv run pytest -q tests/question_pipeline/test_qa_pipeline.py::test_end_to_end_fake_run_outputs_twenty_candidates_and_five_selections
```

## Layout

```
src/worldreset/
  core/        Record, availability evidence and time rules (pure, no I/O)
  adapters/    one package per Source, plus the registry, the SourceSpec contract and capture helpers
  storage/     the Lance Record store: month segments, Source versions, Environment publication
  research/    catalog, deterministic Record projection, base index, chunker, search and read
    embedding/ Embedders: texts to vectors (fake, OpenAI-compatible HTTP, precomputed table)
    retrieval/ Retrievers that rank eligible Records: exact BM25 by default, dense vectors, fusion
  publication.py  publishes Adapter runs: stage, carry other Sources forward, index, move the head
  questions/   the question file format (JSON lines) and the checks a question set must pass
  api/         the HTTP service: the single place the time gate is enforced
  clients/     thin HTTP-only wrappers: Python client, MCP server, CLI
src/question_pipeline/  the question-generation pipeline: stages to build, the target allocation
scripts/       acquire, dry-run and publish a Source, build the mini world, the new-Source scaffold
samples/       a small real sample of each Source's Raw captures: the mini world
question_sets/ accepted question sets and their review results
tests/         mirrors src/; tests/adapters/test_registry.py checks every Source package;
               tests/fixture_sources/ holds test-only Sources the shared tests run on
```

## Sources

Each Source is one package under `src/worldreset/adapters/`, named after its id with "-" replaced
by "_". Its `README.md` (the Source card) states what a Record is, the exact Available-at rule and
its evidence, the selection and Raw captures, license terms and known gaps. Code that several
Sources share lives in a package whose name starts with "_", which the registry does not take for
a Source: `_reddit` holds the archive capture, page reading and time rules of both Reddit Sources.

| Source | Archetype | Package |
|---|---|---|
| `forecast-news` | dated document stream | [forecast_news](src/worldreset/adapters/forecast_news/README.md) |
| `reddit-submissions` | text documents | [reddit_submissions](src/worldreset/adapters/reddit_submissions/README.md) |
| `reddit-comment-bundles` | text documents | [reddit_comment_bundles](src/worldreset/adapters/reddit_comment_bundles/README.md) |
| `cbo-projections-archive-budget` | numeric releases | [cbo_projections_archive_budget](src/worldreset/adapters/cbo_projections_archive_budget/README.md) |
| `cbo-projections-archive-economic` | numeric releases | [cbo_projections_archive_economic](src/worldreset/adapters/cbo_projections_archive_economic/README.md) |
| `ecb-decisions` | text documents | [ecb_decisions](src/worldreset/adapters/ecb_decisions/README.md) |
| `ecb-fx` | numeric releases | [ecb_fx](src/worldreset/adapters/ecb_fx/README.md) |
| `ecb-spf` | numeric releases | [ecb_spf](src/worldreset/adapters/ecb_spf/README.md) |
| `eia-crude-prices` | numeric releases | [eia_crude_prices](src/worldreset/adapters/eia_crude_prices/README.md) |
| `eia-electricity-930-daily` | numeric releases | [eia_electricity_930_daily](src/worldreset/adapters/eia_electricity_930_daily/README.md) |
| `eia-electricity-epm` | numeric releases | [eia_electricity_epm](src/worldreset/adapters/eia_electricity_epm/README.md) |
| `eia-gasoline` | numeric releases | [eia_gasoline](src/worldreset/adapters/eia_gasoline/README.md) |
| `eia-steo` | numeric releases | [eia_steo](src/worldreset/adapters/eia_steo/README.md) |
| `eia-wpsr` | numeric releases | [eia_wpsr](src/worldreset/adapters/eia_wpsr/README.md) |
| `eurostat-gdp` | numeric releases | [eurostat_gdp](src/worldreset/adapters/eurostat_gdp/README.md) |
| `eurostat-releases` | text documents | [eurostat_releases](src/worldreset/adapters/eurostat_releases/README.md) |
| `netflix-top10` | event / record tables | [netflix_top10](src/worldreset/adapters/netflix_top10/README.md) |
| `rotten-tomatoes-scores` | web page snapshots | [rotten_tomatoes_scores](src/worldreset/adapters/rotten_tomatoes_scores/README.md) |
| `rtdsm` | numeric releases | [rtdsm](src/worldreset/adapters/rtdsm/README.md) |
| `sec-ftd-closes` | market prices | [sec_ftd_closes](src/worldreset/adapters/sec_ftd_closes/README.md) |
| `spf` | numeric releases | [spf](src/worldreset/adapters/spf/README.md) |
| `spotify-charts-daily` | event / record tables | [spotify_charts_daily](src/worldreset/adapters/spotify_charts_daily/README.md) |
| `spotify-charts-weekly` | event / record tables | [spotify_charts_weekly](src/worldreset/adapters/spotify_charts_weekly/README.md) |
| `treasury-rates` | numeric releases | [treasury_rates](src/worldreset/adapters/treasury_rates/README.md) |
| `tsa-throughput` | numeric releases | [tsa_throughput](src/worldreset/adapters/tsa_throughput/README.md) |
| `who-don` | event / record tables | [who_don](src/worldreset/adapters/who_don/README.md) |

Which Sources to build, who builds each and its Status are in the
[Sources tab](https://docs.google.com/spreadsheets/d/1zPwYnjgffily-Ia6JLvOyrjvhm0O6R2zX9WHuZZIUy8/edit#gid=1749661697);
how to claim a row, split it into Sources, get it reviewed and when it counts as Published are in
the [capstone guide, tab Data sources](https://docs.google.com/document/d/19Hm9989g9bUl91c6oSDK2abjg87IDqBh8Izwe4ZJ0sI/edit).
This README covers the code. The Status values map to it as follows:

| Status | In the repository |
|---|---|
| Scaffolded | your split plan is agreed and `scripts/new-source.py` has created each package |
| Adapter written | steps 1–3 below: the Adapter turns your sample into Records |
| Contract tests pass | steps 4–7: `uv run pytest -q` passes, every test of the repository |
| Published | after the merge: the full 2017-01..2026-08 backfill, run with your `acquire.py` on the server, is published and your historical query works there |

### Adding a Source

Use the Sources tab's id: the row's id when the row is one Source, `<row id>-<product>` for each
Source of a row you split. `--archetype` is the row's "Data type":

| Data type | `--archetype` |
|---|---|
| Text documents | `text_documents` |
| Numeric releases (revised over time) | `numeric_releases` |
| Event / record tables | `event_tables` |
| Market prices | `market_prices` |
| Prediction-market prices | `prediction_market_prices` |
| Web page snapshots | `web_page_snapshots` |
| PDF / spreadsheet releases | `pdf_spreadsheet_releases` |
| Weather & geo data | `weather_geo_data` |

```bash
uv run python scripts/new-source.py treasury-rates --name "Treasury daily par yield curve" \
    --archetype numeric_releases
```

This creates the package (`__init__.py`, `adapter.py`, `acquire.py`, `README.md`) and
`tests/adapters/test_treasury_rates.py`. The registry discovers the package by itself; no shared
file changes. For complete SPEC declarations of other data forms (a vintaged table, a filing with
amendments, an advisory with images, price bars, a snapshot table with deletions, statements with
their numbers as a table), see the test-only Sources under `tests/fixture_sources/`; they show
structure only, and the rules to follow are those of your row. Then:

1. Write the failing test first: synthetic Raw captures in, Records with exact `available_at` out,
   including a revision, a missing file and a day or time-zone boundary. Its `write_sample(raw_root)`
   writes a small sample and returns the selection; `tests/adapters/test_registry.py` runs the
   Adapter over it and checks the Adapter-run Manifest. Its `sample_records` return one Record of
   each payload kind, which the registry test checks against the Source's payload shape.
2. Implement `adapter.py` until the test passes. Build the run with `RunRecorder`
   (`src/worldreset/adapters/run_recorder.py`): it lists the checksum of every Raw capture loaded
   through it, counts Records and Gaps, applies the conflicting-duplicate rule and writes the
   Adapter-run Manifest. Emit explicit Gaps; never fill or backdate. Keep every Vintage: a
   revision is a new Record with its own `available_at`, never an overwrite of the first print.
   A Source read only as whole snapshots of a table (a leaderboard each week, a registry dump
   each month) compares consecutive snapshots with `src/worldreset/adapters/snapshot_rows.py`:
   a row that is new or changed is a new version, and a row that is gone is a tombstone that
   hides it from that snapshot's time on. A search then shows the table as of the latest
   snapshot visible, and `until` shows an earlier day's table. Store the snapshot a value comes
   from as `since` (see `snapshot_rows.py`). `tests/fixture_sources/fixture_snapshot_table/` is a
   complete example with an Adapter and a sample.
3. Implement `acquire.py`: `acquire(raw_root, selection)` captures exactly what the selection
   names, for any time range, and writes the `selection.json` the Adapter reads; `SAMPLE` is the
   selection of your small sample. The same code later runs the full 2017-01..2026-08 backfill
   with a wider selection (`--selection`), so put the time range in the selection rather than in
   the code. Capture the sample straight into `samples/` and run the Adapter on it:

   ```bash
   uv run python scripts/acquire-samples.py --source treasury-rates --raw-root samples
   uv run python scripts/run-adapter.py --source treasury-rates --raw-root samples/treasury-rates
   ```

   Keep the sample small (the whole of `samples/` is 1.6 MB today), and make it show what your
   rules handle: a revision, a day boundary, a Gap.

   A Source that reads the Wayback Machine's copies uses `src/worldreset/adapters/wayback.py`:
   save the listing of each URL's captures (`capture_listing`), pick from its rows in code
   (`first_of_each_content`, `last_of_each_day`), and capture each pick with `capture_copy`,
   passing the row's digest and a completeness check. Never type a capture time by hand, and
   never date a copy by the time you asked for: the Archive answers some requests with a later
   capture, so the Adapter dates a copy by `copy_time` of its capture's `url` and reads it with
   `read_copy`.
4. Add the sample to the mini world. `tests/integration/test_mini_world.py` fails for every
   Source until all of these are in place: one `Example` in `EXAMPLES` of
   `scripts/build-mini-world.py` (a query, an As-of time shortly after a Record became visible,
   that Record's id and its `available_at`); the Source's Records, Gaps and first and last
   `available_at` in `EXPECTED` of that test; and its row in [samples/README.md](samples/README.md).
   The example is the historical query your PR shows and that must work after the backfill.
5. Fill in `SPEC` in `__init__.py`: the filters (catalog `fields`), form and version policy
   agents see, `title`, and `shape`, the payload shape: which shared handler reads the payload
   as text (`html`, `wikitext`, `text`, `section`, or `values` for a table-form Source) and
   which fields it reads (body, public URL, the document's own title, a native table). The form
   follows the row's "Index & retrieval": `"documents"` for "Keyword (BM25)"; `"table"` when it
   names a table or price lookup, with or without keyword search (a table-form Source's rows are
   searched by keyword when the Source is named). A Source that publishes documents and the
   numbers in them together (a statement and its rate decision, a release and its series values)
   stays `"documents"` and lists the payload kinds of its rows in `table_kinds`, with a `table`
   for them, and in `table_link` the filter field a document and its rows share (a meeting date,
   a release id): default search finds the documents, each document says how many rows it has
   and the search that lists them, and a search naming the Source with the filter `payload_kind`
   set to a row kind lists the rows (`tests/fixture_sources/fixture_statement_rates/` is a
   complete example). Nothing reads a payload key the shape does not name, and
   `tests/adapters/test_registry.py` checks your `sample_records` against it. The fields are
   documented in `src/worldreset/adapters/spec.py`. Store each filter's values in the type it
   declares (an `integer` as 101, never "101"): any other type matches no filter once served, so
   the registry test checks your `sample_records` for it and publication refuses it.
   Declare `vertical`, the kind of evidence your Records are: `news`, `reference`,
   `discussion`, `documents` (filings, statements, decisions), `statistics` (measured values),
   `records` (event rows: results, approvals, chart weeks), `markets` (asset prices as traded)
   or `forecasts` (prediction markets, surveys, projections). The scaffold writes the usual one
   for your archetype; check it against what your Records are. A Source of two kinds declares
   the vertical of the kind that must stay when the other is hidden (a service that hides a
   Source's own vertical serves none of it) and moves the other with `vertical_of`,
   `{"<payload_kind>": "<vertical>"}`: a statement's rate rows in `statistics`
   (`ecb-decisions`), an outlook's projections or a survey's forecasts in `forecasts`
   (`eia-steo`, `spf`). A table adds `naming`: `key`, the filter fields whose values pick one
   measure, event subject or question (`payload_kind` first in a Source of two kinds), and
   `label`, a template over the row's fields holding the words a person would search for, e.g.
   `{"key": ["currency"], "label": "ECB euro reference rate, {currency} per EUR"}`. Leave it out
   when no set of fields picks one measure across your tables (`eia-electricity-epm`).
6. Write the Source card. Its Available-at section must cite public evidence for the rule; its
   License and use section names the `license_tag`, links the provider's terms and says what we
   may do with the data internally and what binds that use. Add the Source's row to
   [DATA-LICENSES.md](DATA-LICENSES.md). The registry test fails while the card still holds a
   placeholder sentence of the scaffold, or while the card or DATA-LICENSES.md does not name a
   license tag the Source's Records carry.
7. Run every test (`uv run pytest -q`) and the end-to-end check: build the mini world, which
   publishes every sample into a new local store and runs each example search at its As-of
   time and one microsecond before its Record opens.

   ```bash
   uv run python scripts/build-mini-world.py --data-root /tmp/mini-world
   ```

   For revised data, also search the store at a past As-of time with `versions: "all"` and
   check that the first print and a later Vintage each open at their own time.

`scripts/publish-source.py` publishes one Adapter run into a store: the first run `fresh`, later
runs `merge` onto the published Source version. It reads the selection as `run-adapter.py` does,
carries every other published Source forward, copies the bytes of image Records, and builds the
indexes before the head moves. If anything fails, the head stays where it was; if another
publication moved the head meanwhile, run it again. From Python, call
`worldreset.publication.publish`.

```bash
uv run python scripts/publish-source.py --source treasury-rates --raw-root data/raw/treasury-rates \
    --data-root /path/to/store --run-id treasury-rates-2026-10-11 --mode fresh
```

### Retrievers

Ranking is separate from visibility. The service computes each Source's eligible Records first;
the Retriever the Source names in `SPEC.retriever` ranks only inside them. A new Source keeps the
default, `exact-bm25`, and Sources sharing a Retriever are ranked together; a search over Sources
with different Retrievers merges their lists by reciprocal rank fusion. Each search's Receipt
names the Retrievers and any override in effect. When a Retriever cannot run (for news: the
embedding server is down, or a visible month has no vectors), the search fails with
`retriever_unavailable`; it never falls back silently. Operational tooling (dense vectors for a
whole store, the full news archive, evaluating a Retriever) is kept by the maintainers.

## Questions

A question set is a JSON-lines file, one Question per line, in the format of
`src/worldreset/questions/model.py`: the Question type (judgmental or quant; QA is on hold), domain
and class, title and resolution rule, opening time, Prediction times, scheduled resolution, the
answer a Forecast gives (`binary`, `options`, `brackets` or, for quant, `quantiles` with one target
per horizon) and the Outcome authority: the Source, the filters that locate its Record, the value
and whether the first print or the latest version settles it. `tests/questions/examples.jsonl`
holds worked examples. Check a file before handing it over:

```bash
uv run python scripts/check-questions.py questions.jsonl --allow-unregistered
```

`--allow-unregistered` reports an authority Source that is not registered yet as a warning, while
the Sources are still being built; without it that is an error.

The generation pipeline is `src/question_pipeline/`, a package of its own beside `worldreset`: its
docstring says what is fixed (the format, the checks, the target allocation in `allocation.py`)
and what is to be built, one module per stage. Its dependencies go in the `questions` group
(`uv add --group questions <package>`, then `uv sync --group questions`), so the environment
never depends on them. Working files go under the git-ignored `data/questions/`; an accepted set
and its review results go under [question_sets/](question_sets/README.md).

The provisional Politics QA vertical slice is documented in
[`docs/qa-pipeline-v0.md`](docs/qa-pipeline-v0.md). It generates and reviews pipeline-private QA
candidates without enabling QA in the accepted Question format. See the
[November pilot reproduction instructions](docs/qa-pilot-reproduction.md) for saved-run analysis.

## Agent research Tools

The MCP server exposes three Tools. The launcher binds the As-of time; no Tool lets the model set it.

- `search`: with `query`, the Records visible at the As-of time ranked by each Source's Retriever
  (exact BM25 unless the Source names another); without it, newest first. Optional `source`, `filters` (natural spellings such as `{"capture_day": "2026/8/1"}`,
  lists, `{"from", "to"}` ranges), `since`/`until`, `sort`, `versions`, `limit` and `cursor`.
  Revised Sources show the latest visible version by default, as of `until` when it is given
  (the latest value of an earlier day). Numeric Sources return one compact
  table and are searched only when named.
- `read`: opens a result `ref` as numbered lines with a section map; `<id>#L<n>` opens around a
  line, `<id>#L<a>-L<b>` shows exactly those lines, `find` jumps to text.
- `sources`: each Source's purpose, filters and visible date range.

Results are rendered text. The trusted Receipt, with the Environment identity, travels in
`CallToolResult._meta["org.worldreset/receipt"]`. HTTP equivalents are `POST /v0/sources`,
`/v0/search` and `/v0/read`; raw Record routes `/v0/records/list|get|image` remain for trusted
callers. Every route takes the key in an `X-API-Key` header and a JSON body holding
`context.as_of`, an ISO time with its zone; the research routes add the Tool's arguments
(`research/models.py`) and return the structured results, the rendered `view` and the
`receipt`. The service listens on 127.0.0.1, port `WORLDRESET_PORT` (default 18780):

```bash
curl -s http://127.0.0.1:18780/v0/search -H "X-API-Key: $WORLDRESET_API_KEY" \
    -H "Content-Type: application/json" \
    -d '{"context": {"as_of": "2019-06-16T00:00:00Z"}, "query": "cruise missile",
         "source": "reddit-comment-bundles", "limit": 5}'
```

## Data and licensing

This repository is for internal use; any public release of data is decided separately by the
project owners. Code is Apache-2.0. Data keeps its provider's terms:
[DATA-LICENSES.md](DATA-LICENSES.md) lists, per Source, the license or terms, what we may do with
the data internally (store it, serve it to agents, have closed or local models read it, train and
run RSI on it, share it in the group, and run outside agents on it for scores only) and the
obligations that bind that use (attribution, share-alike, non-commercial use, purpose limits).
Each Source card's "License and use" section has the details. Every Record keeps its provenance
(URL, revision, SHA-256). The Raw-capture samples are in [samples/](samples/README.md); the tests
build their own synthetic Raw captures or read those samples, so they need no download.
