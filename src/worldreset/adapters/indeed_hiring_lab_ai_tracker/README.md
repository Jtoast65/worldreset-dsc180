# Indeed Hiring Lab AI tracker (`indeed-hiring-lab-ai-tracker`)

Indeed Hiring Lab's daily share of job postings that mention AI or generative AI terms, for ten countries, read from its public GitHub repository [hiring-lab/ai-tracker](https://github.com/hiring-lab/ai-tracker). Hiring Lab replaces the CSV files with each monthly update, so the repository's history is the only record of what was printed when: one Record is one share as one commit printed it. Archetype `numeric_releases`.

## Records

- `payload_kind` is `observation`. The payload holds `country` (US, CA, GB, AU, DE, FR, IE, ES, IT, NL; JP until 2025-02-14), `country_name`, `measure` (`AI`: postings mentioning AI or GenAI terms; `GenAI`: generative AI only), `measure_label`, `category` (`all`, or the occupational category of the one GenAI file that printed them, 2025-06-18), `date` (the day measured), `value` (the share in %, as printed), `unit`, `column` (the printed column name), and `commit`, `committed_at`, `file` and `url`.
- The files over time: `AI_posting_<YYYY-MM-DD>_clean.csv` and `GenAI_posting_<...>_clean.csv` (2024-04-29 to 2024-09-04), `ai-postings.csv` and `genai-postings.csv` (to 2024-10-15), then `AI_posting.csv` and `GenAI_posting.csv`. Dates are printed day/month/year (`28/1/19`) up to 2024-09-05 and ISO after; the value column was `% of job postings`, `ma_share_perc`, `ai_share` or `genai_share`, then `AI_share_postings` and `GenAI_share_postings`. The counts some 2024 files print beside the share are not read.
- `logical_key` is `<country>:<measure>:<category>:<date>`; `vintage_key` the commit's first 7 characters, `native_order` its time; `record_id` `indeed-hiring-lab-ai-tracker:<logical_key>:<commit>`.
- **Versions** (`versions: "replace"`, `version_fields: ["commit"]`): the Adapter walks `main`'s first-parent commits oldest first and keeps each key's latest print; a row is a Record when its key is new or its value differs, as printed (a reprint with more decimals, as on 2024-09-12, is a version too). An unchanged row makes nothing, so the renames of 2024 add no versions for the days they reprint unchanged. Deleted files end their series with no tombstone: `GenAI_posting.csv` was deleted on 2025-08-15, so GenAI shares stop there.
- Search: a table; `naming` groups one series by `country`, `measure` and `category` (Xinyue's key was `country`; `measure` and `category` are added because the repository printed GenAI and category series too).

## Available-at

- A Record opens at the time its commit reached `main` (precision `exact`, basis `direct_public_time`; reference the commit URL, the file and the capture's SHA-256): the committer time of the commit on the first-parent line, the merge commit for a pull request (`1202f32`, 2024-05-15, published the April data) and the commit itself for a push straight to `main`.
- The tracker starts on 2024-04-29 (`963076f`, the first upload, data to 2024-03-31), not 2024-10-15: its shares back to 2019-01-01 all open then.
- Never the gate: the `date` column, the date in a file's name, GitHub's `updated_at`, the download time, or a pull request branch's commit times. No push-event or Wayback witness (Xinyue, 2026-11-28).
- Limit: committer times are set by the client; a direct push carries the pusher's clock.

## Selection and Raw captures

- `acquire.py` works as the job postings Source's does: a history-only clone under `data/cache/`, `git log --first-parent --diff-merges=first-parent --raw --no-renames` on `main`, and each tracked file downloaded at every commit that adds or changes it from `https://raw.githubusercontent.com/hiring-lab/ai-tracker/<sha>/<path>` (captures `<path>@<sha7>`). `measures` narrows the files to AI or GenAI; `countries` makes the Adapter read only those countries' rows (each file holds every country).
- The backfill is `{"start_day": "2024-04-29", "end_day": "2026-08-31"}`, about 58 commits.
- The sample (`SAMPLE`, 920 KB in `samples/indeed-hiring-lab-ai-tracker/`): the AI file at `963076f` (2024-04-29) and `1202f32` (2024-05-15, which revised 948 earlier days), read for the US only.

## License and use

- `license_tag`: `indeed-hiring-lab:cc-by-4.0:attribute-indeed-hiring-lab`.
- The repository's README and LICENSE: the data "are available under the Creative Commons Attribution 4.0 International License … freely available for public use, as long as Hiring Lab is cited as a source." [README](https://github.com/hiring-lab/ai-tracker#license), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Read 2026-12-01.
- All seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are allowed; cite Indeed Hiring Lab and the licence (each Record keeps its file's URL at its commit).

## Gaps and limits

- A file with an unknown header, a row with the wrong number of cells or a date that does not parse becomes a `file_unreadable` Gap; the rows it would have printed keep their earlier print.
- The sample reads only the US rows of the AI files; GenAI and category rows are checked in the synthetic tests.
