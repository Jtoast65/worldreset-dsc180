"""The header each scoped EPM table prints, and the labels EIA renamed (see README.md, "Selection and Raw captures").

``HEADERS``: per table, the labels its header rows give (the rows joined with " / ", a month and
year masked as ``<M>``), one tuple per layout EIA has used, after ``ALIASES``. A table whose set
of labels is not exactly one of these is a Gap: drift fails closed instead of starting new
logical keys. Read off every issue from january2017 to october2026.

``ALIASES``: per table, a label as EIA printed it before a rename -> the label it prints now.
A renamed column, row or section keeps its logical key, so its Vintages continue across the
rename. Renames, with the first issue printing the new name:

- february2017: "distributed" solar became "small scale" (1.1, 6.1, 6.1.A, 6.2.B);
- october2019: 6.7.A/B rebuilt: each capacity factor column gained a "Time Adjusted Capacity"
  twin and its group was renamed, and the section "Annual Factors" became "Annual Data". EIA
  restated the factors with time-adjusted capacity, so that issue reads as a revision of every
  factor. "Landfill Gas and Muncipal Solid Waste" and "Other Biomass Including Wood" have no
  single successor ("Other Biomass" and "Wood" split them differently); their keys end there;
- january2023: "Time Adjusted Capacity" gained "(MW)" (6.7.A/B/C);
- october2024: "Other Gas(es)" became "Other Fossil Gas" (1.1, 6.2.C, 6.7.B).
"""

from __future__ import annotations

_SECTORS = ("Residential", "Commercial", "Industrial", "Transportation", "All Sectors")
_STATE = "Census Division and State"
_NET_CHANGE = "Net Change in Capacity - Current Month and Prior Periods"
_OUTLOOK = "Changes in and Total Net Summer Capacity -- Outlook Based on Reports to EIA"
_UNITS = ("Year", "Month", "Entity ID", "Entity Name", "Plant Producer Type", "Plant Name", "Plant State",
          "Plant ID", "Generator ID", "Net Summer Capacity (MW)", "Technology", "Energy Source Code",
          "Prime Mover Code")
_UTILITY = "Generation at Utility Scale Facilities"
_SMALL_SCALE_11 = ("Small Scale Generation / Estimated Solar Photovoltaic",
                   "Net Generation From Utility and Small Scale Facilities / Estimated Total Solar Photovoltaic",
                   "Net Generation From Utility and Small Scale Facilities / Estimated Total Solar")
_SUMMER = "Summer Capacity at Utility Scale Facilities"
_FOSSIL_67 = ("Coal", "Natural Gas / Combined Cycle", "Natural Gas / Gas Turbine", "Natural Gas / Steam Turbine",
              "Natural Gas / Internal Combustion", "Petroleum / Steam Turbine", "Petroleum / Gas Turbine",
              "Petroleum / Internal Combustion")
_NON_FOSSIL_67 = ("Geothermal", "Hydroelectric", "Nuclear", "Other Biomass", "Other Fossil Gas",
                  "Solar / Photovoltaic", "Solar / Thermal", "Wind", "Wood")
_TAC = "Time Adjusted Capacity"


def _factors(groups: tuple[str, ...], factor: str = "Capacity Factor") -> tuple[str, ...]:
    """Each group's "Time Adjusted Capacity (MW)" and factor columns (6.7.x from october2019)."""
    return tuple(label for group in groups for label in (f"{group} / {_TAC} (MW)", f"{group} / {factor}"))


def _mw(*groups: str) -> dict[str, str]:
    """january2023: "<group> / Time Adjusted Capacity" -> "... (MW)"."""
    return {f"{group} / {_TAC}": f"{group} / {_TAC} (MW)" for group in groups}


HEADERS: dict[str, tuple[tuple[str, ...], ...]] = {
    "1.1": (("Period", *(f"{_UTILITY} / {source}" for source in (
        "Coal", "Petroleum Liquids", "Petroleum Coke", "Natural Gas", "Other Fossil Gas", "Nuclear",
        "Hydroelectric Conventional", "Solar", "Renewable Sources Excluding Hydroelectric and Solar",
        "Hydroelectric Pumped Storage", "Other", "Total Generation at Utility Scale Facilities")),
             *_SMALL_SCALE_11),),
    "5.3": (("Period", *_SECTORS),),
    "5.4.A": ((_STATE, *(f"{sector} / <M>" for sector in _SECTORS)),),
    "5.4.B": ((_STATE, *(f"{sector} / <M> YTD" for sector in _SECTORS)),),
    "5.6.A": ((_STATE, *(f"{sector} / <M>" for sector in _SECTORS)),),
    "5.6.B": ((_STATE, *(f"{sector} / <M> YTD" for sector in _SECTORS)),),
    "6.1": (("Technology", "Capacity Source", "As of End of <M> / Total In-Service Capacity",
             "Activity During <M> as Reported to EIA / Actual Capacity Additions",
             "Activity During <M> as Reported to EIA / Actual Capacity Reductions",
             f"{_NET_CHANGE} / Current Month", f"{_NET_CHANGE} / Year to Date", f"{_NET_CHANGE} / Past 12 Months",
             *(f"{_OUTLOOK} / Planned {change} / {window}"
               for change in ("Capacity Additions", "Capacity Reductions", "Net Change")
               for window in ("Next Month", "Next 12 Months")),
             f"{_OUTLOOK} / Planned Total Net Summer Capacity / At End of Next Month",
             f"{_OUTLOOK} / Planned Total Net Summer Capacity / At End of Next 12 Months"),),
    "6.1.A": (("Period", "Utility Solar Photovoltaic", "Estimated Small Scale Solar Photovoltaic",
               "Estimated Total Solar Photovoltaic"),),
    "6.1.B": (("Period", "Residential", "Commercial", "Industrial", "Total"),),
    "6.2.A": ((_STATE, *(f"{source} / <M>" for source in (
        "Renewable Sources", "Fossil Fuels", "Hydroelectric Pumped Storage", "Other Energy Storage", "Nuclear",
        "All Other Sources", "All Sources"))),),
    "6.2.B": ((_STATE, *(f"{_SUMMER} / {source} / <M>" for source in (
        "Wind", "Solar Photovoltaic", "Solar Thermal", "Conventional Hydroelectric", "Biomass Sources",
        "Geothermal", "Total Renewable Sources")),
               "Small Scale Capacity / Estimated Solar Photovoltaic / <M>",
               "Capacity From Utility and Small Scale Facilities / Estimated Total Solar Photovoltaic / <M>",
               "Capacity From Utility and Small Scale Facilities / Estimated Total Solar / <M>"),),
    "6.2.C": ((_STATE, *(f"{source} / <M>" for source in (
        "Natural Gas Fired Combined Cycle", "Natural Gas Fired Combustion Turbine", "Other Natural Gas", "Coal",
        "Petroleum Coke", "Petroleum Liquids", "Other Fossil Gas", "Total Fossil Fuels"))),),
    "6.3": (_UNITS,),
    "6.4": (_UNITS,),
    "6.5": ((*_UNITS, "Status", "Nameplate Capacity (MW)"),),
    "6.6": (_UNITS,),
    "6.7.A": (("Period", *(f"{group} / Capacity Factor" for group in _FOSSIL_67)),      # to september2019
              ("Year/Month", *_factors(_FOSSIL_67))),
    "6.7.B": (("Period", "Nuclear / Capacity Factor", "Hydroelectric / Capacity Factor", "Wind / Capacity Factor",
               "Solar / Photovoltaic / Capacity Factor", "Solar / Thermal / Capacity Factor",
               "Landfill Gas and Muncipal Solid Waste", "Other Biomass Including Wood",
               "Geothermal / Capacity Factor"),                                          # to september2019
              ("Year/Month", *_factors(_NON_FOSSIL_67))),
    "6.7.C": (("Year/Month", *_factors(("Battery", "Pumped Storage"), "Usage Factor")),),
}

ALIASES: dict[str, dict[str, str]] = {
    "1.1": {"Distributed Generation / Estimated Distributed Solar Photovoltaic Generation": _SMALL_SCALE_11[0],
            "Net Generation From Utility Scale Facilities and Distributed Generation / Estimated Total Solar "
            "Photovoltaic Generation": _SMALL_SCALE_11[1],
            "Net Generation From Utility Scale Facilities and Distributed Generation / Estimated Total Solar "
            "Generation": _SMALL_SCALE_11[2],
            f"{_UTILITY} / Other Gas": f"{_UTILITY} / Other Fossil Gas"},
    "6.1": {"Estimated Distributed Solar Photovoltaic | Distributed Facilities":          # a row
            "Estimated Small Scale Solar Photovoltaic | Small Scale Facilities"},
    "6.1.A": {"Estimated Distributed Solar Photovoltaic": "Estimated Small Scale Solar Photovoltaic"},
    "6.2.B": {"Distributed Capacity / Estimated Distributed Solar Photovoltaic Capacity / <M>":
              "Small Scale Capacity / Estimated Solar Photovoltaic / <M>",
              "Summer Capacity From Utility Scale Facilities and Distributed Capacity / Estimated Total Solar "
              "Photovoltaic Capacity / <M>":
              "Capacity From Utility and Small Scale Facilities / Estimated Total Solar Photovoltaic / <M>",
              "Summer Capacity From Utility Scale Facilities and Distributed Capacity / Estimated Total Solar "
              "Capacity / <M>": "Capacity From Utility and Small Scale Facilities / Estimated Total Solar / <M>"},
    "6.2.C": {"Other Gases / <M>": "Other Fossil Gas / <M>"},
    "6.7.A": {"Annual Factors": "Annual Data",                                              # a section
              "Coal": "Coal / Capacity Factor",
              "Natural Gas / Natural Gas Fired Combined Cycle": "Natural Gas / Combined Cycle / Capacity Factor",
              "Natural Gas / Natural Gas Fired Combustion Turbine": "Natural Gas / Gas Turbine / Capacity Factor",
              "Natural Gas / Steam Turbine": "Natural Gas / Steam Turbine / Capacity Factor",
              "Natural Gas / Internal Combustion Engine": "Natural Gas / Internal Combustion / Capacity Factor",
              "Petroleum / Steam Turbine": "Petroleum / Steam Turbine / Capacity Factor",
              "Petroleum / Petroleum Liquids Fired Combustion Turbine": "Petroleum / Gas Turbine / Capacity Factor",
              "Petroleum / Internal Combustion Engine": "Petroleum / Internal Combustion / Capacity Factor",
              **_mw(*_FOSSIL_67)},
    "6.7.B": {"Annual Factors": "Annual Data",                                              # a section
              "Nuclear": "Nuclear / Capacity Factor", "Conventional Hydropower": "Hydroelectric / Capacity Factor",
              "Wind": "Wind / Capacity Factor", "Solar Photovoltaic": "Solar / Photovoltaic / Capacity Factor",
              "Solar Thermal": "Solar / Thermal / Capacity Factor", "Geothermal": "Geothermal / Capacity Factor",
              **_mw(*_NON_FOSSIL_67),
              f"Other Gas / {_TAC}": f"Other Fossil Gas / {_TAC} (MW)",
              f"Other Gas / {_TAC} (MW)": f"Other Fossil Gas / {_TAC} (MW)",
              "Other Gas / Capacity Factor": "Other Fossil Gas / Capacity Factor"},
    "6.7.C": _mw("Battery", "Pumped Storage"),
}
