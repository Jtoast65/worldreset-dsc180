"""The CBO archive's shared pieces: complete copies, data page URLs and repost notes."""

from __future__ import annotations

import gzip
from datetime import date

from cbo_workbooks import budget_book

from worldreset.adapters._cbo.notes import read_notes
from worldreset.adapters._cbo.wayback import body, complete, data_page_files


def test_a_copy_counts_only_when_it_parses_to_its_end() -> None:
    whole = budget_book()
    assert complete(whole, "xlsx") and complete(gzip.compress(whole), "xlsx")
    assert body(gzip.compress(whole)) == whole
    assert not complete(whole[:1024], "xlsx")            # cut like the 1 MiB copies
    assert complete(b"<html><body>x</body></html>\n", "html")
    assert not complete(b"<html><body>cut", "html")


def test_data_page_urls_are_read_from_the_copy() -> None:
    html = ('<a href="/web/20190915000000/https://www.cbo.gov/system/files/2019-08/51118-2019-08-budgetprojections.xlsx">'
            '<a href="https://web.archive.org/web/20190915000000id_/https://www.cbo.gov/system/files?file=2018-07/'
            '51118-2018-04-budgetprojections.xlsx&amp;x=1"><a href="/about/overview">')
    assert data_page_files(html.replace('href="/web/', 'href="https://web.archive.org/web/')) == [
        "https://www.cbo.gov/system/files/2019-08/51118-2019-08-budgetprojections.xlsx",
        "https://www.cbo.gov/system/files?file=2018-07/51118-2018-04-budgetprojections.xlsx&x=1"]


def test_repost_notes() -> None:
    notes = read_notes(["Tables 1-1, 1-2, A-1 and 1-4 corrected Feb 4",
                        "On September 24, 2019, CBO reposted the file again.",
                        "Data released January 28, 2020."], date(2020, 1, 28))
    assert [(n.day, n.tables) for n in notes] == [
        (date(2020, 2, 4), frozenset({"1-1", "1-2", "A-1", "1-4"}))]
    later = read_notes(["On September 24, 2019, CBO reposted the file again."], date(2019, 8, 21))
    assert [(n.day, n.tables) for n in later] == [(date(2019, 9, 24), None)]


def test_a_gzip_page_and_wayback_relative_links_are_read() -> None:
    from worldreset.adapters._cbo.wayback import page_text
    html = '<a href=/web/20191002000000/https://www.cbo.gov/system/files/2019-08/51118-2019-08-budgetprojections.xlsx>'
    assert data_page_files(page_text(gzip.compress(html.encode()))) == [
        "https://www.cbo.gov/system/files/2019-08/51118-2019-08-budgetprojections.xlsx"]
