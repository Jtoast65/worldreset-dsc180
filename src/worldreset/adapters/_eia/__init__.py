"""Code several EIA Sources share; a "_" package is not a Source (see the registry).

- ``calendar``: U.S. federal holidays and business days (the release rules of the weekly reports);
- ``dnav``: the Excel layout of EIA's data browser files (``hist_xls/*.xls``, ``pswrgvwall.xls``);
- ``wpsr``: the Weekly Petroleum Status Report archive listing and its release days;
- ``wayback``: EIA's own capture of Wayback copies (decoded bytes, as its samples hold) and the
  first copy of each day its dating walks read; the rest is ``worldreset.adapters.wayback``;
- ``grid930``: the EIA-930 hourly and daily layouts.

``LICENSE_TAG`` is for EIA's own data, works of the U.S. Government. Prices EIA republishes from
others carry their owner's tag instead (``eia-crude-prices``: LSEG for the spot price, CME for
the futures).
"""

LICENSE_TAG = "us-eia:us-government-public-domain:cite-eia-as-source"
ZONE = "America/New_York"
