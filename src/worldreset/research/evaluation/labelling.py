"""The labelling task: from forecasting Questions to qrels, with an LLM or a person in between.

1. ``select_questions`` picks Questions that are open at the As-of time (``open_at``: asked on or
   before its day and resolving after it), as a forecaster researching them then would meet them,
   and whose topic the store covers at that time. A Question's topic words are the capitalised words of its title, the names of the people,
   organisations, places and events it is about (``topic_words``), that occur in at most
   ``max_df_share`` of the visible Records. It qualifies when its two rarest topic words
   appear together in at least ``min_support`` visible Records. Qualifying Questions are
   taken in a seeded hash order of their ids, skipping one whose two rarest topic words
   repeat a word already taken, so topics vary and a larger ``count`` only adds Questions.
2. ``pool`` collects each query's candidates: the top ``depth`` Records of each pool
   Retriever at the As-of time (exact BM25; add the dense Retriever where vectors exist).
3. ``task`` builds the task file a labeller fills in: instructions, the grade scale, and per
   query the Question, its search text and the candidates with refs, snippets and a lead.
   ``labels_template`` is the file the labeller fills, one JSON line per query.
4. ``qrels_from_labels`` turns filled labels into qrels after checking that every candidate
   has a grade on the scale; a query with no relevant Record is dropped and reported.
   ``spot_check`` draws a seeded sample of labels for a person to confirm, and ``smoke_qrels``
   derives mechanical qrels from the pool ranks, only to prove the pipeline runs.

The search text of a query is the Question's title as written: what an agent researching the
Question would ask. Relevance is topical (see ``GRADES``): the labeller judges whether an
article covers the Question's subject, not whether it holds the answer.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import numpy as np

from worldreset.research import lexical_index as lx
from worldreset.research.base_index import BaseIndexes, VisiblePrefix
from worldreset.research.evaluation.qrels import JudgedQuery, QrelsError, Query, parse
from worldreset.research.evaluation.runners import search
from worldreset.research.projection import project
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import EnvironmentManifest, RecordStore

TASK_KIND = "worldreset-labelling-task"
LEAD_CHARS = 700        # the opening of each candidate's text shown to the labeller
GRADES = {
    2: "Relevant: the article is about the Question's subject (the same people, organisations, places, "
       "event or quantity) and reports facts, statements or analysis about it. It need not contain the "
       "answer, and coverage before or after the Question's dates counts.",
    1: "Partly relevant: the article mentions the Question's subject or a closely related development, "
       "but only in passing or as background to another story.",
    0: "Not relevant: the article is about something else, or shares only words with the Question "
       "(a common name, another event, another country).",
}
INSTRUCTIONS = (
    "You are grading search results for a retrieval evaluation. For each query, read the Question "
    "(title and background) and grade every candidate article on the scale below, judging only the "
    "article text shown (title, snippet and lead). Relevance is topical: would a forecaster researching "
    "this Question want to read this article? Do not use what you may know about how the Question "
    "resolved, and do not grade an article higher for stating the answer. Grade each candidate on its "
    "own, not relative to the others. Write one JSON line per query to the labels file, in the form of "
    'the template: {"id": "<query id>", "labeller": "<model name or person>", "grades": '
    '{"<record_id>": 0, ...}} with a grade for every candidate of the query, and nothing else.'
)
# Words that carry no topic: question words, auxiliaries, fillers common in forecasting
# Questions, month names. Numbers are dropped separately.
STOPWORDS = frozenset({
    "a", "about", "above", "according", "across", "after", "again", "against", "all", "also", "am",
    "among", "an", "and", "another", "any", "are", "as", "at", "be", "became", "become", "becomes",
    "been", "before", "being", "below", "between", "both", "but", "by", "can", "could", "did", "do",
    "does", "during", "each", "either", "end", "ending", "first", "following", "for", "from",
    "further", "had", "has", "have", "having", "he", "her", "his", "how", "if", "in", "into", "is",
    "it", "its", "last", "least", "less", "many", "may", "more", "most", "much", "must", "new", "next",
    "no", "nor", "not", "of", "off", "on", "once", "one", "only", "or", "other", "our", "out", "over",
    "own", "per", "percent", "same", "say", "says", "she", "should", "since", "so", "some", "such",
    "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "to", "total", "under", "until", "up", "upon", "us", "was", "we", "were", "what", "when",
    "where", "whether", "which", "while", "who", "whom", "whose", "why", "will", "with", "within",
    "would", "year", "years",
    "january", "february", "march", "april", "june", "july", "august", "september", "october",
    "november", "december",
})


@dataclass(frozen=True)
class Question:
    """A forecasting Question as it comes from a question file (fields as FutureSim names them)."""

    qid: str
    title: str
    background: str = ""
    criteria: str = ""
    opened: str | None = None        # question_start_date
    resolves: str | None = None      # resolution_date
    origin: str = ""                 # the question file it came from (a file name, not a path)


@dataclass(frozen=True)
class Selected:
    question: Question
    topic: tuple[str, ...]           # topic words, rarest first
    support: int                     # visible Records holding the two rarest together
    frequencies: dict[str, int] = field(default_factory=dict)   # visible Records holding each topic word


def topic_words(text: str) -> list[str]:
    """The words of a title that name its topic, case-folded, in order, each once: those written
    with a capital (people, organisations, places, events: "Luigi Mangione", "Strait of
    Hormuz", "FIFA"), except question and filler words, month names and numbers."""
    return list(dict.fromkeys(word.casefold() for word in re.findall(r"\w+", text)
                              if word[0].isupper() and len(word) >= 3 and word.casefold() not in STOPWORDS))


def open_at(question: Question, as_of: datetime) -> bool:
    """Whether a Question is open at the As-of time: asked on or before the As-of day (UTC) and
    resolving after it. Only an open Question is what an agent researches at that time; one
    already resolved or not yet asked would be judged against coverage of another moment, mostly
    later stories about the same names. A Question without both dates is never open."""
    if not question.opened or not question.resolves:
        return False
    day = as_of.astimezone(UTC).date().isoformat()
    return str(question.opened)[:10] <= day < str(question.resolves)[:10]


def _ordinals(prefix: VisiblePrefix, word: str) -> list[np.ndarray]:
    """Per visible segment, the local ordinals of visible Records containing ``word``."""
    return [part.index.term_postings(word, part.n_visible)[0] for part in prefix.parts]


def select_questions(questions: Sequence[Question], store: RecordStore, manifest: EnvironmentManifest,
                     source: str, as_of: datetime, *, count: int, seed: int = 0, min_support: int = 3,
                     max_df_share: float = 0.05, open_only: bool = True) -> tuple[list[Selected], dict[str, int]]:
    """The first ``count`` qualifying Questions in seeded order, and counts for the report.

    ``open_only`` keeps only Questions open at the As-of time (``open_at``). Turn it off only to
    study coverage of Questions outside the corpus window, never for qrels that grade Retrievers.
    """
    if source not in manifest.sources:
        raise ValueError(f"{source} is not published in Environment version {manifest.environment_version}")
    prefix = BaseIndexes(store).visible(manifest.sources[source], lx.micros(as_of))
    ceiling = max_df_share * prefix.count
    unique: dict[str, Question] = {}
    titles: set[str] = set()
    for question in questions:
        title = " ".join(question.title.casefold().split())
        if question.qid not in unique and title not in titles:
            unique[question.qid] = question
            titles.add(title)
    candidates = [question for question in unique.values() if not open_only or open_at(question, as_of)]
    frequency: dict[str, int] = {}
    qualifying = []
    for question in candidates:
        words = topic_words(question.title)
        for word in words:
            if word not in frequency:
                frequency[word] = sum(len(ordinals) for ordinals in _ordinals(prefix, word))
        present = sorted((word for word in words if 0 < frequency[word] <= ceiling),
                         key=lambda word: (frequency[word], word))
        if len(present) < 2:
            continue
        support = sum(len(np.intersect1d(first, second, assume_unique=True))
                      for first, second in zip(_ordinals(prefix, present[0]), _ordinals(prefix, present[1]),
                                               strict=True))
        if support >= min_support:
            qualifying.append(Selected(question, tuple(present), support,
                                       {word: frequency[word] for word in present}))
    qualifying.sort(key=lambda item: hashlib.sha256(f"{seed}:{item.question.qid}".encode()).hexdigest())
    chosen, taken = [], set()
    for item in qualifying:
        if taken & set(item.topic[:2]):
            continue                         # varied topics: no rare topic word twice
        chosen.append(item)
        taken.update(item.topic[:2])
        if len(chosen) == count:
            break
    counts = {"questions": len(questions), "distinct": len(unique),
              **({"open_at_as_of": len(candidates)} if open_only else {}),
              "qualifying": len(qualifying), "selected": len(chosen), "visible_records": prefix.count}
    return chosen, counts


def pool(services: Mapping[str, ResearchService], store: RecordStore, environment: str, query: Query,
         depth: int) -> list[dict[str, Any]]:
    """Each pool Retriever's top ``depth`` for the query, merged: one candidate per Record, with
    its rank in each list that found it, best rank first. ``services`` maps each pool
    Retriever's name to a service ranking with it (``runners.services``) over ``environment``."""
    candidates: dict[str, dict[str, Any]] = {}
    for name, service in services.items():
        response = search(service, query, limit=depth)
        for rank, card in enumerate(response.get("results", []), 1):
            entry = candidates.setdefault(card["id"], {
                "record_id": card["id"], "ref": card["ref"], "title": card["title"], "date": card["date"],
                "snippet": card.get("snippet"), "found_by": {}})
            entry["found_by"][name] = rank
    ordered = sorted(candidates.values(), key=lambda entry: (min(entry["found_by"].values()), entry["record_id"]))
    for entry in ordered:
        record = store.get(record_id=entry["record_id"], as_of=query.as_of, environment_version=environment)
        if record is None:                           # never: the search just returned it
            raise RuntimeError(f"{entry['record_id']} is not visible at {query.as_of.isoformat()}")
        lead = " ".join(project(record).text.split())
        entry["lead"] = lead[:LEAD_CHARS] + ("…" if len(lead) > LEAD_CHARS else "")
    return ordered


def task(queries: Sequence[dict[str, Any]], *, as_of: datetime, source: str, environment: str,
         pool_retrievers: Sequence[str], depth: int, selection: dict[str, Any]) -> dict[str, Any]:
    """The task file: what a labeller needs, and what ``qrels_from_labels`` needs back.

    Each query is ``{"id", "query", "question": {...}, "candidates": [...]}``.
    """
    return {"kind": TASK_KIND, "version": 1, "instructions": INSTRUCTIONS,
            "grade_scale": {str(grade): text for grade, text in GRADES.items()},
            "as_of": as_of.isoformat(), "source": source, "environment_version": environment,
            "pool": {"retrievers": list(pool_retrievers), "depth": depth}, "selection": selection,
            "queries": list(queries)}


def labels_template(task_file: dict[str, Any]) -> list[dict[str, Any]]:
    """One line per query with a null grade for every candidate, to be filled in."""
    return [{"id": query["id"], "labeller": None,
             "grades": {candidate["record_id"]: None for candidate in query["candidates"]}}
            for query in task_file["queries"]]


def read_labels(text: str) -> list[dict[str, Any]]:
    """Filled labels: JSON lines; blank lines are skipped."""
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip():
            try:
                lines.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise QrelsError(f"labels line {number}: not JSON ({error.msg})") from error
    return lines


def _entry(task_file: dict[str, Any], query: dict[str, Any], relevant: dict[str, int],
           not_relevant: list[str], provenance: dict[str, Any]) -> JudgedQuery:
    """A qrels entry for one task query, checked like any line of a qrels file."""
    return parse({"id": query["id"], "query": query["query"], "as_of": task_file["as_of"],
                  "source": task_file["source"], "relevant": relevant, "not_relevant": not_relevant,
                  "provenance": {**provenance, "pool": task_file["pool"],
                                 "environment_version": task_file["environment_version"],
                                 "question": {key: query["question"].get(key)
                                              for key in ("qid", "origin", "opened", "resolves")}}},
                 f"query {query['id']}")


def _checked(task_file: dict[str, Any], labels: Sequence[dict[str, Any]]
             ) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, int]]]:
    """Each task query with its labels line and grades, after checking that every query has
    exactly one line and every candidate exactly one grade on the scale."""
    queries = {query["id"]: query for query in task_file["queries"]}
    by_id: dict[str, dict[str, Any]] = {}
    for line in labels:
        if not isinstance(line, dict) or line.get("id") not in queries:
            raise QrelsError(f"a labels line names no query of the task: {str(line)[:80]}")
        if line["id"] in by_id:
            raise QrelsError(f"query {line['id']} is labelled twice")
        by_id[line["id"]] = line
    if missing := [identifier for identifier in queries if identifier not in by_id]:
        raise QrelsError(f"no labels for {len(missing)} queries, e.g. {missing[0]}; grade all their "
                         "candidates 0 if none is relevant")
    checked = []
    for identifier, query in queries.items():
        grades = by_id[identifier].get("grades") or {}
        expected = {candidate["record_id"] for candidate in query["candidates"]}
        if not isinstance(grades, dict) or set(grades) != expected:
            absent, extra = sorted(expected - set(grades)), sorted(set(grades) - expected)
            raise QrelsError(f"query {identifier}: grades must cover exactly its candidates "
                             f"(missing {absent[:2]}, not candidates {extra[:2]})")
        for record_id, grade in grades.items():
            if type(grade) is not int or grade not in GRADES:
                raise QrelsError(f"query {identifier}: grade of {record_id} is {grade!r}; "
                                 f"use one of {sorted(GRADES)}")
        checked.append((query, by_id[identifier], grades))
    return checked


def qrels_from_labels(task_file: dict[str, Any], labels: Sequence[dict[str, Any]], *,
                      labeller: str | None = None, spot_check: str | None = None
                      ) -> tuple[list[JudgedQuery], list[str]]:
    """Qrels from a filled labels file, and the ids of queries dropped for having no relevant
    Record. Every query of the task needs a line, and every candidate a grade on the scale."""
    entries, dropped = [], []
    for query, line, grades in _checked(task_file, labels):
        identifier = query["id"]
        who = line.get("labeller") or labeller
        if not who:
            raise QrelsError(f"query {identifier}: say who labelled it (a labeller field, or --labeller)")
        relevant = {record_id: grade for record_id, grade in grades.items() if grade > 0}
        if not relevant:
            dropped.append(identifier)
            continue
        entries.append(_entry(task_file, query, relevant,
                              sorted(record_id for record_id, grade in grades.items() if grade == 0),
                              {"method": "labelled", "labeller": who, "spot_check": spot_check,
                               "grade_scale": "0-2 topical"}))
    return entries, dropped


def smoke_qrels(task_file: dict[str, Any], *, top: int = 3) -> list[JudgedQuery]:
    """Mechanical qrels that prove the pipeline runs: the first pool Retriever's top ``top``
    candidates count as relevant (grade 1), the rest of the pool as judged not relevant.
    Never judged relevance; the provenance and every report say so."""
    first = task_file["pool"]["retrievers"][0]
    entries = []
    for query in task_file["queries"]:
        ranked = sorted((candidate for candidate in query["candidates"] if first in candidate["found_by"]),
                        key=lambda candidate: candidate["found_by"][first])
        relevant = {candidate["record_id"]: 1 for candidate in ranked[:top]}
        if relevant:
            entries.append(_entry(task_file, query, relevant,
                                  sorted(c["record_id"] for c in query["candidates"] if c["record_id"] not in relevant),
                                  {"method": "smoke", "rule": f"top {top} of {first} counted as relevant"}))
    return entries


def spot_check(task_file: dict[str, Any], labels: Sequence[dict[str, Any]], *, sample: int = 30,
               seed: int = 0) -> str:
    """A seeded sample of labels as Markdown for a person to confirm or correct, drawn in turn
    from each grade so relevant labels, which move the metrics most, are well represented."""
    by_grade: dict[int, list[tuple[dict[str, Any], dict[str, Any], int]]] = {}
    for query, _, grades in _checked(task_file, labels):
        candidates = {candidate["record_id"]: candidate for candidate in query["candidates"]}
        for record_id, grade in sorted(grades.items()):
            by_grade.setdefault(grade, []).append((query, candidates[record_id], grade))
    rng = random.Random(seed)
    for items in by_grade.values():
        rng.shuffle(items)
    picked = []
    while len(picked) < sample and any(by_grade.values()):
        for grade in sorted(by_grade, reverse=True):
            if by_grade[grade] and len(picked) < sample:
                picked.append(by_grade[grade].pop())
    total = sum(len(line["grades"]) for line in labels)
    out = [f"# Spot check: {len(picked)} of {total} labels (seed {seed})", "",
           "For each, write agree, or the grade you would give and why. Grades: "
           + " ".join(f"{grade} = {text.split(':')[0]}." for grade, text in GRADES.items()), ""]
    for number, (query, candidate, grade) in enumerate(picked, 1):
        out += [f"## {number}. {query['id']}: {query['question']['title']}", "",
                f"- Candidate: `{candidate['record_id']}` ({candidate['date'][:10]}) {candidate['title']}",
                f"- Snippet: {candidate['snippet'] or '-'}", f"- Lead: {candidate['lead'][:300]}",
                f"- Label: **{grade}**", "- Check: ", ""]
    return "\n".join(out)
