"""Code both CBO projections archive Sources share (economic 51135, budget 51118).

``wayback`` captures the first Wayback copy of each file with its response headers; ``workbook``
reads a workbook's cached values through fixed templates that fail closed; ``notes`` reads the
repost notes; ``archive`` turns the captures of one file into versioned Records.
"""

ZONE = "America/New_York"
# CBO's products are works of the U.S. federal government (17 U.S.C. 105): no copyright in the
# U.S.; CBO asks to be cited as the source.
LICENSE_TAG = "cbo:us-government-work-public-domain:cite-cbo"
DATA_PAGE_URL = "https://www.cbo.gov/data/budget-economic-data"
