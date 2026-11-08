"""Code several EIA Sources share; a "_" package is not a Source (see the registry).

- ``calendar``: U.S. federal holidays and business days (the release rules of the weekly reports);
- ``dnav``: the Excel layout of EIA's data browser files (``hist_xls/*.xls``, ``pswrgvwall.xls``);
- ``wpsr``: the Weekly Petroleum Status Report archive listing and its release days.

Every EIA Source carries the same license tag: EIA's data are works of the U.S. Government.
"""

LICENSE_TAG = "us-eia:us-government-public-domain:cite-eia-as-source"
ZONE = "America/New_York"
