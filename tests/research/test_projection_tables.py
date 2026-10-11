"""Record-local projection: table rows, sections without contents lists, snippets, notes.

Table rows keep their cell boundaries ("| a | b"), but the words BM25 ranks must be
exactly those of the flat text: every case below compares the token stream with the
same document rendered as plain running text.
"""

from __future__ import annotations

from datetime import UTC, datetime

from worldreset.core.models import AvailabilityEvidence, Record
from worldreset.research.lexical_index import tokens
from worldreset.research.projection import (
    ROW_WIDTH,
    amendment_note,
    best_hit,
    line_at,
    project,
    section_lines,
    shape_of,
    snippet,
    source_url,
    structured_data,
    wrap_lines,
)

WHEN = datetime(2025, 1, 15, tzinfo=UTC)


def filing(html: str, *, source: str = "fixture-amended-filing") -> Record:
    """An HTML document of ``source`` (by default the filing fixture of tests/fixture_sources),
    under the body field its payload shape declares."""
    return Record(f"{source}:x", source, "fixture", "x", "x", 1, WHEN,
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"),
                  "primary_filing_html", {shape_of(source).body_field: html}, {}, "fixture")


INCOME = ("<p>Tesla, Inc.</p><p>Consolidated Statements of Operations</p>"
          "<p>(in millions, except per share data)</p><table>"
          "<tr><td></td><td colspan=3>Year Ended December 31,</td></tr>"
          "<tr><td>(Dollars in millions)</td><td></td><td>2025</td><td></td><td>2024</td>"
          "<td></td><td>$</td><td></td><td>%</td></tr>"
          "<tr><td>Automotive sales</td><td>$</td><td>65,821</td><td>$</td><td>72,480</td>"
          "<td>$</td><td>(6,659</td><td>)</td><td>(9</td><td>)</td><td>%</td></tr>"
          "<tr><td>Total revenues</td><td>$</td><td>94,827</td><td></td><td>97,690</td>"
          "<td>$</td><td>—</td><td>2023</td><td>%</td></tr></table>"
          "<p>Revenue fell in 2025.</p>")


def test_table_rows_keep_cells_and_the_flat_token_stream():
    text = project(filing(INCOME)).text
    rows = [line for line in text.split("\n") if line.startswith("| ")]
    assert rows == [
        "| Year Ended December 31,",
        "| (Dollars in millions) | 2025 | 2024 | $ | %",          # a "$" heading a column stays
        "| Automotive sales | 65,821 | 72,480 | (6,659) | (9)%",   # currency signs go, ")" "%" close
        "| Total revenues | 94,827 | 97,690 | — | 2023 | %",       # a year never absorbs "%"
    ]
    flat = ("Tesla, Inc. Consolidated Statements of Operations (in millions, except per share data) "
            "Year Ended December 31, (Dollars in millions) 2025 2024 $ % Automotive sales $ 65,821 $ "
            "72,480 $ (6,659 ) (9 ) % Total revenues $ 94,827 97,690 $ — 2023 % Revenue fell in 2025.")
    assert tokens(text) == tokens(flat)


def test_nested_tables_stray_text_and_unclosed_cells_keep_every_word():
    html = ("<p>Before</p><table><tr><td>outer<table><tr><td>inner one</td><td>inner two</td></tr>"
            "</table>after</td><td>b</td>stray<td>c</td></tr><tr><td>open cell<td>next"
            "</table><div style='display:none'>hidden</div><p>tail</p>")
    projection = project(filing(html))
    assert projection.text.split("\n") == [
        "Before", "| outer inner one inner two after | bstray | c", "| open cell | next", "tail"]
    assert tokens(projection.text) == tokens("Before outer inner one inner two after bstray c "
                                             "open cell next tail")
    # One span per top-level table; it ends with that table's last row.
    (start, end), = projection.table_spans
    assert projection.text[start:end] == "| outer inner one inner two after | bstray | c\n| open cell | next"


def test_rows_stay_one_line_and_long_rows_never_continue_with_a_bar():
    short = "| Total | " + " | ".join(f"{i},000" for i in range(40))           # ~300 characters
    long = "| Note | " + " | ".join("word " * 3 for _ in range(60))              # > ROW_WIDTH
    lines = wrap_lines(short + "\n" + long)
    assert lines[0][1] == short and len(short) <= ROW_WIDTH
    assert all(len(text) <= 100 and not text.startswith("|") for _, text in lines[2:])


TOC_10Q = ("<p>FORM 10-Q</p><table>"
           "<tr><td>PART I.</td><td>FINANCIAL INFORMATION</td></tr>"
           "<tr><td>Item 1.</td><td>Financial Statements</td><td>4</td></tr>"
           "<tr><td>Item 2.</td><td>Management's Discussion</td><td>20</td></tr>"
           "<tr><td>PART II.</td><td>OTHER INFORMATION</td></tr>"
           "<tr><td>Item 1.</td><td>Legal Proceedings</td><td>30</td></tr></table>"
           "<div><a href='#toc'>Table of Contents</a></div>"
           "<div>PART I. FINANCIAL INFORMATION</div><div>ITEM 1. FINANCIAL STATEMENTS</div>"
           + "<p>Balance sheet text.</p>" * 6 +
           "<div><a href='#toc'>Table of Contents</a></div>"
           "<div>ITEM 2. MANAGEMENT'S DISCUSSION AND ANALYSIS</div>" + "<p>Discussion.</p>" * 6 +
           "<div><a href='#toc'>Table of Contents</a></div>"
           "<div>PART II. OTHER INFORMATION</div><div>ITEM 1. LEGAL PROCEEDINGS</div><p>None.</p>"
           "<div>ITEM 1A. RISK FACTORS</div><p>None.</p><div>ITEM 6. EXHIBITS</div><p>Listed.</p>")


def test_sections_drop_contents_lists_and_page_back_links_but_keep_short_body_sections():
    projection = project(filing(TOC_10Q))
    titles = [title for title, _ in section_lines(projection, wrap_lines(projection.text))]
    assert titles == ["Introduction", "PART I. FINANCIAL INFORMATION", "ITEM 1. FINANCIAL STATEMENTS",
                      "ITEM 2. MANAGEMENT'S DISCUSSION AND ANALYSIS", "PART II. OTHER INFORMATION",
                      "ITEM 1. LEGAL PROCEEDINGS", "ITEM 1A. RISK FACTORS", "ITEM 6. EXHIBITS"]


def test_snippet_shows_the_table_header_and_separates_source_lines():
    projection = project(filing(INCOME))
    lines = wrap_lines(projection.text)
    hit = best_hit(projection.text, tokens("total revenues"))
    number = line_at(lines, hit[0])
    assert lines[number][1].startswith("| Total revenues")
    assert snippet(projection, lines, number) == (
        "…| Year Ended December 31, / | (Dollars in millions) | 2025 | 2024 | $ | % / … / "
        "| Total revenues | 94,827 | 97,690 | — | 2023 | % / Revenue fell in 2025.")
    # Outside a table: source lines joined by " / ", a wrapped line by a space.
    prose = project(filing("<p>" + "alpha " * 30 + "</p><p>beta</p>"))
    prose_lines = wrap_lines(prose.text)
    assert snippet(prose, prose_lines, 0) == ("alpha " * 30).strip() + " / beta"


def test_amendment_note_prefers_the_sentence_that_states_the_purpose():
    html = ("<p>FORM 10-K/A</p><p><b>EXPLANATORY NOTE</b></p>"
            "<p>On January 29, 2026, Example Corp. (the “Company”) filed its Annual Report on "
            "Form 10-K (the “Original Form 10-K”). The Original Form 10-K omitted Part III.</p>"
            "<p>Accordingly, this Amendment No. 1 (this “Amendment”) is being filed solely to:</p>"
            "<table><tr><td>·</td><td>amend Part III, Items 10, 11, 12, 13 and 14;</td></tr></table>"
            "<p>This Amendment does not otherwise change the Original Form 10-K.</p>"
            "<div>PART III</div><p>Directors.</p>")
    # Not the first sentence (it only restates the original filing): the purpose, with the
    # defined-term parentheses and the leading "Accordingly," removed.
    assert amendment_note(project(filing(html))) == (
        "This Amendment No. 1 is being filed solely to: · amend Part III, Items 10, 11, 12, 13 and 14; "
        "This Amendment does not otherwise change the Original Form 10-K.")
    long = html.replace("amend Part III", "amend Part III " + "and other items " * 20)
    note = amendment_note(project(filing(long)))
    assert len(note) <= 200 and note.endswith("…") and note.startswith("This Amendment No. 1 is being")
    assert amendment_note(project(filing("<p>No note here.</p>"))) is None


def wiki(text: str) -> Record:
    return Record("fixture-wiki-revisions:x", "fixture-wiki-revisions", "fixture", "x", "x", 1, WHEN,
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"),
                  "wikitext_revision", {"wikitext": text}, {}, "fixture")


def test_contents_rules_touch_only_filing_headings():
    # A wiki page repeats subsection titles under different parents; none is a contents entry.
    page = "\n".join(["Lead.", "== Preparations ==", "=== Mexico ===", "Short.", "=== Cuba ===", "Short.",
                      "=== Florida ===", "Long. " * 50, "== Impact ==", "=== Mexico ===", "More text. " * 3,
                      "=== Cuba ===", "More. " * 4, "=== Florida ===", "More. " * 5])
    projection = project(wiki(page))
    assert [title for title, _ in section_lines(projection, wrap_lines(projection.text))] == [
        "Introduction", "Preparations", "Mexico", "Cuba", "Florida", "Impact", "Mexico", "Cuba", "Florida"]
    # Repeated <h2> titles outside a filing's item structure stay too.
    post = project(filing("<p>Answer.</p><h2>Update</h2><p>One.</p><h2>Why it works</h2><p>Two.</p>"
                          "<h2>Update</h2><p>Three.</p>", source="fixture-amended-filing"))
    titles = [title for title, _ in section_lines(post, wrap_lines(post.text))]
    assert titles == ["Introduction", "Update", "Why it works", "Update"]


def test_a_trailing_cross_reference_index_does_not_hide_short_body_items():
    body = ("<div>PART I</div><div>ITEM 1. BUSINESS</div>" + "<p>We make things.</p>" * 5
            + "<div>ITEM 1B. UNRESOLVED STAFF COMMENTS</div><p>None.</p>"
            + "<div>ITEM 2. PROPERTIES</div><p>Austin.</p><div>ITEM 3. LEGAL PROCEEDINGS</div><p>None.</p>"
            + "<div>ITEM 4. MINE SAFETY DISCLOSURES</div><p>None.</p><div>PART II</div>"
            + "<div>ITEM 5. MARKET</div>" + "<p>Shares trade.</p>" * 5)
    index = ("<p>Cross-reference index</p><table><tr><td>PART I.</td></tr>"
             "<tr><td>Item 1.</td><td>Business</td><td>4</td></tr>"
             "<tr><td>Item 1B.</td><td>Unresolved Staff Comments</td><td>9</td></tr>"
             "<tr><td>Item 2.</td><td>Properties</td><td>9</td></tr>"
             "<tr><td>Item 3.</td><td>Legal Proceedings</td><td>10</td></tr>"
             "<tr><td>Item 4.</td><td>Mine Safety Disclosures</td><td>10</td></tr></table>")
    projection = project(filing("<p>FORM 10-K</p>" + body + index))
    assert [title for title, _ in section_lines(projection, wrap_lines(projection.text))] == [
        "Introduction", "PART I", "ITEM 1. BUSINESS", "ITEM 1B. UNRESOLVED STAFF COMMENTS",
        "ITEM 2. PROPERTIES", "ITEM 3. LEGAL PROCEEDINGS", "ITEM 4. MINE SAFETY DISCLOSURES", "PART II",
        "ITEM 5. MARKET"]


def test_every_flat_text_break_still_separates_words():
    # Shapes that once ran words together: a marker character in text, a stray </tr>, an
    # empty nested table, a break inside a cell before text that reopens it, an empty row.
    for html, words in [
        ("<p>abc\x02def ghi\x03jkl</p>", "abc def ghi jkl"),
        ("<table>x y</tr>x y</table>", "x y x y"),
        ("<table><tr><td>Revenue<table><tr><td>&nbsp;</td></tr></table>growth</td></tr></table>",
         "Revenue growth"),
        ("<table><tr>2025<li></th>94,827</table>", "2025 94,827"),
        ("<table>x<tr><td></td></tr>y</table>", "x y"),
    ]:
        assert tokens(project(filing(html)).text) == tokens(words), html


def test_line_breaks_inside_html_text_are_spaces_except_in_pre():
    text = project(filing("<p>On January 29, 2026, Tesla, Inc. (“Tesla,”\nthe “Company”) filed."
                          "</p><pre>line one\nline two</pre>")).text
    assert text.split("\n") == ["On January 29, 2026, Tesla, Inc. (“Tesla,” the “Company”) filed.",
                                "line one", "line two"]


def test_amendment_note_takes_the_purpose_and_the_sentence_that_bounds_it():
    def note(paragraphs: str) -> str:
        return amendment_note(project(filing(f"<p>FORM 10-K/A</p><div>EXPLANATORY NOTE</div>{paragraphs}"
                                             "<div>PART III</div><p>Directors.</p>")))

    # A generic opening that only says it amends the original loses to the stated purpose.
    assert note("<p>This Amendment No. 1 on Form 10-K/A amends the Annual Report on Form 10-K of Example "
                "Corp. for 2024, originally filed on March 1, 2025. We are filing this Amendment to restate "
                "our consolidated financial statements to correct an error in revenue recognition.</p>") == (
        "We are filing this Amendment to restate our consolidated financial statements to correct an error "
        "in revenue recognition.")
    # "Part I." and "U.S." end a sentence when a usual opener follows.
    assert note("<p>The Company operates mainly in the U.S. This Amendment No. 1 is being filed solely to "
                "furnish Exhibit 97.</p>") == "This Amendment No. 1 is being filed solely to furnish Exhibit 97."
    # The sentence that bounds the scope follows the purpose, within NOTE_CHARS.
    bounded = note("<p>This Amendment No. 1 (this “Amendment”) is being filed solely to: amend Part III, "
                   "Items 10, 11, 12, 13 and 14 of the Original Form 10-K to include the information required "
                   "by such Items; and delete a reference on the cover page.</p><p>This Amendment does not "
                   "otherwise change or update any of the disclosures set forth in the Original Form 10-K.</p>")
    assert len(bounded) <= 200 and bounded.startswith("This Amendment No. 1 is being filed solely to: amend Part III")
    assert "This Amendment does not otherwise change or update any of the disclosures" in bounded


SHORT_BODY = ("<div>PART I</div><div>ITEM 1. BUSINESS</div>" + "<p>We design robots for many customers.</p>" * 8
              + "<div>ITEM 1B. UNRESOLVED STAFF COMMENTS</div><p>None.</p>"
              + "<div>ITEM 3. LEGAL PROCEEDINGS</div><p>None.</p><div>ITEM 4. MINE SAFETY DISCLOSURES</div>"
              + "<p>Not applicable.</p><div>PART III</div><div>ITEM 10. DIRECTORS</div><p>See the proxy.</p>"
              + "<div>ITEM 11. EXECUTIVE COMPENSATION</div><p>See the proxy.</p><div>SIGNATURES</div><p>Signed.</p>")
BODY_TITLES = ["PART I", "ITEM 1. BUSINESS", "ITEM 1B. UNRESOLVED STAFF COMMENTS", "ITEM 3. LEGAL PROCEEDINGS",
               "ITEM 4. MINE SAFETY DISCLOSURES", "PART III", "ITEM 10. DIRECTORS",
               "ITEM 11. EXECUTIVE COMPENSATION", "SIGNATURES"]
ENTRIES = [("PART I.",), ("Item 1.", "Business"), ("Item 1B.", "Unresolved Staff Comments"),
           ("Item 3.", "Legal Proceedings"), ("Item 4.", "Mine Safety Disclosures"), ("PART III.",),
           ("Item 10.", "Directors"), ("Item 11.", "Executive Compensation")]


def test_contents_lists_and_indexes_of_many_shapes_leave_every_body_section():
    pages = ["4-5, 7-14", "26-33", "Not applicable", "34", "None", "(a)", "(a)", "(a)"]
    rows = [entry + ((pages[i],) if len(entry) > 1 else ()) for i, entry in enumerate(ENTRIES)]
    as_table = "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows) + "</table>"
    as_divs = "".join("<div>" + " ".join(row) + "</div>" for row in rows)
    plain_divs = "".join("<div>" + " ".join(entry) + "</div>" for entry in ENTRIES)
    boilerplate = "<p>" + "Forward-looking statements involve risks and uncertainties. " * 20 + "</p>"
    unpaged_table = "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in entry) + "</tr>"
                                        for entry in ENTRIES) + "</table>"
    no_part_rows = "".join("<div>" + " ".join(row) + "</div>" for row in rows if len(row) > 1)
    terse_body = SHORT_BODY.replace("None.", "None").replace("Not applicable.", "Not applicable")
    # Body Items laid out as one-row tables ("| ITEM 1. | BUSINESS").
    tabled_body = SHORT_BODY
    for title in BODY_TITLES:
        if title.startswith("ITEM"):
            label, rest = title.split(". ", 1)
            tabled_body = tabled_body.replace(f"<div>{title}</div>",
                                              f"<table><tr><td>{label}.</td><td>{rest}</td></tr></table>")
    for name, html in {
        "trailing index table with page ranges and n.a.": SHORT_BODY + "<p>Cross-Reference Index</p>" + as_table,
        "trailing index as lines with page references": SHORT_BODY + "<p>Cross-Reference Index</p>" + as_divs,
        "contents as lines without page numbers": plain_divs + SHORT_BODY,
        "contents as lines, boilerplate before the body": plain_divs + "<div>Signatures</div>" + boilerplate + SHORT_BODY,
        "contents as lines, answers without a final period": plain_divs + terse_body,
        "trailing index table without page numbers": SHORT_BODY + "<p>Cross-Reference Index</p>" + unpaged_table,
        "trailing index as lines without Part rows": SHORT_BODY + "<p>Cross-Reference Index</p>" + no_part_rows,
        "body Items as one-row tables, trailing index table": tabled_body + "<p>Cross-Reference Index</p>" + as_table,
    }.items():
        projection = project(filing("<p>FORM 10-K</p>" + html))
        titles = [title for title, _ in section_lines(projection, wrap_lines(projection.text))]
        assert titles == ["Introduction", *BODY_TITLES], name


def test_a_contents_entry_never_becomes_the_amendment_note():
    html = ("<p>FORM 10-K/A</p><div>Explanatory Note 1</div><div>PART III 2</div><div>Item 10. Directors 2</div>"
            "<div>EXPLANATORY NOTE</div><p>This Amendment No. 1 is being filed solely to include the Part III "
            "information.</p><div>PART III</div><div>ITEM 10. DIRECTORS</div><p>Our directors.</p>")
    assert amendment_note(project(filing(html))) == (
        "This Amendment No. 1 is being filed solely to include the Part III information.")


def test_an_unreadable_marked_section_is_skipped_not_fatal():
    assert project(filing("<p>before</p><![foo[x]]><p>after</p><![ y")).text.split("\n")[:2] == ["before", "after"]


# --- Contents lists of more shapes (review rounds 3 and 4) -------------------------------------

LONG = "<p>" + "We design and sell automation systems to many customers worldwide. " * 10 + "</p>"


def divs(*lines: str) -> str:
    return "".join(f"<div>{line}</div>" for line in lines)


def titles_of(html: str) -> list[str]:
    projection = project(filing(html))
    return [title for title, _ in section_lines(projection, wrap_lines(projection.text))]


def annual_report(*, tag: str = "div", sub: str | None = None, short: str = "None.", na: str = "Not applicable.",
                  part3: str = "See our proxy statement.") -> tuple[str, list[str]]:
    """A 10-K body and the titles of its sections. ``tag`` marks up the Items, ``sub`` a
    sub-heading under each long Item ("Overview" ...); the rest are the short Items' answers."""
    def part(title: str) -> tuple[str, list[str]]:
        return f"<div>{title}</div>", [title]

    def long_item(title: str, subtitle: str) -> tuple[str, list[str]]:
        if sub:
            return f"<{tag}>{title}</{tag}><{sub}>{subtitle}</{sub}>" + LONG, [title, subtitle]
        return f"<{tag}>{title}</{tag}>" + LONG, [title]

    def short_item(title: str, answer: str) -> tuple[str, list[str]]:
        return f"<{tag}>{title}</{tag}><p>{answer}</p>", [title]

    pieces = [part("PART I"), long_item("ITEM 1. BUSINESS", "Overview"),
              long_item("ITEM 1A. RISK FACTORS", "Summary"), short_item("ITEM 1B. UNRESOLVED STAFF COMMENTS", short),
              long_item("ITEM 2. PROPERTIES", "Facilities"), short_item("ITEM 3. LEGAL PROCEEDINGS", short),
              short_item("ITEM 4. MINE SAFETY DISCLOSURES", na), part("PART II"),
              long_item("ITEM 5. MARKET FOR REGISTRANT'S COMMON EQUITY", "Market Information"),
              long_item("ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS", "Results of Operations"), part("PART III"),
              short_item("ITEM 10. DIRECTORS AND CORPORATE GOVERNANCE", part3),
              short_item("ITEM 11. EXECUTIVE COMPENSATION", part3),
              ("<div>SIGNATURES</div><p>Pursuant to the requirements of the Act, the report was signed.</p>",
               ["SIGNATURES"])]
    return "".join(html for html, _ in pieces), [title for _, titles in pieces for title in titles]


CONTENTS = ["Part I", "Item 1. Business", "Item 1A. Risk Factors", "Item 1B. Unresolved Staff Comments",
            "Item 2. Properties", "Item 3. Legal Proceedings", "Item 4. Mine Safety Disclosures", "Part II",
            "Item 5. Market for Registrant's Common Equity", "Item 7. Management's Discussion and Analysis",
            "Part III", "Item 10. Directors and Corporate Governance", "Item 11. Executive Compensation", "Signatures"]
TERSE = {"short": "None", "na": "Not applicable", "part3": "Incorporated by reference to our 2026 Proxy Statement"}


def test_plain_contents_lists_never_take_the_place_of_body_headings():
    split = "".join(divs(entry.split(". ", 1)[0] + ".", entry.split(". ", 1)[1], str(i + 3))
                    if entry.startswith("Item") else divs(entry) for i, entry in enumerate(CONTENTS))
    own_title_line = divs("Part I", "Item 1.", "Business", "Item 1A.", "Risk Factors", "Part II", "Item 7.",
                          "Management's Discussion and Analysis", "Part III", "Item 10.",
                          "Directors and Corporate Governance", "Signatures")
    paged_items = divs(*[entry if entry.startswith(("Part", "Sign")) else f"{entry} {4 * i + 3}"
                         for i, entry in enumerate(CONTENTS)])
    no_parts = divs(*[entry for entry in CONTENTS if not entry.startswith("Part")])
    index = "<p>Form 10-K Cross-Reference Index</p>" + divs(
        "Part I", "Item 1. Business 4-12", "Item 1B. Unresolved Staff Comments None", "Item 3. Legal Proceedings None",
        "Part II", "Item 7. Management's Discussion and Analysis 30-45", "Part III",
        "Item 10. Directors and Corporate Governance (a)")
    for name, front, options, back in [
        ("no page numbers; <h2> Items with <h3> sub-headings", divs(*CONTENTS), {"tag": "h2", "sub": "h3"}, ""),
        ("no page numbers; answers without a final period", divs(*CONTENTS), TERSE, ""),
        ("no page numbers; answers in capitals", divs(*CONTENTS),
         {"short": "NONE.", "na": "NOT APPLICABLE.", "part3": "INCORPORATED BY REFERENCE."}, ""),
        ("label, title and page number each on its own line", split, {}, ""),
        ("a title line of its own under its Item label", own_title_line, {}, ""),
        ("page numbers on Items only, not on Part rows", paged_items, {}, ""),
        ("no Part rows", no_parts, TERSE, ""),
        ("a trailing plain index with Part rows, None and page ranges", divs(*CONTENTS), {}, index),
        ("the same with answers without a final period", divs(*CONTENTS), TERSE, index),
    ]:
        body, titles = annual_report(**options)
        assert titles_of("<p>FORM 10-K</p>" + front + body + back) == ["Introduction", *titles], name


def test_a_quarterly_report_keeps_both_item_1s_after_a_plain_contents_list():
    contents = divs("Part I. Financial Information", "Item 1. Financial Statements",
                    "Item 2. Management's Discussion and Analysis", "Item 4. Controls and Procedures",
                    "Part II. Other Information", "Item 1. Legal Proceedings", "Item 1A. Risk Factors",
                    "Item 5. Other Information", "Item 6. Exhibits", "Signatures")
    titles = ["PART I. FINANCIAL INFORMATION", "ITEM 1. FINANCIAL STATEMENTS",
              "ITEM 2. MANAGEMENT'S DISCUSSION AND ANALYSIS", "ITEM 4. CONTROLS AND PROCEDURES",
              "PART II. OTHER INFORMATION", "ITEM 1. LEGAL PROCEEDINGS", "ITEM 1A. RISK FACTORS",
              "ITEM 5. OTHER INFORMATION", "ITEM 6. EXHIBITS", "SIGNATURES"]
    answered = {"ITEM 1. LEGAL PROCEEDINGS", "ITEM 1A. RISK FACTORS", "ITEM 5. OTHER INFORMATION"}
    body = "".join(f"<div>{title}</div>" + ("" if title.startswith("PART") else "<p>None</p>" if title in answered
                                            else LONG) for title in titles)
    assert titles_of("<p>FORM 10-Q</p>" + contents + body) == ["Introduction", *titles]


def test_body_headings_that_end_like_page_references_stay_without_a_contents_list():
    # A year, "PART 2", a roman word, "(a)", "Q4" or "see Note 15" at the end of a heading is
    # not a page number unless a contents list corroborates it.
    titles = ["PART I", "ITEM 1. BUSINESS FOR 2025", "ITEM 5. MARKET FOR COMMON EQUITY 2025 AND 2024",
              "ITEM 8. FINANCIAL STATEMENTS - PART 2", "Item 9C. Disclosure regarding foreign jurisdictions, section ii",
              "ITEM 15. EXHIBITS (a)", "Item 16. Form 10-K summary for Q4"]
    html = "".join(f"<div>{title}</div>" + ("" if title == "PART I" else LONG) for title in titles)
    inline = "<p>ITEM 3. LEGAL PROCEEDINGS For a description of our legal proceedings, see Note 15</p>"
    found = titles_of("<p>FORM 10-K</p>" + html.replace("<div>ITEM 5.", inline + LONG + "<div>ITEM 5."))
    assert found[:3] == ["Introduction", *titles[:2]] and found[4:] == titles[2:]
    assert found[3].startswith("ITEM 3. LEGAL PROCEEDINGS For a description of our legal proceedings")


def test_a_body_table_that_answers_part_iii_keeps_its_items():
    rows = "".join(f"<tr><td>Item {number}.</td><td>{title}</td><td>Incorporated by reference to the 2026 Proxy "
                   "Statement</td></tr>" for number, title in [(10, "Directors"), (11, "Executive Compensation"),
                                                              (12, "Security Ownership")])
    # A contents list names the same Items, so only the answers show the table is the body.
    contents = divs("Part I", "Item 1. Business", "Part III", "Item 10. Directors", "Item 11. Executive Compensation",
                    "Item 12. Security Ownership", "Part IV", "Item 15. Exhibits")
    html = ("<p>FORM 10-K</p>" + contents + "<div>PART I</div><div>ITEM 1. BUSINESS</div>" + LONG + "<div>PART III</div>"
            + f"<table>{rows}</table><div>PART IV</div><div>ITEM 15. EXHIBITS</div>" + LONG)
    titles = titles_of(html)
    assert titles[:4] == ["Introduction", "PART I", "ITEM 1. BUSINESS", "PART III"]
    assert [title.split(" Incorporated")[0] for title in titles[4:7]] == [
        "Item 10. Directors", "Item 11. Executive Compensation", "Item 12. Security Ownership"]
    assert titles[7:] == ["PART IV", "ITEM 15. EXHIBITS"]


def test_a_paged_contents_list_goes_even_when_the_body_has_only_some_items():
    # An amendment that repeats the original's contents list: Items 1 to 7 are not in its body,
    # so only the row of page numbers shows they are contents entries.
    contents = divs("Item 1. Business 3", "Item 1A. Risk Factors 9", "Item 2. Properties 20",
                    "Item 3. Legal Proceedings 21", "Item 7. Management's Discussion and Analysis 25",
                    "Item 10. Directors 40")
    body = ("<div>EXPLANATORY NOTE</div><p>This Amendment No. 1 is being filed solely to include the Part III "
            "information.</p><div>PART III</div><div>ITEM 10. DIRECTORS</div>" + LONG
            + "<div>SIGNATURES</div><p>Signed.</p>")
    assert titles_of("<p>FORM 10-K/A</p>" + contents + body) == [
        "Introduction", "EXPLANATORY NOTE", "PART III", "ITEM 10. DIRECTORS", "SIGNATURES"]
    # Too few in a row to be a list by page numbers alone: each entry goes because its heading,
    # without the page number, recurs in the body.
    for short_list in (divs("Explanatory Note 1", "Part III 2", "Item 10. Directors 2", "Signatures 4"),
                       divs("Explanatory Note 1", "Signatures 4")):
        assert titles_of("<p>FORM 10-K/A</p>" + short_list + body) == [
            "Introduction", "EXPLANATORY NOTE", "PART III", "ITEM 10. DIRECTORS", "SIGNATURES"]


def test_the_amendment_note_comes_from_the_fullest_explanatory_note():
    html = ("<p>FORM 10-K/A</p><div>EXPLANATORY NOTE</div><p>Please see the Explanatory Note on the following "
            "page.</p><div>PART III</div><p>Our directors.</p><div>EXPLANATORY NOTE</div><p>On January 29, 2026, "
            "we filed our annual report. This Amendment No. 1 is being filed solely to include the Part III "
            "information. This Amendment does not otherwise change the Original Filing.</p>")
    assert amendment_note(project(filing(html))).startswith(
        "This Amendment No. 1 is being filed solely to include the Part III information.")


def test_a_payload_reads_only_through_its_sources_declared_shape():
    """No guessing from payload keys: a body under a field the Source's shape does not
    name is a value, not text, and an unregistered Source's payload is all values."""
    def record(source: str, payload: dict) -> Record:
        return Record(f"{source}:x", source, "fixture", "x", "x", 1, WHEN,
                      AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text", payload,
                      {"url": "https://example.test/capture"}, "fixture")

    misplaced = record("forecast-news", {"title": "Budget", "article_body": "The Senate passed it."})
    assert project(misplaced).text == ""
    assert structured_data(misplaced) == misplaced.payload
    declared = record("forecast-news", {"title": "Budget", "text": "The Senate passed it.",
                                        "url": "https://example.test/budget"})
    assert project(declared).text == "The Senate passed it."
    assert "text" not in structured_data(declared)
    assert source_url(declared) == "https://example.test/budget"      # payload "url", not provenance
    unregistered = record("other-source", {"text": "Plain words.", "primary_html": "<p>Markup.</p>"})
    assert project(unregistered).text == "" and structured_data(unregistered) == unregistered.payload
    assert source_url(unregistered) is None
