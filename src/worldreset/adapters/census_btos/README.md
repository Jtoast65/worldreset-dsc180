# Census Business Trends and Outlook Survey, AI questions (`census-btos`)

The Census Bureau's Business Trends and Outlook Survey (BTOS) estimates for its questions about artificial intelligence, every two-week period from 202319 (September 2023). Levels: national, sector (NAICS) and state. It has two wordings:

- the original "in producing goods or services", 202319 to 202520, now published only in `AI Core Questions.xlsx`;
- the updated "in any of its business functions", from 202524 (released 2025-12-04), in `National.xlsx`, `Sector.xlsx` and `State.xlsx`.

It also includes the 2026 AI supplement (`AI_Supplement_Table_2026.xlsx`, pooled over 202524-202603). Archetype `numeric_releases`, form `table`, `versions: None`.

## Records

- `ai_answer_share`: one Record per period x level x geography x question x answer.
  - `estimate`: percent of businesses. `standard_error` is its standard error.
  - `estimate_printed` and `standard_error_printed` hold the values as printed. "S" (suppressed) is a Record with no value; "." (no data) is no Record.
- `question` is the text as first printed for that period, never the Q number. The Q number shifts (Q6 to Q7, Q24/Q25/Q28) and is kept only as `question_id_printed`.
  - The two wordings have different texts, so they are separate series (`wording`: original, updated or supplement).
- Other fields:
  - `period`: YYYYPP, or `202524-202603` for the supplement.
  - `geography`: US, a state code, or a sector code.
  - `publication_date`.
  - `scope`: the supplement only; its data dictionary's population codes 1-6.
  - `unit`.
- For the supplement's grid questions (one row with Yes / No / Don't know columns), the answer is `<row>: Yes` and so on.
- `logical_key`: `<level>:<geography>:<question hash>[:scope<n>]:<answer slug>:<period>`. `vintage_key` is `first_print`.
- Naming: `{key: [question, geography], label: "{question}"}`.

## Available-at

- A period opens at the end of its Publication Date in America/New_York, from the "Collection and Reference Dates" sheet of `National.xlsx`. Precision `day`, basis `source_declared_time`.
- 202319 and 202320 open at the end of 2023-10-26, when the Bureau first published the AI rows (with 202321).
- Late appearance: suppose a Wayback capture of the period's file, taken after that day, lacks the period. Then the period opens at the first later capture that holds it (precision `exact`, basis `exact_payload_capture`). An example is 202520: a capture of 2025-11-20 lacked it, and it opens at 2025-11-22 15:27 UTC.
  - If no later capture holds it, the period is a Gap.
  - For the original wording, only captures taken before 2025-12-04 count. After that day, the level files no longer carry those periods.
- First print of the question: the updated wording's question and values come from the first capture that holds the period.
  - Today's level files print a later label, "Super Intelligence or SI (formerly referred to as Artificial Intelligence or AI)" with other examples. No period first printed that label.
  - So if the first capture held prints it, the rows are a Gap (`question_relabelled_in_first_copy_held`). Only Wayback copies from before the relabel give those questions.
- The supplement opens at its file's first Wayback capture.
- Never the gate: the files' HTTP Last-Modified, collection or reference dates.

## Selection and Raw captures

- Selection:
  - `periods` (or null for all) and `levels`.
  - `files`: today's `ai_core`, `national`, `sector`, `state` and `supplement`, under `files/`.
  - `copies`: per level, the Wayback `listing` and one saved copy per content digest.
  - `supplement_listing`.
- `acquire.py` reads the file names the data downloads page lists, from `https://www.census.gov/hfp/btos/downloads/`. It saves the Wayback listing of each level file and one copy of each content it had (`first_of_each_content`). `wayback: false` skips the Archive.
- `BACKFILL`: all periods, three levels, with the supplement.
- Sample (`SAMPLE`, 1.2 MB in `samples/census-btos/`): `National.xlsx` and `AI Core Questions.xlsx`, captured 2026-12-02 with `wayback: false` from the cloud, which the Archive refuses. It covers periods 202319, 202520 and 202524, national level: 12 Records, and 1 Gap for 202524, whose only copy is today's relabelled file.
  - Rerun `acquire.py` with `SAMPLE` where the Archive answers to get 202524's first print.
  - The copy rules are tested with workbooks made in the files' layout.
- The Census Bureau asks for no contact header.

## License and use

- `license_tag`: `us-census:us-government-public-domain:cite-census-bureau`.
- Census Bureau data are works of the U.S. Government and not subject to copyright (17 U.S.C. 105). The Bureau asks that "data users who create their own estimates using data from disseminated tables and other data should cite the Census Bureau as the source of the original data only" ([Citing our data](https://www.census.gov/about/policies/citation.html)). Read 2026-12-02.
- All seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are allowed; cite the Census Bureau.

## Gaps and limits

- File problems:
  - `publication_dates_unavailable:<error>`: nothing is emitted.
  - `ai_core_unavailable`, `ai_core_unreadable:<level>`, `level_file_unavailable:<level>`, `level_file_unreadable:<level>`, `copy_listing_unreadable:<level>`.
- Period problems:
  - `no_publication_date:<period>`, `period_not_in_any_copy:<level>:<period>`, `period_missing_from_capture_after_publication:<level>:<period>`.
  - `question_relabelled_in_first_copy_held:<level>:<period>:<n>_rows`.
- Supplement problems: `supplement_first_capture_unknown`, `supplement_unreadable:<level>`, `question_relabelled:supplement:<level>`.
- `value_not_read:<cell>`.
- Periods 202521 to 202523 were not collected (the 2025 shutdown) and have no publication date.
- No sampling-frame tag is kept. Statistics describe businesses; no personal data.
