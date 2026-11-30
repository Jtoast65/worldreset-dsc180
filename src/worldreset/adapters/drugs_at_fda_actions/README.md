# Drugs@FDA: FDA actions on drug applications (`drugs-at-fda-actions`)

FDA's Drugs@FDA data file, read from FDA's own file and from the Wayback Machine's copies of it. One Record is one submission to one drug application (for example an original application, `ORIG-1`, or a supplement, `SUPPL-2`) together with its FDA status and the date of that status. The file covers drugs regulated by CDER only; vaccines and cell or gene therapies (for example Comirnaty, Zolgensma) are CBER and are not in it. FDA overwrites a submission's status in place, so a submission can have more than one version. Archetype `event_tables`.

## Records

- `payload_kind` is `action`. The payload holds `appl_no` (string), `appl_type` (`NDA`, `ANDA` or `BLA`), `submission_type` (`ORIG`, `SUPPL` and so on), `submission_no` (integer), `submission_class`, `review_priority`, `status` (`AP` approved, `TA` tentatively approved), `status_date` (`YYYY-MM-DD`), `orphan` (boolean), `action_types` (list), and the application fields `sponsor`, `drug_name` and `active_ingredient`.
- The zip holds several tables that are joined on `ApplNo` and `SubmissionNo`: `Submissions` (the status and its date) with `Applications` (type and sponsor), `Products` (drug and ingredient), `SubmissionClass_Lookup` and, when the zip has them, `SubmissionPropertyType` (the orphan flag), `Join_Submission_ActionTypes_Lookup` and `ActionTypes_Lookup` (the action types). An application with several products gets its drug names and ingredients joined with `"; "`. A submission with several action types gets them in a list, blank labels dropped. A submission with no orphan row has `orphan` null, not false.
- `logical_key` is `<appl_no>:<submission_type>:<submission_no>`. `vintage_key` is the timestamp of the zip the version comes from, `YYYYMMDDHHMMSS`, and `record_id` is `drugs-at-fda-actions:<logical_key>:<vintage_key>`, e.g. `drugs-at-fda-actions:205885:ORIG:1:20261126193006`.
- A new Record is made only when the submission is new or its `status` or `status_date` changed against the zip before it (`snapshot_rows.changes`, `version_fields: ["status"]`). A change in sponsor or drug name alone makes no version.
- A selection of the Source directly returns a table with filters for application, type, submission, status, date, sponsor, drug, ingredient, class, priority and orphan. A search shows the latest version visible at the cutoff.
- Example of two versions: ANDA 205885 `ORIG-1` was `TA` dated 2017-01-10 in the 2017 copy and `AP` dated 2019-03-29 in today's file.

## Available-at

- **A status opens at the end of the 5th business day after its `status_date`**, 23:59:59.999999 in America/New_York (precision `day`, basis `source_declared_time`; reference `business_day_rule#status_date=<date>`). Weekends and U.S. federal holidays are skipped, and so are Inauguration Day (a holiday for federal staff around Washington, FDA's included) and the days federal offices were closed by executive order (2018-12-05, 2025-01-09, Christmas Eve 2018, 2019, 2020, 2024 and 2025, and 2025-12-26). Example: `AP` dated Friday 2019-03-29 opens at the end of Friday 2019-04-05 New York time, 2019-04-06T03:59:59.999999Z. A status in a version after the first is stamped by the same rule, never before the first version's opening.
- **Why 5 business days:** FDA says the data file is updated each morning, Monday to Friday. The plan review measured the old copies: the status was in the file for about 75% of rows by day 2 and 98% by day 5. A late opening is acceptable, an early one is a leak.
- **Safety check:** if a copy FDA still served after that time lacks the row, the version opens when the first copy that has it became public (precision `exact`, basis `exact_payload_capture`, reference the capture). A copy counts as served until its last Wayback capture before the file changed (`seen_until`), not just at its build time. Examples: ANDA 210816's approval date moved back from 2017-10-20 to 2017-08-22, a date the 2017 copy lacked, so that version opens at the time of the first later copy that has it. FDA's file stayed at its build of 2025-01-14 until at least 2025-02-07 (five captures of one content); 449 rows dated from 2025-01-13 were missing from it after their 5th business day, so they open at the next copy, built 2025-02-25.
- **Application fields** (sponsor, drug, ingredient) come from the first copy made after the action opens that has the application. Today's copy is used only when no older copy has it.
- **Time of a copy:** the timestamp of the files inside the zip (Tuesday 14:30 New York until 2025-03, daily since), not `Last-Modified`. If the Archive still served an older copy after that time, the file was built but not yet posted, and the copy's time is its own first capture.
- **Never the gate:** `status_date` itself (FDA enters it days before the file shows it), our download time, or the HTTP `Last-Modified` of any file. Wayback capture times only show which file FDA was serving.

## Selection and Raw captures

- A selection lists the copies with their times, as `acquire.py` resolves and writes it: `{"copies": [{"filename": "wayback/20171031150246/drugsatfda.zip", "stamp": "20171031150246", "seen_until": "20171031150246"}, {"filename": "today/drugsatfda.zip", ...}]}`: `stamp` is the first capture of a copy's content and `seen_until` the last one before the file changed (a revisit counts), both UTC; for today's file both are the download time. Before resolving, a selection may give `{"start_day": ..., "end_day": ..., "today": <url>}` and optionally `"cut": [<application numbers>]`.
- Each capture retains the original zip bytes and its `.capture.json` sidecar. FDA's file is at `https://www.fda.gov/downloads/Drugs/InformationOnDrugs/UCM527389.zip` until 2019-04 and at `https://www.fda.gov/media/89850/download` after. `acquire.py` lists the Wayback Machine's captures of both URLs, keeps one copy per distinct content (30 from 2017 to 2026-11, 15 at each URL), and downloads today's file. It never reads openFDA.
- The sample (`SAMPLE`, in `samples/drugs-at-fda-actions/`): the 2017-10-31 Wayback copy and today's file, each cut to ANDA 205885 and ANDA 210816 (every table that lists applications or submissions keeps only their rows; the lookups stay whole). The cut's URL ends in `#cut=205885,210816`. The full backfill selection is `{"start_day": "2017-01-01", "end_day": "2026-11-30", "today": "https://www.fda.gov/media/89850/download"}`.

## License and use

- `license_tag`: `us-fda:us-government-public-domain:no-obligations`.
- FDA's website policies say the site's content is in the public domain and may be used freely without permission. openFDA lists Drugs@FDA as public domain. All seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are approved. Each Record retains the zip's URL and capture.

## Gaps and limits

- A copy the Archive lists but does not serve is a `copy_not_served` Gap. An unreadable or cut-off zip, or one lacking a core table, is a `capture_unavailable:<error>` Gap. A row whose date or number does not parse is an `invalid_status_date_or_number` Gap; today's file has 8.
- 1,449 applications have submissions but no row in `Applications.txt`; their sponsor, drug and ingredient are empty, the Record is still made.
- Older zips have 11 tables, today's has 12. Where the optional tables are missing, `orphan` and `action_types` are null for that version.
- Unverified: whether FDA built the file on the closure days above (skipping them only opens rows later); which tables the older zips lack.
- Complete CRL letters are a different Source (`drugs-at-fda-crls`).