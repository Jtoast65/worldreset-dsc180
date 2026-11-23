"""Billboard Hot 100 and Billboard 200 charts: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import os
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.billboard_charts import acquire as acquisition
from worldreset.adapters.billboard_charts.adapter import BillboardChartsAdapter, posting_day
from worldreset.adapters.capture import record_capture
from worldreset.adapters.registry import load_adapter
from worldreset.core.models import Record

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "billboard-charts"

URL = "https://github.com/utdata/rwd-billboard-data/blob/{commit}/data-scraped/{chart}/{year}/{week}.csv"
HEADER = "chart_week,current_week,title,performer,last_week,peak_pos,wks_on_chart\n"


def _commit(raw_root: Path, chart: str, week: str, commit: str, committed_at: str,
            rows: str, header: str = HEADER, *, complete: bool = True) -> dict[str, str]:
    """Save one made-up chart file as it was at one commit; return its selection entry."""
    if complete:
        dates = {}
        for line in rows.splitlines():
            day, rank, _ = line.split(",", 2)
            dates.setdefault(day, set()).add(int(rank))
        size = 100 if chart == "hot-100" else 200
        extra = ",0" if "weeks_at_no1" in header else ""
        for day, ranks in dates.items():
            rows += "".join(f"{day},{rank},Title {rank},Artist,-,{rank},1{extra}\n"
                            for rank in range(1, size + 1) if rank not in ranks)
    filename = f"{chart}/{week}@{commit}.csv"
    record_capture(raw_root, filename, URL.format(commit=commit, chart=chart, year=week[:4], week=week),
                   (header + rows).encode(), captured_at=datetime(2026, 11, 17, tzinfo=UTC))
    return {"commit": commit, "committed_at": committed_at, "filename": filename}


def write_sample(raw_root: Path) -> dict[str, Any]:
    """One chart week per rule in Xinyue's Billboard feedback."""
    weeks = [
        # 2017 rule: chart_week - 11, read from the combined data-out file (it holds two weeks)
        {"chart": "hot-100", "chart_week": "2017-05-20", "commits": [
            _commit(raw_root, "hot-100", "current", "aaa1111", "2026-11-18T16:17:06Z",
                    "2017-05-13,1,Shape Of You,Ed Sheeran,1,1,16\n"
                    "2017-05-20,1,Shape Of You,Ed Sheeran,1,1,17\n")]},
        # holiday rule: MLK Monday pushes posting to Wednesday
        {"chart": "hot-100", "chart_week": "2024-01-20", "commits": [
            _commit(raw_root, "hot-100", "2024-01-20", "f1bf6cd", "2024-01-17T15:00:00Z",
                    "2024-01-20,1,Lovin On Me,Jack Harlow,1,1,9\n")]},
        # normal week in daylight time, plus NA and 0 in last_week
        {"chart": "hot-100", "chart_week": "2024-03-16", "commits": [
            _commit(raw_root, "hot-100", "2024-03-16", "bbb2222", "2024-03-12T15:00:00Z",
                    "2024-03-16,1,Lovin On Me,Jack Harlow,1,1,17\n"
                    "2024-03-16,2,New Song A,Artist A,NA,2,1\n"
                    "2024-03-16,3,New Song B,Artist B,0,3,1\n"
                    "2024-03-16,4,New Song C,Artist C,-,4,1\n")]},
        # odd week from the calendar file
        {"chart": "hot-100", "chart_week": "2023-08-05", "commits": [
            _commit(raw_root, "hot-100", "2023-08-05", "ccc3333", "2023-08-02T15:00:00Z",
                    "2023-08-05,1,Last Night,Morgan Wallen,1,1,26\n")]},
        # a Billboard fix one day later, then a format-only commit (new column) that changes nothing
        {"chart": "billboard-200", "chart_week": "2023-12-09", "commits": [
            _commit(raw_root, "billboard-200", "2023-12-09", "19017c2", "2023-12-05T15:19:08Z",
                    "2023-12-09,200,72 Seasons,Metallica,150,2,30\n"),
            _commit(raw_root, "billboard-200", "2023-12-09", "a09071d", "2023-12-06T15:19:19Z",
                    "2023-12-09,200,Guts: The Secret Tracks,Olivia Rodrigo,NA,200,1\n"),
            _commit(raw_root, "billboard-200", "2023-12-09", "ddd4444", "2023-12-07T15:00:00Z",
                    "2023-12-09,200,Guts: The Secret Tracks,Olivia Rodrigo,NA,200,1,0\n",
                    header=HEADER.strip() + ",weeks_at_no1\n")]},
        # safety check: Labor Day week whose first commit came on Thursday
        {"chart": "billboard-200", "chart_week": "2025-09-06", "commits": [
            _commit(raw_root, "billboard-200", "2025-09-06", "eee5555", "2025-09-04T14:00:00Z",
                    "2025-09-06,1,Man's Best Friend,Sabrina Carpenter,NA,1,1\n")]},
        # Gaps: a week the re-host lacks, and a file the selection names that was never saved
        {"chart": "hot-100", "chart_week": "2018-01-03", "commits": []},
        {"chart": "hot-100", "chart_week": "2024-02-03", "commits": [
            {"commit": "fff6666", "committed_at": "2024-01-30T15:00:00Z",
             "filename": "hot-100/2024-02-03@fff6666.csv"}]},
    ]
    return {"weeks": weeks}


def _utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def _versions(run: Any, key: str) -> list[Record]:
    return sorted((r for r in run.records if r.logical_key == key), key=lambda r: r.available_at)


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    run = BillboardChartsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    opens = {r.logical_key: r.available_at for r in run.records}

    # One Source: every Record says which chart it is from.
    assert {r.payload["chart"] for r in run.records} == {"hot-100", "billboard-200"}
    # 2017 rule: Tue 2017-05-09, end of day New York (daylight time).
    assert opens["hot-100:2017-05-20:1"] == _utc(2017, 5, 10, 3, 59, 59, 999999)
    # Holiday rule: MLK 2024-01-15, so Wednesday 2024-01-17 (standard time).
    assert opens["hot-100:2024-01-20:1"] == _utc(2024, 1, 18, 4, 59, 59, 999999)
    # Normal week: Tue 2024-03-12 (daylight time began 2024-03-10).
    assert opens["hot-100:2024-03-16:1"] == _utc(2024, 3, 13, 3, 59, 59, 999999)
    # Calendar file: 2023-08-05 posted Wednesday 2023-08-02.
    assert opens["hot-100:2023-08-05:1"] == _utc(2023, 8, 3, 3, 59, 59, 999999)
    # Safety check: the first commit (Thursday) came after the posting day, so use it.
    assert opens["billboard-200:2025-09-06:1"] == _utc(2025, 9, 4, 14, 0)


def test_evidence_matches_where_the_time_came_from(tmp_path: Path) -> None:
    """A posting-day time is `day` evidence from the calendar; a commit time is `exact` evidence
    from the capture. The safety check and every fix change the time, so they change the evidence."""
    run = BillboardChartsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    evidence = {r.record_id: r.availability for r in run.records}
    calendar = evidence["billboard-charts:hot-100:2024-03-16:1:bbb2222"]
    assert (calendar.precision, calendar.basis) == ("day", "source_declared_time")
    assert calendar.source_local_zone == "America/New_York" and "posting_calendar" in calendar.reference
    for record_id, sha in (("billboard-charts:billboard-200:2025-09-06:1:eee5555", "eee5555"),    # safety check
                           ("billboard-charts:billboard-200:2023-12-09:200:a09071d", "a09071d")):  # a fix
        commit = evidence[record_id]
        assert (commit.precision, commit.basis) == ("exact", "exact_payload_capture")
        assert commit.reference.endswith(f"#commit={sha}")


def test_a_fix_is_a_new_version_at_its_commit_time(tmp_path: Path) -> None:
    run = BillboardChartsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    first, fixed = _versions(run, "billboard-200:2023-12-09:200")     # format-only commit adds none
    assert (first.payload["performer"], first.available_at) == ("Metallica", _utc(2023, 12, 6, 4, 59, 59, 999999))
    assert (fixed.payload["title"], fixed.available_at) == ("Guts: The Secret Tracks", _utc(2023, 12, 6, 15, 19, 19))


def test_new_entries_have_an_empty_last_week(tmp_path: Path) -> None:
    run = BillboardChartsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    last_week = {r.logical_key: r.payload["last_week"] for r in run.records}
    assert last_week["hot-100:2024-03-16:1"] == 1
    assert last_week["hot-100:2024-03-16:2"] is None      # NA
    assert last_week["hot-100:2024-03-16:3"] is None      # 0
    assert last_week["hot-100:2024-03-16:4"] is None      # - (how data-scraped marks it)


def test_the_combined_file_gives_only_its_week(tmp_path: Path) -> None:
    run = BillboardChartsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert not any(r.payload["chart_week"] == "2017-05-13" for r in run.records)


def test_missing_weeks_are_gaps(tmp_path: Path) -> None:
    run = BillboardChartsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert sorted(gap.locator for gap in run.gaps) == ["hot-100/2018-01-03", "hot-100/2024-02-03@fff6666.csv"]
    assert not any(r.payload["chart_week"] in ("2018-01-03", "2024-02-03") for r in run.records)


@pytest.mark.parametrize(("chart", "size"), [("hot-100", 100), ("billboard-200", 200)])
def test_redesign_fix_opens_only_after_unreadable_capture(tmp_path: Path, chart: str, size: int) -> None:
    week = "2025-08-02"
    commits = [
        _commit(tmp_path, chart, week, "broken1", "2025-07-29T15:19:54Z",
                f"{week},1,Song,Artist,LW,PEAK,1\n"),
        _commit(tmp_path, chart, week, "e404fda", "2025-08-02T14:19:37Z",
                f"{week},1,Song,Artist,-,1,1\n"),
    ]
    run = BillboardChartsAdapter(tmp_path, {"weeks": [
        {"chart": chart, "chart_week": week, "commits": commits}]}).run(run_id="redesign")
    assert {r.payload["rank"] for r in run.records} == set(range(1, size + 1))
    assert {r.available_at for r in run.records} == {_utc(2025, 8, 2, 14, 19, 37)}
    assert [g.locator for g in run.gaps] == [commits[0]["filename"]]


@pytest.mark.parametrize("ranks", [range(1, 101), [*range(1, 201), 200], range(2, 202)])
def test_short_duplicate_or_out_of_range_chart_does_not_replace_ranks(tmp_path: Path, ranks) -> None:
    week = "2026-09-26"
    rows = "".join(f"{week},{rank},Partial,Artist,-,1,1\n" for rank in ranks)
    commit = _commit(tmp_path, "billboard-200", week, "short01", "2026-09-26T02:00:06Z",
                     rows, complete=False)
    run = BillboardChartsAdapter(tmp_path, {"weeks": [
        {"chart": "billboard-200", "chart_week": week, "commits": [commit]}]}).run(run_id="short")
    assert not run.records
    assert len(run.gaps) == 1 and run.gaps[0].reason.startswith("invalid_chart:")


def test_one_bad_week_in_shared_archive_leaves_neighbor_readable(tmp_path: Path) -> None:
    good, bad = "2017-03-04", "2017-03-11"
    rows = "".join(f"{good},{rank},Song,Artist,-,1,1\n" for rank in range(1, 101))
    commit = _commit(tmp_path, "hot-100", "archive", "abc1234", "2022-07-24T01:46:31Z",
                     rows + f"{bad},1,Song,Artist,LW,PEAK,1\n", complete=False)
    run = BillboardChartsAdapter(tmp_path, {"weeks": [
        {"chart": "hot-100", "chart_week": day, "commits": [commit]} for day in (bad, good)
    ]}).run(run_id="mixed")
    assert len(run.records) == 100 and {r.payload["chart_week"] for r in run.records} == {good}
    assert [gap.time_range for gap in run.gaps] == [(bad, bad)]


def test_acquisition_replays_moves_and_reuses_historical_archive(tmp_path: Path, monkeypatch) -> None:
    """Exercise Git discovery, immutable URLs, the persistent cache and the real adapter together."""
    repo, raw = tmp_path / "upstream", tmp_path / "raw"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setattr(acquisition, "clone", lambda: repo)
    downloads = []

    def download(url: str) -> bytes:
        downloads.append(url)
        sha, path = url.removeprefix(acquisition.RAW.split("{sha}")[0]).split("/", 1)
        return subprocess.check_output(["git", "-C", str(repo), "show", f"{sha}:{path}"])

    monkeypatch.setattr(acquisition, "_download", download)

    def commit(when: str) -> None:
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c",
                        "user.email=test@example.org", "commit", "-qm", "update"],
                       env={**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when},
                       check=True)

    def rows(week: str, artist: str) -> str:
        return "".join(f"{week},{rank},Song,{artist if rank == 22 else 'Artist'},-,1,1\n"
                       for rank in range(1, 101))

    week = "2022-07-09"
    old = repo / f"data-download/hot100-scraped/2022/{week}.csv"
    current = repo / f"data-scraped/hot-100/2022/{week}.csv"
    old.parent.mkdir(parents=True)
    old.write_text(HEADER + rows(week, "Charlie Puth & Jung Kook"))
    commit("2022-07-06T15:16:55Z")
    old.write_text(HEADER + rows(week, "Charlie Puth Featuring Jung Kook"))
    commit("2022-07-07T15:20:43Z")
    current.parent.mkdir(parents=True)
    current.write_bytes(old.read_bytes())
    archive = current.parent.parent / "previous_archive.csv"
    archive.write_text(HEADER + rows("2017-03-04", "A") + rows("2017-03-11", "B"))
    commit("2022-07-24T01:46:31Z")
    old.unlink()
    commit("2022-07-24T02:14:51Z")

    window = {"charts": ["hot-100"], "start_week": "2017-03-04", "end_week": week}
    def replay():
        return BillboardChartsAdapter(raw, acquisition.acquire(raw, window)).run(run_id="test")

    first = replay()
    versions = _versions(first, f"hot-100:{week}:22")
    assert [(r.payload["performer"], r.available_at) for r in versions] == [
        ("Charlie Puth & Jung Kook", _utc(2022, 7, 7, 3, 59, 59, 999999)),
        ("Charlie Puth Featuring Jung Kook", _utc(2022, 7, 7, 15, 20, 43)),
    ]
    assert len(first.records) == 301
    assert len(downloads) == 3  # two weekly versions plus one archive for both old weeks
    assert replay().records == first.records and len(downloads) == 3

    (repo / "data-out").mkdir()
    (repo / "data-out/hot-100-current.csv").write_text(HEADER + rows("2026-11-21", "New"))
    commit("2026-11-17T15:00:00Z")
    assert replay().records == first.records and len(downloads) == 3
    archive.write_text(archive.read_text().replace("Song,B,", "Song,Corrected,"))
    commit("2026-11-18T15:00:00Z")
    revised = replay()
    assert len(downloads) == 4
    assert _versions(revised, "hot-100:2017-03-04:22") == _versions(first, "hot-100:2017-03-04:22")
    assert [r.payload["performer"] for r in _versions(revised, "hot-100:2017-03-11:22")] == [
        "B", "Corrected"]


# Posting days worked out by hand from the rule (Tuesday = chart_week - 4, or - 11 in 2017; a Monday
# holiday, including one observed on a Monday, moves it to Wednesday), not read back from the code.
POSTING_DAYS = [
    ("2024-06-01", "2024-05-29"),   # Memorial Day, Mon 2024-05-27
    ("2024-09-07", "2024-09-04"),   # Labor Day, Mon 2024-09-02
    ("2021-07-10", "2021-07-07"),   # July 4 on a Sunday, observed Mon 2021-07-05
    ("2022-12-31", "2022-12-28"),   # Christmas on a Sunday, observed Mon 2022-12-26
    ("2023-12-30", "2023-12-27"),   # Christmas on a Monday
    ("2024-01-06", "2024-01-03"),   # New Year's Day on a Monday
    ("2024-02-24", "2024-02-21"),   # Presidents' Day, Mon 2024-02-19
    ("2023-06-24", "2023-06-21"),   # Juneteenth counts in 2023 (Mon 2023-06-19)
    ("2022-06-25", "2022-06-21"),   # but not in 2022: a plain Tuesday
    ("2024-10-19", "2024-10-15"),   # Columbus Day changes nothing
    ("2024-11-16", "2024-11-12"),   # Veterans Day changes nothing
    ("2017-06-10", "2017-05-31"),   # 2017: chart_week - 10, Memorial Day Mon 2017-05-29
    ("2017-09-16", "2017-09-06"),   # 2017: Labor Day, Mon 2017-09-04
    ("2017-05-20", "2017-05-09"),   # 2017: a plain Tuesday
    ("2018-01-03", "2017-12-27"),   # the one-off Wednesday chart date, from the calendar file
    ("2018-12-29", "2018-12-26"),   # Christmas on a Tuesday: calendar file, Wednesday to be safe
    ("2023-07-08", "2023-07-05"),   # July 4 on a Tuesday: calendar file
]


@pytest.mark.parametrize(("chart_week", "posted"), POSTING_DAYS)
def test_posting_day_across_years_and_holidays(chart_week: str, posted: str) -> None:
    assert posting_day(date.fromisoformat(chart_week)) == date.fromisoformat(posted)


def test_every_week_in_the_real_sample_has_all_its_ranks() -> None:
    """The sample in samples/ holds real files: a Hot 100 has ranks 1-100 and a Billboard 200 1-200,
    each with a title and performer, and a fix only ever replaces a rank, never adds or drops one."""
    run = load_adapter("billboard-charts", SAMPLES).run(run_id="sample")
    assert run.records and not run.gaps
    ranks: dict[tuple[str, str], set[int]] = {}
    for record in run.records:
        payload = record.payload
        ranks.setdefault((payload["chart"], payload["chart_week"]), set()).add(payload["rank"])
        assert payload["title"] and payload["performer"]
    assert set(ranks) == {("billboard-200", "2023-12-09"), ("hot-100", "2024-01-20")}
    assert ranks[("billboard-200", "2023-12-09")] == set(range(1, 201))
    assert ranks[("hot-100", "2024-01-20")] == set(range(1, 101))


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, which should hold one of each payload kind:
    tests/adapters/test_registry.py checks that they read as SPEC.shape declares and that each
    filter field holds the type its catalog entry declares."""
    return list(BillboardChartsAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
