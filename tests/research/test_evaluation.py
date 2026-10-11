"""Retrieval evaluation: metrics, qrels, the three runners, the gates and the labelling task.

The metrics are checked against values computed by hand. The runners run on a
small synthetic news store published twice: "now" holds the Records up to the As-of time
(January to March 2026), "future" adds Records after it, later in March and in April. Its
vector segments are built with the fake Embedder. ``fixtures/tiny-qrels.jsonl`` judges
Records of this store.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research.evaluation import gates, labelling, metrics, qrels, report, runners
from worldreset.research.evaluation.harness import evaluate
from worldreset.research.retrieval import (
    RETRIEVERS,
    Candidate,
    ExactBM25,
    RetrievalSettings,
    prepare_environment,
)
from worldreset.storage.record_store import RecordStore

FIXTURE = Path(__file__).parent / "fixtures" / "tiny-qrels.jsonl"
AS_OF = datetime(2026, 3, 20, 12, tzinfo=UTC)
NEWS = {"forecast-news": "news-hybrid"}
FAKE = RetrievalSettings(embedder="fake")      # what the runners serve each Retriever on top of
TOPICS = {"zanzibar": "Zanzibar Ferry", "orinoco": "Orinoco Bridge", "kestrel": "Kestrel Airlines",
          "tamarind": "Tamarind Bank"}
EVENTS = ["strike talks resume", "inspection report published", "fares and schedules change", "safety review",
          "board meeting", "court ruling"]


# --- the synthetic store ----------------------------------------------------------------------

def article(key: str, when: datetime, title: str, text: str) -> Record:
    return Record(f"forecast-news:{key}", "forecast-news", "dated_document_stream", key, "source-row", None, when,
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                  {"title": title, "text": text, "publisher": "example.test", "url": f"https://example.test/{key}"},
                  {}, "fixture")


def now_records() -> list[Record]:
    """Six articles per topic, 3 January to 12 March 2026; the last of each also mentions the next topic."""
    names = list(TOPICS.values())
    out = []
    for t, (key, name) in enumerate(TOPICS.items()):
        for i, event in enumerate(EVENTS):
            text = (f"{name} {event}. Officials said the {name.split()[1].lower()} would be reviewed again. "
                    "Workers and passengers met on Tuesday to discuss the week ahead.")
            if i == 5:
                text += f" Analysts compared the case with {names[(t + 1) % len(names)]}."
            out.append(article(f"{key}-{i}", datetime(2026, 1, 3, 9, tzinfo=UTC) + timedelta(days=13 * i + t),
                               f"{name} {event}", text))
    return out


def later_records() -> list[Record]:
    """Records after the As-of time about the same topics: in March (the As-of month) and in April."""
    return [article(f"{key}-later-{j}", AS_OF + timedelta(days=5 + 11 * j, hours=t),
                    f"{name} strike talks court ruling inspection", f"{name} news after the As-of time, part {j}.")
            for t, (key, name) in enumerate(TOPICS.items()) for j in range(2)]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """(store root, "now" Environment version, "future" Environment version = the Published head)."""
    root = tmp_path_factory.mktemp("evaluation-store")
    store = RecordStore(root)
    building = RetrievalSettings(retrievers=NEWS, embedder="fake")
    now_ref = store.stage(AdapterRun("now", "forecast-news", {}, tuple(now_records())))
    now = store.publish({"forecast-news": now_ref})
    prepare_environment(store, now, building)
    future_ref = store.stage(AdapterRun("later", "forecast-news", {}, tuple(later_records())),
                             base_source_version=now_ref)
    future = store.publish({"forecast-news": future_ref})
    prepare_environment(store, future, building)
    return root, now.environment_version, future.environment_version


# --- metrics ----------------------------------------------------------------------------------

def test_ndcg_by_hand() -> None:
    grades = {"a": 2, "b": 1, "c": 2}
    # DCG of [a, x, b] = 2/log2(2) + 0/log2(3) + 1/log2(4) = 2.5; the ideal [a, c, b] gives
    # 2 + 2/log2(3) + 0.5 = 3.76186, so nDCG = 0.66456.
    assert metrics.ndcg_at(["a", "x", "b"], grades) == pytest.approx(2.5 / (2 + 2 / math.log2(3) + 0.5))
    assert metrics.ndcg_at(["a", "x", "b"], grades) == pytest.approx(0.6645649565734895)
    # [b, a] with a:3, b:1: (1 + 3/log2(3)) / (3 + 1/log2(3)) = 0.79671.
    assert metrics.ndcg_at(["b", "a"], {"a": 3, "b": 1}) == pytest.approx(0.7967075809905066)
    assert metrics.ndcg_at(["a", "c", "b", "x"], grades) == pytest.approx(1.0)
    # Only the first k count: a relevant Record at rank 11 gains nothing at k = 10.
    assert metrics.ndcg_at([f"x{i}" for i in range(10)] + ["a"], grades) == 0.0
    assert metrics.ndcg_at([], grades) == 0.0
    with pytest.raises(ValueError):
        metrics.ndcg_at(["a"], {})


def test_recall_judged_and_percentiles_by_hand() -> None:
    ranked = ["a"] + [f"x{i}" for i in range(48)] + ["c", "d"]            # c is 50th, d 51st
    assert metrics.recall_at(ranked, {"a": 2, "b": 1, "c": 1, "d": 1}) == 0.5
    assert metrics.recall_at(ranked, {"d": 1}) == 0.0
    assert metrics.judged_at(["a", "x", "b", "y"], {"a", "b", "z"}, k=10) == 0.5
    assert metrics.judged_at([], {"a"}) is None
    assert metrics.mean([1.0, None, 0.0]) == 0.5 and metrics.mean([None]) is None
    # Linear interpolation: the 95th of [10, 20, 30, 40] sits 0.85 of the way from 30 to 40.
    assert metrics.percentile([40, 10, 30, 20], 50) == 25.0
    assert metrics.percentile([40, 10, 30, 20], 95) == pytest.approx(38.5)
    assert metrics.percentile(list(range(1, 21)), 95) == pytest.approx(19.05)
    assert metrics.percentile([7.0], 95) == 7.0
    values = list(np.random.default_rng(3).random(37))
    assert metrics.percentile(values, 95) == pytest.approx(float(np.percentile(values, 95)))


# --- qrels ------------------------------------------------------------------------------------

def test_the_fixture_qrels_load() -> None:
    entries = qrels.load(FIXTURE)
    assert [entry.id for entry in entries] == ["q1", "q2", "q3"]
    first = entries[0]
    assert first.as_of == AS_OF and first.source == "forecast-news"
    assert first.relevant == {"forecast-news:zanzibar-0": 2, "forecast-news:zanzibar-3": 1}
    assert first.judged == {"forecast-news:zanzibar-0", "forecast-news:zanzibar-3", "forecast-news:orinoco-0"}
    assert qrels.methods(entries) == ["synthetic"]


def test_qrels_round_trip(tmp_path) -> None:
    entries = qrels.load(FIXTURE)
    qrels.dump(entries, tmp_path / "copy.jsonl")
    assert qrels.load(tmp_path / "copy.jsonl") == entries


GOOD = {"id": "q", "query": "storm", "as_of": "2026-03-20T12:00:00Z", "source": "forecast-news",
        "relevant": {"forecast-news:a": 1}, "provenance": {"method": "labelled"}}


@pytest.mark.parametrize(("change", "message"), [
    ({"query": None}, "missing query"),
    ({"extra": 1}, "unknown field"),
    ({"query": "  ...  "}, "at least one word"),
    ({"as_of": "2026-03-20T12:00:00"}, "needs a zone"),
    ({"as_of": "March 20"}, "not an ISO time"),
    ({"source": "forecast-newz"}, "unknown Source"),
    ({"relevant": {}}, "at least one Record"),
    ({"relevant": {"forecast-news:a": 0}}, "from 1 up"),
    ({"relevant": {"forecast-news:a": True}}, "from 1 up"),
    ({"relevant": {"forecast-news:a": 1.5}}, "from 1 up"),
    ({"not_relevant": ["forecast-news:a"]}, "both relevant and not relevant"),
    ({"not_relevant": "forecast-news:b"}, "list of Record ids"),
    ({"provenance": {"method": "guessed"}}, "provenance needs a method"),
])
def test_qrels_validation_names_the_problem(change, message) -> None:
    entry = {key: value for key, value in {**GOOD, **change}.items() if value is not None}
    with pytest.raises(qrels.QrelsError, match=message):
        qrels.parse(entry, "line 7")
    assert qrels.parse(GOOD).source == "forecast-news"
    assert qrels.parse({**GOOD, "source": None}).source is None          # every document Source


def test_qrels_file_errors_name_the_line(tmp_path) -> None:
    path = tmp_path / "qrels.jsonl"
    path.write_text(json.dumps(GOOD) + "\n\n" + json.dumps(GOOD) + "\n")
    with pytest.raises(qrels.QrelsError, match="appears twice"):
        qrels.load(path)
    path.write_text(json.dumps(GOOD) + "\n{not json\n")
    with pytest.raises(qrels.QrelsError, match="line 2: not JSON"):
        qrels.load(path)
    path.write_text("\n")
    with pytest.raises(qrels.QrelsError, match="no entries"):
        qrels.load(path)


def test_judged_records_must_be_visible_at_the_as_of_time(world) -> None:
    root, now, future = world
    store = RecordStore(root)
    entries = qrels.load(FIXTURE)
    assert qrels.invisible(store, store.resolve(future), entries) == []
    leaking = qrels.parse({**GOOD, "relevant": {"forecast-news:zanzibar-later-0": 2, "forecast-news:zanzibar-0": 1}})
    problems = qrels.invisible(store, store.resolve(future), [leaking])
    assert len(problems) == 1 and "forecast-news:zanzibar-later-0" in problems[0]
    # In the earlier version the later Record does not exist at all; that is also a problem.
    assert qrels.invisible(store, store.resolve(now), [leaking])


# --- runners ----------------------------------------------------------------------------------

def test_relevance_runner_scores_real_searches(world) -> None:
    root, _, future = world
    entries = qrels.load(FIXTURE)
    result = runners.run_relevance(runners.services(root, ["forecast-news"], FAKE), future, entries,
                                   ["exact-bm25", "news-hybrid"])
    bm25 = result["exact-bm25"]
    assert bm25["ranked_by"] == ["exact-bm25"] and result["news-hybrid"]["ranked_by"] == ["news-hybrid"]
    assert [row["id"] for row in bm25["queries"]] == ["q1", "q2", "q3"]
    # The numbers are the metrics of the search the service returns.
    service = runners.services(root, ["forecast-news"], FAKE)(future, "exact-bm25")
    ranked = runners.ranked_ids(runners.search(service, entries[0]))
    assert bm25["queries"][0]["ndcg@10"] == metrics.ndcg_at(ranked, entries[0].relevant)
    assert bm25["ndcg@10"] == pytest.approx(sum(row["ndcg@10"] for row in bm25["queries"]) / 3)
    assert all(0 < row["ndcg@10"] <= 1 and row["recall@50"] == 1.0 for row in bm25["queries"])


def test_invariance_runner_passes_for_registered_retrievers(world) -> None:
    root, now, future = world
    store = RecordStore(root)
    result = runners.run_invariance(runners.services(root, ["forecast-news"], FAKE), store, future, now,
                                    qrels.load(FIXTURE), ["exact-bm25", "dense-qwen3-8b-1024", "news-hybrid"])
    assert result["problems"] == []
    assert result["corpora"] == [{"source": "forecast-news", "as_of": AS_OF.isoformat(), "visible": 24,
                                  "later": {future: 8, now: 0}}]
    assert {name: entry["identical"] for name, entry in result["retrievers"].items()} == {
        "exact-bm25": 3, "dense-qwen3-8b-1024": 3, "news-hybrid": 3}


class CountsLater:
    """A leaking Retriever: its score counts every Record of the segment, later ones included."""

    name = "counts-later"

    def prepare(self, manifest):
        return {}

    def rank(self, query, scopes):
        found = [Candidate(scope.index, int(o), float(len(scope.index.record_ids)) + 1 / (1 + int(o)))
                 for scope in scopes for o in scope.eligible]
        return sorted(found, key=lambda candidate: (-candidate.score, candidate.record_id))


def test_invariance_runner_catches_a_leak(world) -> None:
    root, now, future = world
    leaky = runners.services(root, ["forecast-news"], RetrievalSettings(),
                             registry={"exact-bm25": lambda store, settings: CountsLater()})
    result = runners.run_invariance(leaky, RecordStore(root), future, now, qrels.load(FIXTURE), ["exact-bm25"])
    entry = result["retrievers"]["exact-bm25"]
    assert entry["identical"] == 0 and "results" in entry["differences"][0]["fields"]
    gate = gates.invariance_gate("exact-bm25", result)
    assert not gate.passed and "0 of 3" in gate.detail


def test_invariance_needs_versions_that_differ_only_after_the_as_of_time(world) -> None:
    root, now, future = world
    store = RecordStore(root)
    same = runners.run_invariance(runners.services(root, ["forecast-news"], FAKE), store, now, now,
                                  qrels.load(FIXTURE), ["exact-bm25"])
    assert same["retrievers"] == {} and "nothing after" in same["problems"][0]
    assert not gates.invariance_gate("exact-bm25", same).passed
    # Searched before every Record of "now", the two versions agree; searched at a time when
    # "future" already shows a later Record, they differ before it: not a test of the future.
    early = qrels.parse({**GOOD, "as_of": "2026-04-30T00:00:00Z", "relevant": {"forecast-news:zanzibar-0": 1}})
    _, problems = runners.compare_corpora(store, future, now, [early])
    assert problems and "differs at or before" in problems[0]


def test_latency_runner_times_each_distinct_query_once(world) -> None:
    root, _, future = world
    entries = qrels.load(FIXTURE)
    twice = [*entries, qrels.parse({**GOOD, "id": "again", "query": entries[0].query,
                                    "relevant": {"forecast-news:zanzibar-0": 1}})]
    result = runners.run_latency(runners.services(root, ["forecast-news"], FAKE), future, twice, ["news-hybrid"])
    timing = result["news-hybrid"]
    assert timing["queries"] == 3 and len(timing["samples_ms"]) == 3
    assert 0 < timing["p50_ms"] <= timing["p95_ms"] <= timing["max_ms"]


# --- gates and the whole evaluation -----------------------------------------------------------

def test_gate_logic() -> None:
    base = {"ndcg@10": 0.5, "recall@50": 0.8}
    assert gates.relevance_gate({"ndcg@10": 0.5, "recall@50": 0.8}, base).passed           # equal is not below
    assert gates.relevance_gate({"ndcg@10": 0.5 - 1e-12, "recall@50": 0.9}, base).passed   # rounding only
    assert not gates.relevance_gate({"ndcg@10": 0.49, "recall@50": 0.9}, base).passed
    assert not gates.relevance_gate({"ndcg@10": 0.7, "recall@50": 0.79}, base).passed
    assert not gates.invariance_gate("x", None).passed
    assert not gates.invariance_gate("x", {"problems": ["same Records"], "retrievers": {}}).passed
    clean = {"problems": [], "other": "v1", "retrievers": {"x": {"queries": 2, "identical": 2, "differences": []}}}
    assert gates.invariance_gate("x", clean).passed
    timing = {"p95_ms": 120.0, "queries": 20}
    assert gates.latency_gate(timing, 120.0).passed and not gates.latency_gate(timing, 119.9).passed
    assert not gates.latency_gate(timing, None).passed                    # no budget: not a pass
    relevance = {"exact-bm25": base, "x": {"ndcg@10": 0.6, "recall@50": 0.8}}
    judged = gates.judge("x", relevance, clean, {"x": timing}, 500.0)
    assert [gate.name for gate in judged] == ["relevance", "invariance", "latency"] and gates.passed(judged)
    assert not gates.passed(gates.judge("x", relevance, None, {"x": timing}, 500.0))
    assert not gates.passed([])


def test_evaluate_runs_everything_and_reports(world, monkeypatch) -> None:
    root, now, future = world
    result = evaluate(root, qrels.load(FIXTURE), ["news-hybrid"], other=now, budget_ms=60_000, settings=FAKE)
    assert result["environment_version"] == future and result["retrievers"] == ["exact-bm25", "news-hybrid"]
    # The report states the settings the services ran with, not what the environment says.
    assert result["settings"] == FAKE.report() and result["settings"]["embedder"] == {
        "setting": "fake", "model": "fake-hashed-words-v1"}
    assert result["custom_retrievers"] == []
    verdict = result["gates"]["news-hybrid"]
    assert [gate["name"] for gate in verdict["gates"]] == ["relevance", "invariance", "latency"]
    assert verdict["gates"][1]["passed"] and verdict["gates"][2]["passed"]
    assert verdict["passed"] == verdict["gates"][0]["passed"]
    text = report.render(result)
    assert "WARNING: synthetic qrels" in text
    assert f"GATES news-hybrid: {'PASS' if verdict['passed'] else 'FAIL'}" in text
    assert json.loads(json.dumps(result)) == result                        # JSON-able as it is
    # Without a second version the invariance gate cannot pass. Without settings, evaluate
    # reads the environment once, as the service does.
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "fake")
    alone = evaluate(root, qrels.load(FIXTURE), ["news-hybrid"], budget_ms=60_000)
    assert alone["invariance"] is None and not alone["gates"]["news-hybrid"]["passed"]
    assert alone["settings"] == RetrievalSettings.from_environment().report()
    assert alone["settings"]["embedder"]["setting"] == "fake" and alone["relevance"]["news-hybrid"]["ranked_by"] == [
        "news-hybrid"]
    with pytest.raises(runners.EvaluationError, match="not visible"):
        evaluate(root, [qrels.parse({**GOOD, "relevant": {"forecast-news:zanzibar-later-1": 1}})], ["news-hybrid"],
                 settings=FAKE)


def test_a_variant_is_evaluated_without_registering_it(world) -> None:
    """A Retriever variant runs through every runner from a registry passed to the harness,
    not from a global name; the report says which Retrievers were not the registered ones."""
    root, now, _ = world
    variants = {**RETRIEVERS, "bm25-top2": lambda store, settings: ExactBM25(store, top_k=2)}
    result = evaluate(root, qrels.load(FIXTURE), ["bm25-top2"], other=now, budget_ms=60_000,
                      settings=FAKE, registry=variants)
    assert "bm25-top2" not in RETRIEVERS and result["custom_retrievers"] == ["bm25-top2"]
    assert result["relevance"]["bm25-top2"]["ranked_by"] == ["bm25-top2"]        # the Receipts name the variant
    assert all(row["returned"] <= 2 for row in result["relevance"]["bm25-top2"]["queries"])
    assert result["invariance"]["retrievers"]["bm25-top2"]["identical"] == 3
    assert "not from RETRIEVERS (a registry passed to the harness): bm25-top2" in report.render(result)


# --- labelling --------------------------------------------------------------------------------

def test_only_questions_open_at_the_as_of_time_are_selected(world) -> None:
    """Asked on or before the As-of day and resolving after it; the boundaries are days (UTC)."""
    root, _, future = world
    day = AS_OF.date().isoformat()
    cases = {"open": ("2026-03-01", "2026-04-01"), "asked-that-day": (day, "2026-04-01"),
             "resolves-that-day": ("2026-03-01", day), "resolved": ("2026-01-01", "2026-02-01"),
             "not-yet-asked": ("2026-03-21", "2026-05-01"), "undated": (None, "2026-04-01")}
    questions = [labelling.Question(qid, f"Will the Zanzibar Ferry and Orinoco Bridge {qid} talks resume?",
                                    opened=opened, resolves=resolves)
                 for qid, (opened, resolves) in cases.items()]
    assert [q.qid for q in questions if labelling.open_at(q, AS_OF)] == ["open", "asked-that-day"]
    store = RecordStore(root)
    manifest = store.resolve(future)
    chosen, counts = labelling.select_questions(questions, store, manifest, "forecast-news", AS_OF, count=6,
                                                min_support=1, max_df_share=1.0)
    assert counts["open_at_as_of"] == 2 and {item.question.qid for item in chosen} <= {"open", "asked-that-day"}
    _, every = labelling.select_questions(questions, store, manifest, "forecast-news", AS_OF, count=6,
                                          min_support=1, max_df_share=1.0, open_only=False)
    assert "open_at_as_of" not in every and every["qualifying"] >= counts["qualifying"]


def test_topic_words_are_the_capitalised_names() -> None:
    assert labelling.topic_words("Will the Strait of Hormuz reopen to Shipping by June 2026, says FIFA?") == [
        "strait", "hormuz", "shipping", "fifa"]
    assert labelling.topic_words("Who will win the 2026 Spanish Super Cup final?") == ["spanish", "super", "cup"]


def small_task() -> dict:
    """A task file of two queries with two candidates each, as ``labelling.task`` writes it."""
    def query(identifier: str, keys: list[str]) -> dict:
        return {"id": identifier, "query": f"{identifier} topic", "question": {"qid": identifier, "title": "t"},
                "candidates": [{"record_id": f"forecast-news:{key}", "ref": f"forecast-news:{key}#L1",
                                "title": key, "date": "2026-03-01T00:00:00+00:00", "snippet": None,
                                "lead": "text", "found_by": {"exact-bm25": rank}}
                               for rank, key in enumerate(keys, 1)]}
    return labelling.task([query("q1", ["a", "b"]), query("q2", ["c", "d"])], as_of=AS_OF, source="forecast-news",
                          environment="v1", pool_retrievers=["exact-bm25"], depth=2, selection={})


def test_labels_are_checked_against_the_task() -> None:
    task = small_task()
    good = [{"id": "q1", "labeller": "model-x", "grades": {"forecast-news:a": 2, "forecast-news:b": 0}},
            {"id": "q2", "grades": {"forecast-news:c": 0, "forecast-news:d": 0}}]
    entries, dropped = labelling.qrels_from_labels(task, good, labeller="fallback", spot_check="checked 4")
    assert dropped == ["q2"] and len(entries) == 1
    entry = entries[0]
    assert (entry.relevant, entry.not_relevant, entry.as_of) == ({"forecast-news:a": 2}, ("forecast-news:b",), AS_OF)
    assert entry.provenance["labeller"] == "model-x" and entry.provenance["spot_check"] == "checked 4"
    assert entry.provenance["question"]["qid"] == "q1" and entry.provenance["environment_version"] == "v1"
    bad = [
        (good[:1], "no labels for 1 queries"),
        (good + good[:1], "labelled twice"),
        ([good[0], {"id": "q3", "grades": {}}], "names no query"),
        ([good[0], {"id": "q2", "grades": {"forecast-news:c": 0}}], "cover exactly"),
        ([good[0], {"id": "q2", "grades": {"forecast-news:c": 1.0, "forecast-news:d": 0}}], "use one of"),
        ([good[0], {"id": "q2", "grades": {"forecast-news:c": 3, "forecast-news:d": 0}}], "use one of"),
        ([good[0], {"id": "q2", "grades": {"forecast-news:c": None, "forecast-news:d": 0}}], "use one of"),
    ]
    for labels, message in bad:
        with pytest.raises(qrels.QrelsError, match=message):
            labelling.qrels_from_labels(task, labels, labeller="fallback")
    with pytest.raises(qrels.QrelsError, match="say who labelled"):
        labelling.qrels_from_labels(task, [{**good[0], "labeller": None},
                                           {"id": "q2", "grades": {"forecast-news:c": 1, "forecast-news:d": 0}}])
    # The spot check draws from each grade in turn, highest first, and is seeded.
    sample = labelling.spot_check(task, good, sample=2, seed=1)
    assert sample.startswith("# Spot check: 2 of 4 labels") and "**2**" in sample and "**0**" in sample
    assert sample == labelling.spot_check(task, good, sample=2, seed=1)
    smoke = labelling.smoke_qrels(task, top=1)
    assert [entry.relevant for entry in smoke] == [{"forecast-news:a": 1}, {"forecast-news:c": 1}]
    assert all(entry.provenance["method"] == "smoke" for entry in smoke)
