"""Schema-label crosswalk; preserve missing flags and never manufacture a count."""

from __future__ import annotations

import re
from datetime import date, timedelta

METRICS = ("current_week", "cumulative_ytd", "prior_year_ytd", "maximum_52_weeks")
FLAGS = {"-", "U", "N", "NN", "NP", "NC", "NA"}


class ParseError(ValueError):
    """Stable Gap reason code."""


def clean(value):
    return re.sub(r"\s+", " ", re.sub(r"[†‡§¶*]+", "", str(value))).strip()


def disease(value):
    text = clean(value).casefold().replace("idigenousis", "indigenous")
    text = re.sub(r"\s*,\s*", ", ", text)
    return text.strip(" ,")


def area(value):
    text = clean(value).upper().replace(".", "")
    return {
        "US RESIDENTS, EXCLUDING US TERRITORIES": "US RESIDENTS",
        "MIDDDLE ATLANTIC": "MIDDLE ATLANTIC",
        "MID ATLANTIC": "MIDDLE ATLANTIC",
        "E N CENTRAL": "EAST NORTH CENTRAL",
        "W N CENTRAL": "WEST NORTH CENTRAL",
        "S ATLANTIC": "SOUTH ATLANTIC",
        "E S CENTRAL": "EAST SOUTH CENTRAL",
        "W S CENTRAL": "WEST SOUTH CENTRAL",
        "EN CENTRAL": "EAST NORTH CENTRAL",
        "WN CENTRAL": "WEST NORTH CENTRAL",
        "ES CENTRAL": "EAST SOUTH CENTRAL",
        "WS CENTRAL": "WEST SOUTH CENTRAL",
        "DIST OF COL": "DISTRICT OF COLUMBIA",
        "AMER SAMOA": "AMERICAN SAMOA",
        "CNMI": "COMMONWEALTH OF NORTHERN MARIANA ISLANDS",
        "VIRGIN ISL": "US VIRGIN ISLANDS",
        "NEW YORK (EXCLUDING NEW YORK CITY)": "NEW YORK",
    }.get(text, text)


def week_start(year):
    # MMWR: Sunday start; week 1 has at least four days in the new year.
    jan4 = date(year, 1, 4)
    return jan4 - timedelta(days=(jan4.weekday() + 1) % 7)


def week_end(year, week):
    if not 1 <= week <= (week_start(year + 1) - week_start(year)).days // 7:
        raise ParseError("invalid_mmwr_week")
    return week_start(year) + timedelta(days=7 * week - 1)


def periods(start, end):
    for year in range(start.year - 1, end.year + 1):
        for week in range(1, (week_start(year + 1) - week_start(year)).days // 7 + 1):
            day = week_end(year, week)
            if start <= day <= end:
                yield year, week


def crosswalk(metadata, year):
    columns = metadata["columns"]
    fields = {c["fieldName"] for c in columns}
    if {"states", "year", "week", "label", "m1", "m2", "m3", "m4"} <= fields:
        return {
            "layout": "long",
            "year": "year",
            "week": "week",
            "area": "states",
            "disease": "label",
            "groups": {
                "": {
                    metric: {"value": f"m{i}", "flag": f"m{i}_flag"}
                    for metric, i in zip(METRICS, [1, 3, 4, 2])
                }
            },
        }
    if not {"mmwr_year", "mmwr_week"} <= fields:
        raise ParseError("unknown_schema")
    national = "disease" in fields and "reporting_area" not in fields
    groups = {}
    for c in columns:
        label = clean(c["name"])
        match = re.fullmatch(
            r"(?:(.*?),\s*)?(Current week|Previous 52 weeks? Max|Cum(?:ulative)?(?: YTD)?\s+(\d{4}))(,\s*flag)?",
            label,
            re.IGNORECASE,
        )
        if not match:
            continue
        prefix, measure, reference, flag = match.groups()
        key = disease(prefix or "")
        if not key and not national:
            raise ParseError("ambiguous_column_disease")
        if measure.lower().startswith("current"):
            metric = "current_week"
        elif measure.lower().startswith("previous"):
            metric = "maximum_52_weeks"
        elif int(reference) == year:
            metric = "cumulative_ytd"
        elif int(reference) == year - 1:
            metric = "prior_year_ytd"
        else:
            continue
        target = groups.setdefault(key, {}).setdefault(metric, {})
        part = "flag" if flag else "value"
        if part in target:
            raise ParseError("ambiguous_schema_crosswalk")
        target[part] = c["fieldName"]
    if not groups or any("current_week" not in g for g in groups.values()):
        raise ParseError("unknown_schema")
    return {
        "layout": "national" if national else "wide",
        "year": "mmwr_year",
        "week": "mmwr_week",
        "area": None if national else "reporting_area",
        "disease": "disease" if national else None,
        "groups": groups,
    }


def value_and_flag(row, mapping):
    if not mapping:
        return None, "not_in_schema"
    value = row.get(mapping.get("value"))
    flag = row.get(mapping.get("flag"), "")
    if flag not in FLAGS | {None, ""}:
        raise ParseError("unknown_missing_flag")
    if value is None or value == "":
        return None, flag or "missing"
    if value in FLAGS:
        if flag and flag != value:
            raise ParseError("conflicting_missing_flags")
        return None, value
    if not isinstance(value, str) or not re.fullmatch(r"\d+(?:\.0+)?", value):
        raise ParseError("invalid_count")
    if flag not in ("", None, "-"):
        raise ParseError("count_with_missing_flag")
    return int(value.split(".")[0]), flag or ""


def parse_row(row, mapping, dataset):
    try:
        year, week = int(row[mapping["year"]]), int(row[mapping["week"]])
        end = week_end(year, week)
        native_area = row[mapping["area"]] if mapping["area"] else "UNITED STATES"
        if not isinstance(native_area, str) or not native_area.strip():
            raise ParseError("missing_area")
    except (KeyError, TypeError, ValueError) as error:
        raise ParseError("invalid_row_identity") from error
    for label, metrics in mapping["groups"].items():
        native_disease = row.get(mapping["disease"]) if mapping["disease"] else label
        if not isinstance(native_disease, str) or not native_disease.strip():
            yield None, "missing_disease"
            continue
        try:
            values, flags = {}, {}
            for metric in METRICS:
                values[metric], flags[metric] = value_and_flag(row, metrics.get(metric))
            yield (
                {
                    "disease": disease(native_disease),
                    "area": area(native_area),
                    "year": year,
                    "mmwr_week": week,
                    "week_ending": end.isoformat(),
                    **values,
                    "flags": flags,
                    "provisional": True,
                    "original_schema": f"{mapping['layout']}-{year}:{dataset}",
                    "native_area": native_area,
                    "native_disease": native_disease,
                    "native_columns": metrics,
                },
                None,
            )
        except ParseError as error:
            yield None, str(error)
