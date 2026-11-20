"""Code both CBO projections archive Sources share (economic 51135, budget 51118).

``acquire`` captures each file's Wayback copies and its report's page through the shared Wayback
module; ``copies`` picks the copies to read from the listings; ``workbook`` reads a workbook's
cached values by its real layouts and fails closed; ``notes`` reads the repost notes;
``report_page`` reads the report's day; ``archive`` turns the copies of one file into versioned
Records.
"""

ZONE = "America/New_York"
# CBO's products are works of the U.S. federal government (17 U.S.C. 105): no copyright in the
# U.S.; CBO asks to be cited as the source.
LICENSE_TAG = "cbo:us-government-work-public-domain:cite-cbo"
