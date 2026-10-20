# Politics QA pipeline v0

Status: **provisional for discussion with Xinyue**. This contract belongs to
`question_pipeline`; it is not an accepted WorldReset Question format.

## Purpose

The pilot generates 20 Politics & elections QA candidates from one evidence bundle, applies
hard temporal and resolution checks, removes duplicates, prepares automated and blinded human
reviews, and selects up to five candidates without lowering the quality threshold.

The design follows the capstone taxonomy: a QA Question asks for a short synthesis over a
6-to-24-month horizon and is judged against independently resolving sub-questions. Question
wording and resolution rules follow the precision, neutrality, authority and edge-case guidance
in the [Metaculus question-writing guide](https://www.metaculus.com/question-writing/). Atomic
sub-questions adapt the decomposition used by
[FActScore](https://aclanthology.org/2023.emnlp-main.741/) and
[SAFE](https://github.com/google-deepmind/long-form-factuality/tree/main/eval/safe), but their
truth comes from WorldReset Outcome authorities rather than live web search.

## Candidate contract

One `qa-candidate-v0` JSON object has the common Question identity, domain, class, title,
background and times, plus:

- `answer`: `{"kind": "synthesis", "max_words": 500}`;
- `evidence`: the Source, Record id, exact `available_at`, and what that Record supports;
- `sub_questions`: three to eight atomic targets with positive weights summing to one;
- one structured answer and Outcome authority per sub-question; and
- no Outcome authority on the parent.

Sub-question answers reuse the existing `binary`, `options`, `brackets` and `quantiles` shapes.
Each sub-question names a Source, locating filters, payload value, Vintage rule (`first` or
`latest`), scheduled resolution and explicit N/A fallback. The parent's `resolves_by` is the
latest sub-question resolution.

The pilot's horizon is measured from the last Prediction time to the parent resolution using
calendar months. Generation evidence may become visible exactly at `opens_at`; one microsecond
later is Leakage. The candidate's `opens_at` must equal the evidence bundle's As-of time.

## Review and acceptance

Hard errors exclude a candidate before model review. Planned Outcome authorities are warnings:
they permit pilot review but remain promotion blockers. Exact duplicates are removed first;
token overlap only shortlists pairs for a structured semantic-duplicate decision.

Automated and human reviewers use the same six 1-to-5 dimensions:

1. clarity;
2. forecasting value;
3. difficulty;
4. temporal validity;
5. resolution evidence; and
6. sub-claim and scoring consistency.

Automated review cannot override a hard error and is hidden from the human packet. A candidate
qualifies only when every human score is at least 3 and the mean is at least 4.0. Qualifying
candidates rank by mean, then sub-claim consistency, then stable id. If fewer than five qualify,
the run reports a shortfall instead of lowering the threshold.

## Running the pipeline

Keep real inputs and outputs under the git-ignored `data/questions/`. A config is a JSON object:

```json
{
  "evidence_file": "evidence.json",
  "authorities_file": "authorities.json",
  "output_dir": "run",
  "candidate_count": 20,
  "select_count": 5,
  "seed": 20261016,
  "similarity_threshold": 0.45
}
```

The evidence file has one As-of time and Records already known to be visible then:

```json
{
  "as_of": "2025-02-01T00:00:00Z",
  "candidate_briefs": [
    {
      "class": "budget-process",
      "focus": "passage and scope of a budget resolution with reconciliation instructions"
    }
  ],
  "records": [
    {
      "source": "forecast-news",
      "record_id": "forecast-news:example",
      "available_at": "2025-01-31T12:00:00Z",
      "text": "Evidence text presented to the generator."
    }
  ]
}
```

`candidate_briefs` is optional, but a real 20-candidate run should normally supply at least 20
distinct class/focus pairs to prevent the model from repeatedly paraphrasing one broad agenda.
Generation makes one structured model call per candidate, pins invariant schema fields
deterministically, and uses bounded repair attempts for malformed candidate and review responses.

The authority registry separates published and planned Sources:

```json
{
  "registered": ["forecast-news", "reddit-submissions", "reddit-comment-bundles"],
  "planned": ["congress-gov-billstatus", "federal-register-xml", "cbo-projections-archive"]
}
```

Set `QUESTION_LLM_MODEL`, `QUESTION_LLM_API_KEY`, and optionally `QUESTION_LLM_BASE_URL`, then:

```bash
uv run python scripts/run-qa-pipeline.py run --config data/questions/politics-qa-v0/config.json
```

The first run stops with `awaiting_human_review`. Fill every score, reason, summary, reviewer and
zoned `reviewed_at` in `human-review.jsonl`, then run the same command again. Completed stages are
reused. `--force` replaces the named stage's artifact; use a new output directory when inputs or
pipeline settings change.

## Artifacts and promotion

The run directory contains candidates, validation findings, duplicate decisions, automated
reviews, the blinded human packet, accepted and rejected results, captured model responses, and a
manifest with prompt/pipeline versions, input digests, model name, temperature and stage status.
Credentials are never written.

An accepted pilot candidate remains `pilot_status: provisional`. Promotion requires all of:

1. Xinyue approves the QA schema and judging contract;
2. every Outcome authority is a published Source rather than a planned warning;
3. the candidate is revalidated against actual Records and their evidence-backed `available_at`;
4. QA is added to `worldreset.questions` in a separate reviewed change; and
5. the promoted question passes the repository's accepted-question checker.

The pilot does not build Source Adapters, resolve sub-questions, grade Forecast syntheses, or
claim that one expert reviewer is sufficient for the final 150-question QA benchmark.
