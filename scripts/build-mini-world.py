"""Build the mini world: publish the real sample of every Source under samples/ and search it.

    uv run python scripts/build-mini-world.py --data-root /tmp/mini-world

Each Source's Adapter runs over ``samples/<source-id>/`` and its ``selection.json``, as
``scripts/run-adapter.py`` runs it, and the runs are published together, each ``fresh``,
through ``worldreset.publication``: one Environment version holding every Source. No download,
no embedding server: every Source is served with exact BM25. A Source whose SPEC names another
Retriever (news names ``news-hybrid``) is served with ``exact-bm25`` unless the retrieval
settings name a Retriever for it (``WORLDRESET_RETRIEVERS`` or ``--retriever SOURCE=NAME``;
``--embedder`` and ``--embedding-model`` replace ``WORLDRESET_EMBEDDER`` and
``WORLDRESET_EMBEDDING_MODEL`` for the run).

It prints each Source's Records and Gaps, then one example search per Source (``EXAMPLES``) at
an As-of time when the Record it expects is visible, with the top results, and the same search
one microsecond before that Record's Available-at, which does not find it. Last, it prints how
to serve the store with the same retrieval settings.

Re-running it on a store it built publishes the samples again: every month segment and index is
reused, and the head moves to a new Environment version with the same content. A store whose
head publishes anything else, or a directory holding other files, is refused; build into a new
``--data-root``. ``samples/README.md`` says what each sample holds and where it came from.
"""

from __future__ import annotations

import argparse
import json
import shlex
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset import publication
from worldreset.adapters.registry import run_adapter, specs
from worldreset.core.models import reason_code
from worldreset.research.models import SearchRequest
from worldreset.research.retrieval.settings import RetrievalSettings
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
RUN_PREFIX = "mini-world-"       # every run this script publishes; a re-run checks the head for it
BM25 = "exact-bm25"
TOP = 3
# What a store root may hold (README, "Quick start"); anything else means it is not a store.
STORE_ENTRIES = {"published-head.json", "publish.lock", "environments", "sources", "runs",
                 "indexes", "attachments"}


@dataclass(frozen=True)
class Example:
    """One search over one Source's sample: at ``as_of`` it finds the Record ``expect``, whose
    Available-at is ``opens``, and one microsecond before ``opens`` it does not."""

    source: str
    query: str
    as_of: datetime
    expect: str
    opens: datetime              # the expected Record's Available-at, stated, not read back
    sort: str | None = None      # None: by relevance
    filters: dict[str, Any] | None = None   # e.g. a table kind of a documents-form Source


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


# One search per Source, at an As-of time shortly after the Record it expects became visible.
EXAMPLES = (
    # The December 2025 final printed 1.9% (Eurostat's original of 17 January); the dataset's
    # overwrite to 2.0 opens at the end of 2026-02-06 Luxembourg, so before it 1.9 is the latest.
    Example("eurostat-releases", "HICP All-items euro area 2025-12 FIN", _at("2026-02-07T00:00:00Z"),
            "eurostat-releases:hicp:CP00:EA:2025-12:FIN-corrected-2026-02-06",
            _at("2026-02-06T22:59:59.999999Z"), filters={"payload_kind": "hicp", "geo": "EA", "coicop": "CP00",
                                                          "month": "2025-12"}),
    # The database update of 2025-10-20 revised euro area GDP 2025-Q1; it opens at the end of
    # that day in Luxembourg, after the t+65 vintage of 2025-09-05.
    Example("eurostat-gdp", "euro area real GDP 2025:Q1", _at("2025-10-21T00:00:00Z"),
            "eurostat-gdp:EA:SCA:CLV05_MEUR:B1GQ:2025:Q1:2025-10-20",
            _at("2025-10-20T21:59:59.999999Z")),
    # An article captured on 2 August opens at the end of that UTC day, after those of 1 August.
    Example("forecast-news", "wildfires evacuations", _at("2026-08-03T00:00:00Z"),
            "forecast-news:3394a25f73270de1de24eb9b48816e6b38251a1e17bea71bb44371b68a9a7335",
            _at("2026-08-02T23:59:59.999999Z")),
    # A link post opens at its creation; the same story posted again an hour later is not
    # visible yet at 12:00.
    Example("reddit-submissions", "Russian container ship oil refineries", _at("2026-08-01T12:00:00Z"),
            "reddit-submissions:t3_1vcl6gk:created", _at("2026-08-01T11:43:17Z")),
    # A comment the archive captured 108 days late, edited three minutes after it was posted at
    # 22:37:37, so it is visible from 22:40:40; its thread's comments of that day stay under
    # 16,000 characters, so their bundle closes at the end of the UTC day.
    Example("reddit-comment-bundles", "S-500 B-52 cruise missile", _at("2019-06-16T00:00:00Z"),
            "reddit-comment-bundles:t3_bzah9a:2019-06-15:1", _at("2019-06-15T23:59:59.999999Z")),
    # Treasury's par yields open at 18:00 New York on their rate date.
    Example("treasury-rates", "Treasury 30 Yr par yield 2018-10-01", _at("2018-10-01T22:01:00Z"),
            "treasury-rates:30 Yr:2018-10-01", _at("2018-10-01T22:00:00Z")),
    # ECB reference rates open at 16:00 Frankfurt; a minute before, only the previous day's.
    Example("ecb-fx", "ECB reference rate USD per EUR 2022-03-04", _at("2022-03-04T15:01:00Z"),
            "ecb-fx:USD:2022-03-04", _at("2022-03-04T15:00:00Z")),
    # The later of two SPF rounds: 2024Q4's consensus opens at the end of its results day in
    # Frankfurt (18 October 2024, CEST), so at 22:00 UTC; before it only 2024Q3's view of 2025.
    Example("ecb-spf", "ECB SPF 2024Q4 HICP inflation forecast for 2025", _at("2024-10-18T22:00:00Z"),
            "ecb-spf:2024Q4:HICP:2025", _at("2024-10-18T21:59:59.999999Z")),
    # A scheduled ECB decision opens at 14:15 Frankfurt from 2022-07-21 (13:45 before).
    Example("ecb-decisions", "ECB deposit facility rate decision September 2024",
            _at("2024-09-12T12:16:00Z"), "ecb-decisions:mp240912", _at("2024-09-12T12:15:00Z")),
    # Retail gasoline in the Tuesday 10:00 era, after the Memorial Day week.
    Example("eia-gasoline", "Weekly U.S. Regular Retail Gasoline Prices week of 2025-06-02",
            _at("2025-06-03T14:01:00Z"), "eia-gasoline:EMM_EPMR_PTE_NUS_DPG:2025-06-02",
            _at("2025-06-03T14:00:00Z")),
    # A daily WTI price opens with the first weekly report two or more days later.
    Example("eia-crude-prices", "RWTC Cushing WTI Spot Price 2024-04-05", _at("2024-04-11T04:01:00Z"),
            "eia-crude-prices:RWTC:2024-04-05", _at("2024-04-11T03:59:59.999999Z")),
    # The Wednesday 10:30 issue; before it only the Monday issue's row is visible.
    Example("eia-wpsr", "WPSR table 4 Total Stocks Excluding SPR issue 2025-12-31", _at("2025-12-31T15:31:00Z"),
            "eia-wpsr:table4:Total Stocks (Excluding SPR):2025_12_31", _at("2025-12-31T15:30:00Z")),
    # The January 2025 STEO opens on the release day EIA's page states, at 12:15 New York; its
    # correction notice did not replace the workbook.
    Example("eia-steo", "STEO 2025-01 WTIPUUS West Texas Intermediate Spot Average 2025-06",
            _at("2025-01-14T17:16:00Z"), "eia-steo:WTIPUUS:2025-06:2025-01",
            _at("2025-01-14T17:15:00Z")),
    # A local day of grid demand opens the next day at 10:00 New York (EDT from 2025-03-09).
    Example("eia-electricity-930-daily", "EIA-930 AVA daily demand 2025-03-09", _at("2025-03-10T14:01:00Z"),
            "eia-electricity-930-daily:AVA:2025-03-09", _at("2025-03-10T14:00:00Z")),
    # Billboard fixed the Billboard 200's #200 a day after posting: the fix opens at its re-host
    # commit time; a microsecond before, #200 is still Metallica.
    Example("billboard-charts", "Billboard 200 2023-12-09 #200 Guts: The Secret Tracks Olivia Rodrigo",
            _at("2023-12-06T15:20:00Z"), "billboard-charts:billboard-200:2023-12-09:200:a09071d",
            _at("2023-12-06T15:19:19Z")),
    # ANDA 205885's full approval is dated Friday 2019-03-29; it opens at the end of the 5th business
    # day after, Friday 2019-04-05 New York (daylight time). A microsecond before, its tentative
    # approval of 2017 is the version shown.
    Example("drugs-at-fda-actions", "tadalafil ANDA 205885 ORIG-1 approval", _at("2019-04-06T12:00:00Z"),
            "drugs-at-fda-actions:205885:ORIG:1:20261126193006", _at("2019-04-06T03:59:59.999999Z")),
    # The September 2026 EPM issue, dated by a Wayback copy of the EPM page, opens at the end of
    # 2026-09-24 New York.
    Example("eia-electricity-epm", "EPM Table 5.6.A California Residential July 2026",
            _at("2026-09-25T04:01:00Z"),
            "eia-electricity-epm:5.6.A:California:Residential / July 2026:2026-09",
            _at("2026-09-25T03:59:59.999999Z")),
    # October 2025 CPI was never collected: the first vintage that shows the hole, PCPI25M12,
    # opens at the BLS release of November's CPI, 2025-12-18 08:30 New York.
    Example("rtdsm", "RTDSM PCPI 2025:10 vintage PCPI25M12", _at("2025-12-18T13:31:00Z"),
            "rtdsm:PCPI:2025:10:PCPI25M12", _at("2025-12-18T13:30:00Z")),
    # Bundibugyo DON, stamped 2026-05-16T22:00Z: Geneva midnight of 17 May, the day it was
    # created (09:35 UTC) and first captured, so the Record opens at the end of 17 May.
    Example("who-don", "Bundibugyo virus Congo Uganda", _at("2026-05-18T00:30:00Z"),
            "who-don:2026-DON602:1", _at("2026-05-17T23:59:59.999999Z")),
    # Kaggle's global Top 200 of 2021-12-20 opens at the end of the next UTC day.
    Example("spotify-charts-daily", "All I Want for Christmas Is You global top200 2021-12-20",
            _at("2021-12-22T00:01:00Z"), "spotify-charts-daily:2021-12-20|global|top200|1:1",
            _at("2021-12-21T23:59:59.999999Z")),
    # The 2021-11-10 16:47:54 copy is the first to show the week ending 2021-11-04.
    Example("spotify-charts-weekly", "Easy On Me", _at("2021-11-10T16:47:55Z"),
            "spotify-charts-weekly:2021-11-04|songs|1:1", _at("2021-11-10T16:47:54Z")),
    # SEC re-stamped 201910a on 2020-12-19; its Wayback copy carries the posting's Last-Modified,
    # and the listing captured 2019-10-16 (before it) lacked the file. AAPL's close of 2019-09-30.
    Example("sec-ftd-closes", "AAPL close 2019-09-30", _at("2019-11-05T02:26:00Z"),
            "sec-ftd-closes:037833100:2019-10-01", _at("2019-11-05T02:25:54Z")),
    # The 2025Q1 survey's 2028 real GDP median as the erratum of 2025-05-16 changed it (printed
    # 25291, then 25297.09), open from the end of that day in New York.
    Example("spf", "SPF 2025:Q1 Real GDP (RGDP) 2028", _at("2025-05-17T04:00:00Z"),
            "spf:2025Q1|RGDP|2028:2025-05-16", _at("2025-05-17T03:59:59.999999Z")),
    # TSA did not update over Christmas 2025: 12/23 is on no copy of the main page and opens
    # with the /2025 year page, captured 2026-01-02 17:04:16 UTC.
    Example("tsa-throughput", "2822653", _at("2026-01-02T17:04:17Z"),
            "tsa-throughput:2025-12-23:2026-01-02T17:04:16Z", _at("2026-01-02T17:04:16Z")),
    # Bloodshot, week ending 2021-10-31, was first on the launch-day TSV at 5,590,000 hours.
    # That week opens at the end of 2021-11-16 Pacific. A 2021-12-08 copy revises the hours.
    Example("netflix-top10", "Bloodshot", _at("2021-11-17T08:00:00Z"),
            "netflix-top10:2021-10-31|Films (English)|8|Global:2021-11-16T22:24:32Z",
            _at("2021-11-17T07:59:59.999999Z")),
    # CBO reposted its May 2023 budget file on 2023-10-16 to correct two fund names in
    # Supplemental Table 2: the line called Coronavirus Relief Fund printed 17.598 for 2023 at the
    # report (2023-05-12) and 6.0 from the end of 2023-10-16 in New York.
    Example("cbo-projections-archive-budget", "CBO budget 2023-05 Coronavirus Relief Fund 2023",
            _at("2023-10-17T04:00:00Z"),
            "cbo-projections-archive-budget:2023-05-supplemental-2-other-programs-coronavirus-relief-fund-billions-of-dollar-be6022d7aa:2023-10-16",
            _at("2023-10-17T03:59:59.999999Z"), filters={"vintage": "2023-05", "table": "supplemental 2"}),
    # CBO's January 2020 economic file: its first copy's note of 2020-02-04 names no table, so
    # the whole file opens at the end of that day in New York, a week after the report.
    Example("cbo-projections-archive-economic", "CBO economic 2020-01 Real GDP Percentage change 2021 calendar year",
            _at("2020-02-05T05:00:00Z"),
            "cbo-projections-archive-economic:2020-01-calendar-year-output-real-gdp-percentage-change-annual-rate-2021-4f7cda3d04:2020-02-04",
            _at("2020-02-05T04:59:59.999999Z"), filters={"vintage": "2020-01", "table": "calendar year"}),
    # Oppenheimer's page of 2024-06-03 05:54:31 UTC: Tomatometer 93, verified audience score 91
    # (the page also lists The Batman's 87, which the first reader of this Source took).
    Example("rotten-tomatoes-scores", "Oppenheimer", _at("2024-06-03T06:00:00Z"),
            "rotten-tomatoes-scores:m/oppenheimer_2023:2024-06-03T05:54:31Z",
            _at("2024-06-03T05:54:31Z")),
    # The JOLTS total private job openings level for December 2025 as the release of 2026-02-05 printed it.
    Example("bls-labour-programs-jolts", "JOLTS job openings level Total private seasonally adjusted",
            _at("2026-02-05T15:05:00Z"),
            "bls-labour-programs-jolts:job openings|industry|total private|level|seasonally adjusted:2025-12:2026-02-05:first_print",
            _at("2026-02-05T15:00:00Z"),
            filters={"payload_kind": "release_table", "series": "job openings|industry|total private|level|seasonally adjusted",
                     "period": "2025-12"}),
    # The May 2024 national median annual wage, released 2025-04-02 at 10:00 a.m. Eastern.
    Example("bls-labour-programs-oews", "OEWS All Occupations annual median wage May 2024",
            _at("2025-04-02T14:05:00Z"), "bls-labour-programs-oews:2024:00-0000:A_MEDIAN",
            _at("2025-04-02T14:00:00Z"),
            filters={"payload_kind": "release_table", "occupation_code": "00-0000", "measure": "a_median"}),
)


def mini_world_settings(settings: RetrievalSettings) -> RetrievalSettings:
    """``settings`` with exact BM25 for every Source whose SPEC names another Retriever and
    for which ``settings`` name none: the mini world needs no embedding server."""
    others = [source for source, spec in specs().items()
              if spec.retriever != BM25 and source not in settings.retrievers]
    return settings.serving(others, BM25) if others else settings


def sample_sources(samples: Path) -> list[str]:
    """The registered Sources that have a sample directory, by Source id."""
    return [source for source in specs() if (samples / source / "selection.json").is_file()]


def _mini_world_head(store: RecordStore) -> str | None:
    """The head of a store this script built, None for an empty or new directory; anything else
    raises ``PublicationRefused`` before a run is staged."""
    try:
        head = store.head()
        published = {} if head is None else store.resolve(head).sources
    except (OSError, ValueError, KeyError) as error:
        raise publication.PublicationRefused(f"the store at {store.root} cannot be read ({error})") from error
    foreign = sorted(source for source, ref in published.items()
                     if not ref.adapter_run_id.startswith(RUN_PREFIX))
    if foreign:
        raise publication.PublicationRefused(
            f"{store.root} already publishes {', '.join(foreign)} from runs this script did not make; "
            "build the mini world into a new --data-root (scripts/publish-source.py --mode merge "
            "adds one Source's sample to an existing store)")
    others = sorted(path.name for path in store.root.iterdir()) if store.root.is_dir() else []
    others = [name for name in others if name not in STORE_ENTRIES and not name.startswith(".")]
    if head is None and others:
        raise publication.PublicationRefused(
            f"{store.root} is not empty and is not a store ({', '.join(others[:3])} ...); "
            "give a new or empty --data-root")
    return head


def build(data_root: Path, settings: RetrievalSettings, samples: Path = SAMPLES
          ) -> tuple[publication.PublicationReport, dict[str, Any]]:
    """Run every sample's Adapter and publish the runs together, each fresh. Returns the
    publication report and the runs by Source id. Raises ``PublicationRefused`` (also for a
    store this script did not build) and ``PublishedHeadMoved`` as ``publication.publish``."""
    store = RecordStore(data_root)
    head = _mini_world_head(store)
    sources = sample_sources(samples)
    if not sources:
        raise publication.PublicationRefused(f"no Source sample under {samples}")
    runs = {source: run_adapter(source, samples / source, run_id=f"{RUN_PREFIX}{source}")
            for source in sources}
    changes = [publication.Change(run, "fresh", samples / source) for source, run in runs.items()]
    # Pinned to the head checked above, so a store that changed meanwhile is not published over.
    report = publication.publish(store, changes, expected_head=head, settings=settings)
    return report, runs


def search_ids(response: dict[str, Any]) -> list[str]:
    """The Record ids of a search response, best first: result cards, or a table's rows."""
    if "results" in response:
        return [item["id"] for item in response["results"]]
    return list(response.get("record_ids", []))


def run_example(service: ResearchService, example: Example, as_of: datetime | None = None,
                limit: int = TOP) -> dict[str, Any]:
    """The example's search at ``as_of`` (default: its own As-of time)."""
    return service.search(SearchRequest(context={"as_of": as_of or example.as_of}, query=example.query,
                                         source=example.source, sort=example.sort, limit=limit,
                                         filters=example.filters))


def _when(instant: datetime) -> str:
    return instant.isoformat().replace("+00:00", "Z")


def _row(response: dict[str, Any], index: int) -> str:
    """One table row's scalar values as ``column=value`` pairs (a list such as a probability
    distribution is left out; ``read`` shows it)."""
    pairs = zip(response["columns"], response["rows"][index], strict=True)
    return ", ".join(f"{column}={value}" for column, value in pairs
                     if not isinstance(value, (list, dict)))[:100]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-root", type=Path, required=True, help="the store to build (new, or built by this script)")
    parser.add_argument("--samples", type=Path, default=SAMPLES, help="default: the repository's samples/")
    RetrievalSettings.add_arguments(parser, retrievers=True)
    args = parser.parse_args()
    # Read the retrieval settings first, so a malformed variable fails before an Adapter runs.
    try:
        settings = mini_world_settings(RetrievalSettings.from_arguments(args))
    except ValueError as error:
        raise SystemExit(str(error)) from None
    try:
        report, runs = build(args.data_root, settings, args.samples)
    except (publication.PublicationRefused, publication.PublishedHeadMoved) as error:
        raise SystemExit(str(error)) from None
    except ValueError as error:
        # A sample an Adapter rejects, or an index build that cannot run (news-hybrid without
        # an Embedder): the head did not move.
        raise SystemExit(f"nothing was published: {error}") from None

    new = sum(len(source.segments_new) for source in report.sources.values())
    kept = sum(len(source.segments_kept) for source in report.sources.values())
    indexes = [item for key, item in report.indexes.items() if key != "retrievers"]
    print(f"Published {len(report.sources)} Sources into {args.data_root} as Environment version "
          f"{report.environment_version}: month segments {new} new, {kept} kept; base indexes "
          f"{sum(item['built'] for item in indexes)} built, {sum(item['reused'] for item in indexes)} reused")
    overrides = dict(settings.retrievers)
    print(f"Retriever overrides: {json.dumps(overrides) if overrides else 'none'}")
    missing = sorted(set(specs()) - set(runs))
    if missing:
        print(f"Registered Sources without a sample under {args.samples}: {', '.join(missing)}")
    print()
    print(f"{'Source':<24}{'Records':>8}{'Gaps':>6}  Available-at of the first and last Record; Gaps by reason")
    for source, run in runs.items():
        times = sorted(record.available_at for record in run.records)
        span = f"{_when(times[0])} .. {_when(times[-1])}" if times else "no Records"
        gaps = Counter(reason_code(gap.reason) for gap in run.gaps)
        print(f"{source:<24}{len(run.records):>8}{len(run.gaps):>6}  {span}"
              + "".join(f"; {reason} x{count}" for reason, count in sorted(gaps.items())))
    print(f"{'total':<24}{sum(len(run.records) for run in runs.values()):>8}"
          f"{sum(len(run.gaps) for run in runs.values()):>6}")

    service = ResearchService(RecordStore(args.data_root), settings=settings)
    store = service.store
    for example in EXAMPLES:
        if example.source not in runs:
            continue
        response = run_example(service, example)
        print(f"\n[{example.source}] search {example.query!r} as of {_when(example.as_of)}: "
              f"{response['total']} match(es), top {min(TOP, len(search_ids(response)))}")
        for rank, record_id in enumerate(search_ids(response), 1):
            mark = "  <- expected" if record_id == example.expect else ""
            if "results" in response:
                item = response["results"][rank - 1]
                print(f"  {rank}. {item['title'][:90]}\n     {record_id}, visible "
                      f"{_when(datetime.fromisoformat(item['date']))}{mark}")
            else:
                print(f"  {rank}. {_row(response, rank - 1)}\n     {record_id}{mark}")
        expected = store.get(record_id=example.expect, as_of=example.as_of)
        if expected is None:
            print(f"  expected Record {example.expect} is not visible at this As-of time")
            continue
        if expected.available_at != example.opens:
            print(f"  its Available-at is {_when(expected.available_at)}, not {_when(example.opens)} "
                  "as the example states")
        before = expected.available_at - timedelta(microseconds=1)
        earlier = run_example(service, example, before, limit=50)
        found = example.expect in search_ids(earlier) or store.get(record_id=example.expect, as_of=before)
        print(f"  as of {_when(before)}, 1 µs before it is visible: {earlier['total']} match(es), "
              f"{'still finds it: time gate broken' if found else 'not found'}")

    variables = {"WORLDRESET_DATA_ROOT": str(args.data_root.resolve()), "WORLDRESET_API_KEY": "dev-key"}
    if overrides:
        variables["WORLDRESET_RETRIEVERS"] = json.dumps(overrides)
    if settings.embedder:
        variables["WORLDRESET_EMBEDDER"] = settings.embedder
    if settings.embedding_model:
        variables["WORLDRESET_EMBEDDING_MODEL"] = settings.embedding_model
    print("\nServe it with the same retrieval settings:\n  export "
          + " ".join(f"{name}={shlex.quote(value)}" for name, value in variables.items())
          + "\n  uv run python -m worldreset.api")


if __name__ == "__main__":
    main()
