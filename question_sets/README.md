# Question sets

Accepted question sets, one JSON-lines file per set in the format of
`src/worldreset/questions/model.py`, each with its review results beside it:

- `<set>.jsonl`: the questions; `uv run python scripts/check-questions.py question_sets/<set>.jsonl`
  passes with no error (use `--allow-unregistered` while an authority Source is still being built);
- `<set>.review.md`: the review method and results the capstone guide asks for (rubric, threshold,
  the blinded comparison with platform questions, what was rejected and why).

Working files of the pipeline (candidates, drafts, labels) stay under the git-ignored
`data/questions/`. The pipeline itself is `src/question_pipeline/`.
