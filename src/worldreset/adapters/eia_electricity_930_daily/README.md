# EIA-930 daily electricity demand (`eia-electricity-930-daily`)

The U.S. Energy Information Administration's Hourly Electric Grid Monitor (Form EIA-930): hourly demand, generation and interchange reported by every balancing authority in the Lower 48, summed by EIA into regions and the Lower 48 (US48). One Record is one respondent's (a balancing authority, a region or US48) electricity demand on one local day, as today's Grid Monitor workbook prints it. Archetype `numeric_releases`.

## Records

- `payload_kind` is `daily_demand`. The payload holds `respondent` (the workbook's first column: `AVA`, `CISO`, `CAL`, `US48`), `local_date` (the respondent's local day), `time_zone` (`Eastern`, `Pacific`, ...), `demand_mwh` (EIA's daily total from the `Published Daily Data` sheet, as printed), `peak_mw` and `peak_hour_ending_utc` (the highest hourly demand of that local day in `Published Hourly Data` and the UTC end of that hour, the first one on a tie), `hours` (hours the sheet has for the day: 23 or 25 on clock-change days), `imputed_hours` and `adjusted_hours` and `flag` (always `revised_not_first_print`).
- For a balancing authority the peak is EIA's `Adjusted demand` (the reported value unless EIA imputed it), the value the daily total sums: checked on all 4,102 days of AVA's workbook (2026-10-29), the daily `Demand` equals the sum of the day's `Adjusted demand` every time. `imputed_hours` counts hours with an `Imputed demand` value, `adjusted_hours` hours whose adjusted value differs from the reported one (including a missing report). A region or US48 sheet has no imputed or adjusted columns: its peak is the hourly `Demand` and both counts are null.
- `logical_key` is `<respondent>:<local_date>`, `vintage_key` `published`, `native_order` null; `record_id` is `eia-electricity-930-daily:<logical_key>`.
- The catalog declares `versions: None`: there is one value per day, today's. The workbooks are a snapshot of every hour since 2015-07-01 and EIA revises earlier hours in place, so a value is not the one first shown. Measured in the split-plan review: US48 daily demand in today's workbook differs from a 2022-04 copy by +0.3 to 0.4 % on typical days, and by more than 1 % on three days. Every Record carries the flag, so an agent can tell. Filters: `respondent`, `local_date`. `form: "table"`, `SPEC.shape` is `values`.

## Available-at

- Every Record (precision `exact`, basis `source_declared_time`): the day after the local day at 10:00 America/New_York. EIA's [Today in Energy, 2020-12-18](https://www.eia.gov/todayinenergy/detail.php?id=46116): "Electricity demand is available one hour after the end of each hour. Yesterday's net generation by energy source and tomorrow's demand forecasts are available by 10:00 a.m. each day." A Pacific day's last hour ends at 03:00 Eastern the next day, so the whole day's demand is out by about 04:00 Eastern; 10:00 is later for every Lower 48 zone. Reference `<that article>#hourly_demand_one_hour_after;daily_gate=next_day_10:00_eastern;local_date=<day>`.
- The review's quote ("yesterday's daily demand data are typically available by 10:00 a.m. eastern time today") was not found word for word on eia.gov from here (the Grid Monitor's About page is drawn by script); the article above states the same 10:00 time and supports it.
- Never the gate: the workbook's own timestamps, `Last-Modified`, or our capture time. Because values are revised later, the gate says when the day was first shown, not when this value was.

## Selection and Raw captures

- `EiaElectricity930DailyAdapter` reads `respondents` (workbook names: `Region_US48`, `Region_CAL`, `CISO`), `start_day`, `end_day` and optional `six_month` (file names under the raw root). Each workbook is `gridmonitor/<name>.xlsx`, from `https://www.eia.gov/electricity/gridmonitor/knownissues/xls/<name>.xlsx`. The days are a window (each period ends at its 10:00 gate), so the run states a complete-coverage frontier.
- Six-month files (`sixmonth/EIA930_<BALANCE|INTERCHANGE|SUBREGION>_<YYYY>_<Jan_Jun|Jul_Dec>.csv`, from `https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/`) are loaded, so they are in the Adapter-run Manifest, and their header is checked; no Records come from them yet (interchange and sub-region are on hold). `worldreset/adapters/_eia/grid930.py` reads hours from either family into one `HourlyRow` (`hourly_rows` for a workbook, `balance_rows` for a BALANCE file), for the later Sources.
- `acquire.py` captures each workbook and, unless `six_month_names` is given, all three families for every half-year the days touch. Workbooks are 37 MB (US48) to about 100 MB (CISO), six-month files 25 to 50 MB; they are kept whole in the backfill. The backfill selection: `{"respondents": [<every BA and region>, "Region_US48"], "start_day": "2017-01-01", "end_day": "2026-08-31"}`.
- The sample (`SAMPLE`, in `samples/eia-electricity-930-daily/`, captured 2026-10-29): US48 and Avista (AVA) for 2025-03-07..2025-03-11, across the spring clock change, with `"filter": true`: each file is a filtered copy (the workbook's two Published sheets and the window's dates; each six-month file's header and AVA's window rows), the cut named in the capture's URL fragment (`#filtered=...`). 10 Records, about 175 KB.

## License and use

- `license_tag`: `us-eia:us-government-public-domain:cite-eia-as-source`, shared by every EIA Source (`worldreset/adapters/_eia/__init__.py`).
- EIA's [Copyrights and Reuse](https://www.eia.gov/about/copyrights_reuse.php) page (read 2026-10-28): "U.S. government publications are in the public domain and are not subject to copyright protection. You may use and/or distribute any of our data, files, databases, reports ..."; anyone who uses or reproduces them "should use an acknowledgment, which includes the publication date, such as: 'Source: U.S. Energy Information Administration (Oct 2008).'"
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligation: acknowledge EIA as the source with the release date wherever values are shown outside the environment; each Record keeps the file URL and release day it came from.
- The workbooks' Notes sheet: the data are "preliminary data and is made available 'as-is' by EIA. Neither EIA nor reporting entities are responsible for reliance on the data for any specific use."

## Gaps and limits

- Gap reasons: `capture_unavailable:<error>` (a workbook missing), `layout_unrecognised:<detail>` (a sheet or column missing), `day_not_in_workbook` (a window day the daily sheet lacks; locator `<file>#<name>:<day>`), `no_demand_published` (a raw-only row: the day is listed with no demand, as for generation-only authorities), `six_month_file_unusable:<error>`.
- First prints are not kept: no Wayback copies of the workbooks are read, so revisions cannot be traced (see the measured size above). The demand forecast, generation, interchange and emissions columns are not read. Hawaii and Alaska are not in EIA-930.
