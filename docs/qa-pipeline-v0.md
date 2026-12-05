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

Automated and human reviewers use the same nine 1-to-5 dimensions. The shared rubric in
`src/question_pipeline/qa/review.py` is included verbatim in the automated request and blinded
human packet, alongside the opening evidence bundle (including Record text and Available-at):

1. clarity;
2. forecasting value;
3. difficulty;
4. temporal validity;
5. resolution evidence; and
6. sub-claim and scoring consistency;
7. coverage: sub-questions test the central conclusions requested by the parent;
8. integration: answering the parent requires connecting and interpreting forecasts; and
9. feasibility: the analysis fits the word limit using Records visible at the Prediction time.

The new dimensions have these anchors; 2 and 4 represent intermediate judgments:

| Dimension | 1: fails | 3: meets with material limitations | 5: meets convincingly |
|---|---|---|---|
| Coverage | Central conclusions are untested | Central conclusions are tested, with meaningful gaps | Central conclusions are covered without filler |
| Integration | A forecast list adequately answers the parent | Some connections are needed, but a largely list-like answer works | Meaningful comparison and interpretation across forecasts are required |
| Feasibility | Scope exceeds the word limit or needs unavailable evidence | Achievable with material scope or evidence limitations | Scope and supplied visible evidence support an adequate answer within the word limit |

Each dimension requires a reason identifying specific strengths or deficiencies. These are
reviews of the candidate Question, not grades of a written Forecast. Reviewers must not rely on
information after the Prediction time. The human packet includes neither automated scores nor
automated reasons or summaries.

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

The manifest records the review contract version (`qa-candidate-review-v2`) as well as pipeline
and prompt versions. Resuming a run with missing or different versions fails before changing
its artifacts. Use a new output directory for the revised rubric; old six-dimension reviews
cannot be reused. A run with matching versions and inputs can still resume completed stages.

An accepted pilot candidate remains `pilot_status: provisional`. Promotion requires all of:

1. Xinyue approves the QA schema and judging contract;
2. every Outcome authority is a published Source rather than a planned warning;
3. the candidate is revalidated against actual Records and their evidence-backed `available_at`;
4. QA is added to `worldreset.questions` in a separate reviewed change; and
5. the promoted question passes the repository's accepted-question checker.

The pilot does not build Source Adapters, resolve sub-questions, grade Forecast syntheses, or
claim that one expert reviewer is sufficient for the final 150-question QA benchmark.

## Next evaluation steps

1. Run the 20-candidate pilot with the revised rubric in a new output directory. Complete the
   blinded human reviews and select up to five; report a shortfall without relaxing thresholds.
2. Define a separate written-Forecast rubric for evidence grounding, synthesis, uncertainty,
   and consistency with explicit sub-question forecasts. Report eventual forecast accuracy
   separately from reasoning quality; assess the latter using only evidence visible at the
   Prediction time.
3. For each selected Question, compare a substantive synthesis, a fluent list of forecasts,
   an essay with unsupported central claims, and a response contradicting its probabilities.
4. Have two reviewers independently grade these responses. Examine disagreements and refine
   ambiguous criteria before expanding generation or introducing automated scoring.

These steps require actual pilot reviews and a separately agreed response-grading contract;
the candidate-review pipeline does not perform or simulate them.
