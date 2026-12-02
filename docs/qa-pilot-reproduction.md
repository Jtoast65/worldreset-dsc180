# Reproducing the November Politics QA pilot

The Q1 primary analysis uses `run-01` from November 10, 2026. Its manifest records
GPT-4.1 mini, pipeline `politics-qa-pipeline-v0.4`, prompt
`politics-qa-prompts-v3`, and review rubric `qa-candidate-review-v2`.
The summary reads saved results and uses the rubric embedded in the review packets.
It makes no model requests and needs only Python 3.11 or newer.

With access to the original pilot bundle, run from the repository root:

```sh
python3 scripts/summarize-qa-pilot.py data/questions/politics-qa-pilots-2026-11-10
```

The directory contains `authorities.json`, `evidence.json`, and `run-01/`.
Obtain the original bundle through the pilot owner. It is stored under git-ignored
`data/questions/`. The script checks both input hashes against the run manifest.
It derives counts from the saved candidates, validation findings, duplicate
decisions, automated reviews, and blinded review packet. The pipeline and its
configuration are described in [the Politics QA pipeline guide](qa-pipeline-v0.md).

| Stage or finding | Primary run |
| --- | ---: |
| Generated | 20 |
| Passed hard validation | 18 of 20 |
| Duplicate pair decisions | 1 |
| Duplicates removed | 0 |
| Blinded review packets | 18 |
| Candidates with a planned Outcome authority | 20 of 20 |
| Planned-authority warnings | 89 |
| Completed blinded reviews in the saved packet | 0 of 18 |

The two hard errors were a parent deadline later than the latest sub-question
deadline and an unsupported answer kind. The saved artifacts support a screening
yield of 90%. Human acceptance remains unmeasured. Append `--run run-02` to
summarize the second saved run independently.

The repository's synthetic end-to-end test exercises the pipeline at the checked-out
commit with a fake model and fake reviews. It runs without pilot data or credentials:

```sh
uv run pytest -q tests/question_pipeline/test_qa_pipeline.py::test_end_to_end_fake_run_outputs_twenty_candidates_and_five_selections
```

See the [budget reconciliation worked case](qa-reconciliation-case.md) for a manual
check of what it takes to settle a candidate family with official evidence.
