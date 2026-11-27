"""The backfill selection, 2017-01-01..2026-08-31 (see README.md, "Selection and Raw captures").

Disease Outbreak News is every notice displayed in the window (no ``don_url_names``). News items
and Director-General speeches are the UrlNames below: every item in WHO's news and speeches
listings whose title matches ``TITLE_REGEX`` (case-insensitive), plus the PHEIC items whose titles
miss it. News were read from WHO's news listing of 2026-10-09, speeches from its speeches
listing of 2026-11-13. The PHEIC items are every listed item that declares or ends a public
health emergency of international concern, read on the page or in the speech's text (the
2019-07-17 transcript and committee statement, and the speeches, on 2026-11-13). ``acquire``
raises when WHO does not list a name for the window.

Polio's PHEIC (2014-05-05) neither starts nor ends in the window: its forty-fifth meeting
(published 2026-08-25) continues it. Bundibugyo Ebola's second meeting (2026-08-28) continues
that PHEIC too.
"""

from __future__ import annotations

from typing import Any

TITLE_REGEX = (r"Emergency Committee|public health emergency of international concern|"
               r"determined a public health emergency")

# The PHEIC starts and ends in the window, the outcome items (display day, event).
PHEIC_NEWS = [
    # 2019-07-17 Ebola, DRC: start (the press conference transcript)
    "emergency-committee-on-ebola-in-the-dr-of-congo",
    # 2019-07-17 Ebola, DRC: start
    "ebola-outbreak-in-the-democratic-republic-of-the-congo-declared-a-public-health-emergency-of-international-concern",
    # 2019-07-17 Ebola, DRC: start (the committee's statement)
    "statement-on-the-meeting-of-the-international-healthregulations-(2005)-emergency-committee-for-ebolavirus-disease-in-the-democratic-republic-of-the-congo-on-17-july-2019",
    # 2020-01-30 COVID-19: start
    "statement-on-the-second-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-outbreak-of-novel-coronavirus-(2019-ncov)",
    # 2020-06-26 Ebola, DRC: end (the title lacks "Emergency Committee")
    "final-statement-on-the-8th-meeting-of-the-international-health-regulations",
    # 2022-07-23 mpox 2022: start
    "second-meeting-of-the-international-health-regulations-(2005)-(ihr)-emergency-committee-regarding-the-multi-country-outbreak-of-monkeypox",
    # 2023-05-05 COVID-19: end
    "statement-on-the-fifteenth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2023-05-11 mpox 2022: end
    "fifth-meeting-of-the-international-health-regulations-(2005)-(ihr)-emergency-committee-on-the-multi-country-outbreak-of-monkeypox-(mpox)",
    # 2024-08-14 mpox 2024: start
    "who-director-general-declares-mpox-outbreak-a-public-health-emergency-of-international-concern",
    # 2026-05-17 Bundibugyo Ebola: start
    "epidemic-of-ebola-disease-in-the-democratic-republic-of-the-congo-and-uganda-determined-a-public-health-emergency-of-international-concern",
]
PHEIC_SPEECHES = [
    # 2019-07-17 Ebola, DRC: start ("I have accepted that advice")
    "ihr-emergency-committee-on-evd-drc-north-kivu",
    # 2020-01-30 COVID-19: start
    "who-director-general-s-statement-on-ihr-emergency-committee-on-novel-coronavirus-(2019-ncov)",
    # 2022-07-23 mpox 2022: start
    "who-director-general-s-statement-on-the-press-conference-following-IHR-emergency-committee-regarding-the-multi--country-outbreak-of-monkeypox--23-july-2022",
    # 2023-05-05 COVID-19: end
    "who-director-general-s-opening-remarks-at-the-media-briefing---5-may-2023",
    # 2023-05-11 mpox 2022: end
    "who-director-general-s-opening-remarks-at-the-media-briefing---11-may-2023",
    # 2024-08-14 mpox 2024: start
    "who-director-general-s-opening-remarks-at-the-media-briefing-following-the-ihr-emergency-committee-meeting-on-the-upsurge-of-mpox-2024---14-august-2024",
    # 2025-09-05 mpox 2024: end (only a speech says it)
    "who-director-general-s-opening-remarks-at-the-media-briefing---5-september-2025",
]
# Every other item whose title matches TITLE_REGEX (display day, and NewsType for news). One
# UrlName names two news items; acquire keeps both.
EMERGENCY_COMMITTEE_NEWS = [
    # 2017-02-13 Statement
    "twelfth-meeting-of-the-emergency-committee-under-the-international-health-regulations-(2015)-regarding-the-international-spread-of-poliovirus",
    # 2017-05-02 Statement
    "statement-of-the-13th-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2017-08-03 Statement
    "statement-of-the-14th-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2017-11-14 Statement
    "statement-of-the-15th-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2018-02-13 Statement
    "statement-of-the-sixteenth-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2018-05-10 Statement
    "statement-of-the-seventeenth-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2018-05-18 Statement
    "statement-on-the-1st-meeting-of-the-ihr-emergency-committee-regarding-the-ebola-outbreak-in-2018",
    # 2018-08-15 Statement
    "statement-of-the-eighteenth-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2018-10-17 Statement
    "statement-on-the-meeting-of-the-ihr-emergency-committee-on-the-ebola-outbreak-in-drc",
    # 2018-11-30 Statement
    "statement-of-the-nineteenth-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2019-03-01 Statement
    "statement-of-the-twentieth-ihr-emergency-committee",
    # 2019-04-12 Statement
    "statement-on-the-meeting-of-the-international-health-regulations-(2005)-emergency-committee-for-ebola-virus-disease-in-the-democratic-republic-of-the-congo-on-12th-april-2019",
    # 2019-05-29 Statement
    "statement-of-the-twenty-first-ihr-emergency-committee",
    # 2019-06-13 Transcript
    "emergency-committee-press-conference---14-june-2019",
    # 2019-06-14 Statement, 2019-10-18 Statement
    "statement-on-the-meeting-of-the-international-health-regulations-(2005)-emergency-committee-for-ebola-virus-disease-in-the-democratic-republic-of-the-congo",
    # 2019-10-03 Statement
    "statement-of-the-twenty-second-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2019-10-19 Transcript
    "who-media-ebola-emergency-committee-full-presser",
    # 2020-01-07 Statement
    "statement-o-the-twenty-third-ihr-emergency-committee-regarding-the-international-spread-of-poliovirus",
    # 2020-01-23 Statement
    "statement-on-the-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-outbreak-of-novel-coronavirus-(2019-ncov)",
    # 2020-04-08 Statement
    "statement-of-the-twenty-fourth-ihr-emergency-committee",
    # 2020-04-14 Statement
    "emergency-committee-for-ebola-virus-disease-in-the-democratic-republic-of-the-congo-on-14-april-2020",
    # 2020-04-14 Statement
    "who-director-general-s-statement-on-ihr-emergency-committee-on-ebola-virus-disease-in-the-democratic-republic-of-the-congo",
    # 2020-05-01 Statement
    "statement-on-the-third-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-outbreak-of-coronavirus-disease-(covid-19)",
    # 2020-06-23 Statement
    "statement-of-the-25th-polio-ihr-emergency-committee",
    # 2020-08-01 Statement
    "statement-on-the-fourth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-outbreak-of-coronavirus-disease-(covid-19)",
    # 2020-08-01 News release
    "covid-19-emergency-committee-highlights-need-for-response-efforts-over-long-term",
    # 2020-10-22 Statement
    "statement-of-the-twenty-sixth-polio-ihr-emergency-committee",
    # 2020-10-30 News release
    "as-covid-19-spread-accelerates-ihr-emergency-committee-urges-focus-on-measures-that-work",
    # 2020-10-30 Statement
    "statement-on-the-fifth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2021-01-15 News release
    "emergency-committee-on-covid-19-advises-on-variants-vaccines",
    # 2021-01-15 Statement
    "statement-on-the-sixth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2021-02-19 Statement
    "statement-of-the-twenty-seventh-polio-ihr-emergency-committee",
    # 2021-04-19 Statement
    "statement-on-the-seventh-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2021-05-21 Statement
    "statement-following-the-twenty-eighth-ihr-emergency-committee-for-polio",
    # 2021-07-15 Statement
    "statement-on-the-eighth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2021-08-20 Statement
    "statement-of-the-twenty-ninth-polio-ihr-emergency-committee",
    # 2021-10-26 Statement
    "statement-on-the-ninth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2021-11-23 Statement
    "statement-of-the-thirtieth-polio-ihr-emergency-committee",
    # 2022-01-19 Statement
    "statement-on-the-tenth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2022-03-11 Statement
    "statement-of-the-thirty-first-polio-ihr-emergency-committee",
    # 2022-04-13 Statement
    "statement-on-the-eleventh-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2022-06-23 News release
    "ihr-emergency-committee-regarding-the-multi-country-outbreak-of-monkeypox",
    # 2022-06-24 Statement
    "statement-of-the-thirty-second-polio-ihr-emergency-committee",
    # 2022-06-25 Statement
    "meeting-of-the-international-health-regulations-(2005)-emergency-committee--regarding-the-multi-country-monkeypox-outbreak",
    # 2022-07-12 Statement
    "statement-on-the-twelfth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2022-10-18 Statement
    "statement-on-the-thirteenth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2022-11-01 Statement
    "third-meeting-of-the-international-health-regulations-(2005)-(ihr)-emergency-committee-regarding-the-multi-country-outbreak-of-monkeypox",
    # 2022-11-01 Statement
    "statement-of-the-thirty-third-polio-ihr-emergency-committee",
    # 2023-01-30 Statement
    "statement-on-the-fourteenth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-coronavirus-disease-(covid-19)-pandemic",
    # 2023-02-02 Statement
    "statement-of-the-thirty-fourth-polio-ihr-emergency-committee",
    # 2023-02-15 Statement
    "fourth-meeting-of-the-international-health-regulations-(2005)-(ihr)-emergency-committee-on-the-multi-country-outbreak-of-monkeypox-(mpox)",
    # 2023-05-12 Statement
    "statement-of-the-thirty-fifth-polio-ihr-emergency-committee",
    # 2023-08-25 Statement
    "statement-of-the-thirty-sixth-meeting-of-the-polio-ihr-emergency-committee",
    # 2023-12-22 Statement
    "statement-following-the-thirty-seventh-meeting-of-the-ihr-emergency-committee-for-polio",
    # 2024-04-08 Statement
    "statement-following-the-thirty-eighth-meeting-of-the-ihr-emergency-committee-for-polio",
    # 2024-08-13 Statement
    "statement-of-the-thirty-ninth-meeting-of-the-polio-ihr-emergency-committee",
    # 2024-08-19 Statement
    "first-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-upsurge-of-mpox-2024",
    # 2024-11-28 Statement
    "second-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-upsurge-of-mpox-2024",
    # 2024-12-03 Statement
    "statement-of-the-fortieth-meeting-of-the-polio-ihr-emergency-committee",
    # 2025-02-27 Statement
    "third-meeting-of-the-international-health-regulations-2005-emmergency-committee-regarding-the-upsurge-of-mpox-2024-temporary-recommendations",
    # 2025-03-17 Statement
    "third-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-upsurge-of-mpox-2024",
    # 2025-04-10 Statement
    "statement-of-the-forty-first-meeting-of-the-polio-ihr-emergency-committee",
    # 2025-06-09 Statement
    "fourth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-upsurge-of-mpox-2024-temporary-recommendations",
    # 2025-07-10 Statement
    "fourth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-upsurge-of-mpox-2024",
    # 2025-07-28 Statement
    "statement-of-the-forty-second-meeting-of-the-polio-ihr-emergency-committee",
    # 2025-10-30 Statement
    "fifth-meeting-of-the-international-health-regulations-(2005)-emergency-committee-regarding-the-upsurge-of-mpox-2024",
    # 2025-11-11 Statement
    "statement-of-the-forty-third-meeting-of-the-polio-ihr-emergency-committee",
    # 2026-03-04 Statement
    "statement-of-the-forty-fourth-meeting-of-the-polio-ihr-emergency-committee",
    # 2026-05-22 Statement
    "first-meeting-of-the-ihr-emergency-committee-regarding-the-epidemic-of-ebola-bundibugyo-virus-disease-in-the-democratic-republic-of-the-congo-and-uganda-2026-temporary-recommendations",
    # 2026-08-24 Statement
    "second-meeting-of-the-ihr-emergency-committee-on-the-epidemic-of-ebola-bundibugyo-virus-disease-in-the-democratic-republic-of-the-congo-temporary-recommendations",
    # 2026-08-25 Statement
    "statement-of-the-forty-fifth-meeting-of-the-polio-ihr-emergency-committee",
    # 2026-08-28 Statement
    "second-meeting-of-the-ihr-emergency-committee-on-the-epidemic-of-ebola-bundibugyo-virus-disease-in-the-democratic-republic-of-the-congo---meeting-report",
]
EMERGENCY_COMMITTEE_SPEECHES = [
    # 2019-04-12
    "ihr-emergency-committee-on-ebola-virus-disease-in-the-democratic-republic-of-congo-north-kivu",
    # 2019-06-14
    "ihr-emergency-committee-on-ebola-in-north-kivu-democratic-republic-of-the-congo",
    # 2019-10-18
    "ihr-emergency-committee-on-ebola-in-the-democratic-republic-of-the-congo",
    # 2020-01-22
    "who-director-general-s-statement-on-ihr-emergency-committee-on-novel-coronavirus",
    # 2020-01-23
    "who-director-general-s-statement-on-the-advice-of-the-ihr-emergency-committee-on-novel-coronavirus",
    # 2020-06-25
    "who-director-general-s-remarks-at-the-ihr-emergency-committee-on-ebola-virus-disease-in-the-democratic-republic-of-the-congo",
    # 2020-10-29
    "who-director-general-s-opening-remarks-at-the-5th-meeting-of-the-ihr-emergency-committee-on-covid-19",
    # 2021-01-14
    "who-director-general-s-opening-remarks-at-the-6th-meeting-of-the-ihr-emergency-committee-on-covid-19",
    # 2021-04-15
    "director-general-s-opening-remarks-at-7th-covid-19-emergency-committee",
    # 2021-07-14
    "who-director-general-s-opening-remarks-at-the-8th-meeting-of-the-ihr-emergency-committee-on-covid-19-14-july-2021",
    # 2021-10-22
    "who-director-general-s-opening-remarks-at-the-9th-meeting-of-the-ihr-emergency-committee-on-covid-19-22-october-2021",
    # 2022-01-13
    "director-general-s-opening-remarks-at-the-10th-meeting-of-the-ihr-emergency-committee-on-covid-19---13-january-2022",
    # 2022-04-11
    "who-director-general-s-opening-remarks-at-the-11th-meeting-of-the-emergency-committee-for-covid-19---11-april-2022",
    # 2022-06-23
    "who-director-general-s-opening-remarks-at-international-health-regulations-(2005)-emergency-committee-regarding-the-multi-country-monkeypox-outbreak---23-june-2022",
    # 2022-06-25
    "who-director-general-s-statement-on-the-report-of-the-meeting-of-the-international-health-regulations-(2005)-emergency-committee--regarding-the-multi-country-monkeypox-outbreak",
    # 2022-07-21
    "who-director-general-s-opening-remarks-at-second-meeting-of-the-ihr-emergency-committee-regarding-the-multi-country-outbreak-of-monkeypox---21-july-2022",
    # 2022-10-13
    "who-director-general-s-opening-remarks-at-the-13th-meeting-of-the-ihr-emergency-committee-on-covid-19-pandemic---13-october-2022",
    # 2022-10-20
    "who-director-general-s-opening-remarks-at-3rd-meeting-of-the-ihr-emergency-committee--multi-country-outbreak-of-monkeypox---20-october-2022",
    # 2023-01-27
    "who-director-general-s-opening-remarks-at-the-14th-meeting-of-the-ihr-emergency-committee-on-covid-19-pandemic---27-january-2023",
    # 2023-02-09
    "who-director-general-s-opening-remarks-at-4th-meeting-of-the-ihr-emergency-committee--multi-country-outbreak-of-mpox---9-february-2023",
    # 2023-05-04
    "who-director-general-s-opening-remarks-at-the-15th-meeting-of-the-ihr-emergency-committee-on-covid-19-pandemic-4-may-2023",
    # 2023-05-10
    "who-director-general-s-video-message-at-fifth-ihr-emergency-committee-meeting-for-the-multi-country-outbreak-of-mpox---10-may-2023",
    # 2024-08-14
    "who-director-general-s-opening-remarks-at-the-ihr-emergency-committee-meeting-regarding-the-upsurge-of-mpox-2024---14-august-2024",
    # 2025-06-05
    "who-director-general-s-opening-remarks-at-the-ihr-emergency-committee-meeting-regarding-the-upsurge-of-mpox-2024---5-june-2025",
    # 2025-09-04
    "who-director-general-s-opening-remarks-at-the-ihr-emergency-committee-regarding-the-upsurge-of-mpox-2024---4-september-2025",
    # 2026-05-19
    "who-director-general-s-opening-remarks-at-the-emergency-committee-on-ebola-epidemic-in-the-democratic-republic-of-the-congo-and-uganda---19-may-2026",
    # 2026-08-18
    "who-director-general-s-opening-remarks-at-the-second-ihr-emergency-committee-meeting-on-bundibugyo-virus-disease-epidemic-in-the-democratic-republic-of-the-congo---18-august-2026",
]

BACKFILL: dict[str, Any] = {
    "start_day": "2017-01-01",
    "end_day": "2026-08-31",
    "news_url_names": [*PHEIC_NEWS, *EMERGENCY_COMMITTEE_NEWS],
    "speech_url_names": [*PHEIC_SPEECHES, *EMERGENCY_COMMITTEE_SPEECHES],
    "pheic_url_names": [*PHEIC_NEWS, *PHEIC_SPEECHES],
}
