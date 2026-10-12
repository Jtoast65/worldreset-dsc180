# Working on WorldReset with a coding agent

WorldReset replays the past: an agent asking at a simulated time must see only what was public
then. Read [README.md](README.md) and [CONTEXT.md](CONTEXT.md) before changing anything, and use
CONTEXT.md's terms (Source, Record, `available_at`, Vintage, Gap, Tombstone ...).

## Rules

- **`available_at` is evidence, not a guess.** It is when the information first became public:
  an exact public time when the Source gives one, else the end of the known day in the Source's
  zone. Never the time we downloaded something, unless the Source card says why that is the best
  evidence. Too late is acceptable; too early is a leak.
- **Never fill, backdate or overwrite.** A revision is a new Record with its own `available_at`
  (a Vintage); the first print stays. Something missing or unreadable is a Gap.
- **Stay inside your Source.** A Source is one package under `src/worldreset/adapters/` with its
  test file. Do not change shared code (anything else under `src/worldreset/`) in a Source's pull
  request; if the Source needs it, say so in the pull request.
- **Tests never use the network.** They read synthetic Raw captures or `samples/`.
- **Keep data out of git.** Captures go under the git-ignored `data/`; only a small sample goes in
  `samples/`. No credentials, keys or personal data (for example authors' names) in code, samples
  or Records.
- **Before a pull request:** `uv run pytest -q` and `uv run ruff check src scripts tests` both pass.

## Where things are

- Adding a Source: README, "Adding a Source"; the SPEC keys: `src/worldreset/adapters/spec.py`.
- Complete examples of each data form: `tests/fixture_sources/` (structure only; your Source's
  rules come from its row of the Sources sheet).
- Questions: the format and checks in `src/worldreset/questions/`, the pipeline in
  `src/question_pipeline/`, `scripts/check-questions.py`.
