"""The Source package contract, checked for every registered Source.

A new Source passes the declaration checks as soon as ``scripts/new-source.py`` creates it, except
that its Source card fails until the scaffold's placeholder sentences are replaced; its own test
file then drives the Adapter. The Adapter-run Manifest checks pass once that test file's
``write_sample(raw_root)`` writes a small Raw-capture sample the Adapter turns into Records, and its
``sample_records`` feed the payload-shape and filter-type checks.
Each failure message names the package to fix.

The fixture Sources (``tests/fixture_sources/``) are registered too. They are checked where a
check applies to them: their declarations and identities, and, for one with an ``adapter.py``,
its Adapter and the Records it emits from its ``sample.py``. Cards, own test files and license
rows are checked for the Sources the repository ships (``SOURCES``).
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import re
import string
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from fixture_sources import fixture_source_ids, real_source_ids
from fixture_sources import write_sample as write_fixture_sample

from worldreset.adapters.registry import (
    acquire_function,
    adapter_class,
    package_name,
    sample_selection,
    specs,
)
from worldreset.adapters.spec import (
    CARD_SECTIONS,
    OPTIONAL_CARD_SECTIONS,
    PayloadShape,
    SourceSpec,
    field,
)
from worldreset.core.models import TOMBSTONE, AdapterRunManifest, AvailabilityEvidence, Record
from worldreset.research.chunking import chunk_identity
from worldreset.research.projection import project, projection_identity, source_url, structured_data
from worldreset.research.service import mistyped_filter_value, stored_value_fits
from worldreset.storage.record_store import RecordStore

ROOT = Path(__file__).resolve().parents[2]
ADAPTERS = ROOT / "src" / "worldreset" / "adapters"
FIXTURES = ROOT / "tests" / "fixture_sources"
SOURCES = real_source_ids()                  # the Sources the repository ships
FIXTURE_SOURCES = fixture_source_ids()
# The fixture Sources whose Adapter a test runs (adapter.py, with a sample.py writing its sample).
FIXTURE_ADAPTERS = [source_id for source_id in FIXTURE_SOURCES
                    if (FIXTURES / package_name(source_id) / "adapter.py").exists()]
# Sources the repository ships; discovery must not lose one (every other package is checked below).
SHIPPED_SOURCES = {"forecast-news", "reddit-submissions", "reddit-comment-bundles"}


def test_the_shipped_sources_are_registered() -> None:
    assert SHIPPED_SOURCES <= set(SOURCES)


def test_every_source_package_is_registered() -> None:
    """A package whose name starts with "_" holds code Sources share (``_reddit``): it is no
    Source, and discovery neither registers nor requires a SPEC of it."""
    packages = {path.name for path in ADAPTERS.iterdir()
                if (path / "__init__.py").exists() and not path.name.startswith("_")}
    assert packages == {package_name(source_id) for source_id in SOURCES}
    shared = {path.name for path in ADAPTERS.iterdir()
              if (path / "__init__.py").exists() and path.name.startswith("_")}
    assert "_reddit" in shared
    assert not shared & {package_name(source_id) for source_id in specs()}


@pytest.mark.parametrize("source_id", [*SOURCES, *FIXTURE_ADAPTERS])
def test_adapter_resolves_and_names_its_source(source_id: str) -> None:
    cls = adapter_class(source_id)
    module = importlib.import_module(cls.__module__)
    assert module.SOURCE_ID == source_id, f"{module.__name__}.SOURCE_ID"
    assert module.ARCHETYPE, f"{module.__name__}.ARCHETYPE"
    assert module.ADAPTER_VERSION, f"{module.__name__}.ADAPTER_VERSION"
    assert callable(getattr(cls, "run", None))


@pytest.mark.parametrize("source_id", SOURCES)
def test_source_card_has_every_section_in_order(source_id: str) -> None:
    card = ADAPTERS / package_name(source_id) / "README.md"
    assert card.exists(), f"{card.relative_to(ROOT)} is missing"
    headings = re.findall(r"^## (.+?)\s*$", card.read_text(), re.MULTILINE)
    expected = list(CARD_SECTIONS)
    for section, before in OPTIONAL_CARD_SECTIONS.items():
        if section in headings:
            expected.insert(expected.index(before), section)
    assert headings == expected, f"{card.relative_to(ROOT)} sections"
    assert f"(`{source_id}`)" in card.read_text().splitlines()[0]


def placeholder_lines(card: str) -> list[str]:
    """The lines of a Source card still holding a placeholder sentence of scripts/new-source.py."""
    module_spec = importlib.util.spec_from_file_location("_new_source_script", ROOT / "scripts" / "new-source.py")
    script = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(script)
    hints = set(script.CARD_HINTS.values())
    return [line for line in card.splitlines() if line in hints or line.startswith(script.CARD_INTRO)]


@pytest.mark.parametrize("source_id", SOURCES)
def test_source_card_replaces_the_scaffold_placeholders(source_id: str) -> None:
    """The headings alone pass on the card new-source.py writes; its sentences say what to write."""
    card = ADAPTERS / package_name(source_id) / "README.md"
    left = placeholder_lines(card.read_text())
    assert not left, (f"{card.relative_to(ROOT)}: replace the scaffold's {len(left)} placeholder "
                      f"sentence(s) with the card's content, starting with {left[0]!r}")


@pytest.mark.parametrize("source_id", SOURCES)
def test_source_has_its_own_test_file(source_id: str) -> None:
    assert (ROOT / "tests" / "adapters" / f"test_{package_name(source_id)}.py").exists()


@pytest.mark.parametrize("source_id", [*SOURCES, *FIXTURE_SOURCES])
def test_title_tolerates_a_sparse_payload(source_id: str) -> None:
    record = Record(record_id="r", source_id=source_id, archetype="a", logical_key="k",
                    vintage_key="v", native_order=None, available_at=datetime(2026, 1, 1, tzinfo=UTC),
                    availability=AvailabilityEvidence("exact", "direct_public_time", "ref"),
                    payload_kind="text", payload={}, provenance={}, license_tag="t")
    assert specs()[source_id].title(record) is None or isinstance(specs()[source_id].title(record), str)


def test_discovery_does_not_import_parsers() -> None:
    """The API imports every SPEC at start-up; parser modules must load only for a run. The
    fixture Sources are registered too: their packages keep the same rule."""
    code = (f"import json, sys; sys.path.insert(0, {str(ROOT / 'tests')!r}); import fixture_sources; "
            "fixture_sources.register(); from worldreset.adapters.registry import specs; specs(); "
            "print(json.dumps(sorted(m for m in sys.modules if m.endswith('.adapter') "
            "or m.split('.')[0] in ('openpyxl', 'pypdf', 'pyarrow', 'httpx'))))")
    loaded = json.loads(subprocess.run([sys.executable, "-c", code], capture_output=True,
                                       text=True, check=True).stdout)
    assert loaded == []


def test_an_invalid_catalog_fails_with_every_problem_named() -> None:
    with pytest.raises(ValueError) as error:
        SourceSpec("x-source", "XAdapter", {"name": "X", "form": "grid", "colour": 1,
                                            "fields": {"a": {"type": "float"}}}, lambda _: None,
                   PayloadShape("text", body_field="text", url_fields=("url",)))
    message = str(error.value)
    for problem in ("missing key 'purpose'", "unknown key 'colour'", "type 'float'",
                    "form must be"):
        assert problem in message


DOCUMENTS = {"name": "X", "topics": [], "purpose": "p", "fields": {}, "time_semantics": "t", "versions": None,
             "form": "documents", "vertical": "documents"}


@pytest.mark.parametrize(("change", "problem"), [
    ({"vertical": None}, "vertical None is not one of: news, reference"),
    ({"vertical": "prices"}, "vertical 'prices' is not one of"),
    ({"vertical_of": {"rate_decision": "rates"}}, "vertical_of maps payload kinds to verticals"),
    ({"vertical_of": {}}, "vertical_of maps payload kinds to verticals"),
    # A text search splits a Source's documents from its table rows, never one document kind from another.
    ({"vertical_of": {"minutes": "news"}}, "on a documents-form Source vertical_of names only table_kinds"),
    ({"naming": "tenor"}, "naming is a mapping of key and label"),
    ({"naming": {"key": ["meeting"]}}, "naming is a mapping of key and label"),
    # A group key is read back as filters, so its fields are filters of plain values.
    ({"naming": {"key": ["payload_kind", "tenor"], "label": "x"}}, "naming key lists distinct text"),
    ({"naming": {"key": [], "label": "x"}}, "naming key lists distinct text"),
    # A documents-form Source's rows are grouped by kind first, so each group has one vertical.
    ({"naming": {"key": ["meeting"], "label": "x"}}, "the naming key starts with payload_kind"),
    ({"naming": {"key": ["payload_kind"], "label": ""}}, "naming label is a str.format template"),
    ({"naming": {"key": ["payload_kind"], "label": "x"}, "table_kinds": None, "table_link": None, "table": None,
      "vertical_of": None}, "only a table-form Source, or one with table_kinds, declares naming"),
])
def test_the_vertical_keys_are_checked_at_registration(change: dict, problem: str) -> None:
    """Every Source says which block its Records join; a bad value stops the registry, not a search."""
    table = {"table_kinds": ["rate_decision"], "table_link": "meeting",
             "fields": {"meeting": field("string", "m")},
             "table": {"columns": [("meeting", "meeting")], "constants": [], "order": ["meeting"]}}
    shape = PayloadShape("text", body_field="text", url_fields=("url",))
    SourceSpec("x-source", "XAdapter", {**DOCUMENTS, **table, "vertical_of": {"rate_decision": "statistics"}},
               lambda _: None, shape)
    with pytest.raises(ValueError, match=re.escape(problem)):
        SourceSpec("x-source", "XAdapter", {**DOCUMENTS, **table, **change}, lambda _: None, shape)


def test_a_split_table_sources_groups_start_with_their_kind() -> None:
    """A table-form Source split across verticals by vertical_of (history in statistics, projections
    in forecasts) groups its rows by kind first, so each group has one vertical and hides with it.
    eia-steo is such a Source."""
    catalog = dict(specs()["eia-steo"].catalog)
    shape = PayloadShape("values", url_fields=("provenance.url",))
    SourceSpec("x-source", "XAdapter", catalog, lambda _: None, shape)
    with pytest.raises(ValueError, match="split by vertical_of, the naming key starts with payload_kind"):
        SourceSpec("x-source", "XAdapter", {**catalog, "naming": {"key": ["series"], "label": "{series}"}},
                   lambda _: None, shape)


def test_an_invalid_payload_shape_fails_with_every_problem_named() -> None:
    catalog = dict(specs()["forecast-news"].catalog)
    with pytest.raises(ValueError) as error:
        SourceSpec("x-source", "XAdapter", catalog, lambda _: None,
                   PayloadShape("pdf", url_fields="url", title_field="the title"))
    message = str(error.value)
    for problem in ("handler 'pdf' is not one of: html, wikitext, text, section, values",
                    "needs the payload body_field", "url_fields must name", "title_field 'the title'"):
        assert problem in message
    with pytest.raises(ValueError, match="a table-form Source has the 'values' shape"):
        SourceSpec("x-source", "XAdapter", dict(specs()["fixture-vintaged-table"].catalog), lambda _: None,
                   PayloadShape("text", body_field="text", url_fields=("url",)))
    with pytest.raises(ValueError, match="shape must be a PayloadShape"):
        SourceSpec("x-source", "XAdapter", catalog, lambda _: None, {"body": "text"})


@contextmanager
def source_test_file(source_id: str) -> Iterator[tuple[Path, ModuleType]]:
    """A Source's own test file, loaded as a module and registered in ``sys.modules`` while it
    is used: a @dataclass in the test file looks its module up by name."""
    path = ROOT / "tests" / "adapters" / f"test_{package_name(source_id)}.py"
    module_spec = importlib.util.spec_from_file_location(f"_source_test_{package_name(source_id)}", path)
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[module_spec.name] = module
    try:
        module_spec.loader.exec_module(module)
        yield path, module
    finally:
        sys.modules.pop(module_spec.name, None)


def sample_records(source_id: str, tmp_path: Path) -> list[Record]:
    """The Records a Source's own test file has its Adapter emit (its ``sample_records``); for a
    fixture Source, the Records its Adapter emits from the sample its ``sample.py`` writes."""
    if source_id in FIXTURE_SOURCES:
        raw_root = tmp_path / "raw"
        run = adapter_class(source_id)(raw_root, _write_sample(source_id, raw_root)).run(run_id="sample")
        return list(run.records)
    with source_test_file(source_id) as (path, module):
        assert hasattr(module, "sample_records"), \
            f"{path.relative_to(ROOT)} must define sample_records(tmp_path): Records its Adapter emits"
        records = module.sample_records(tmp_path)
    kinds = sorted({record.source_id for record in records})
    assert records and kinds == [source_id], (
        f"{path.relative_to(ROOT)}: sample_records(tmp_path) returned {len(records)} Records of {kinds}; "
        f"it must return Records the {source_id} Adapter emits from a small capture (see write_sample)")
    return records


def test_sample_records_that_return_nothing_name_the_source_and_the_hook(tmp_path: Path, monkeypatch) -> None:
    """The scaffold once ran its Adapter over an empty selection; a bare ``assert []`` said nothing."""
    @contextmanager
    def empty_test_file(source_id: str) -> Iterator[tuple[Path, object]]:
        yield ROOT / "tests" / "adapters" / "test_demo_feed.py", SimpleNamespace(sample_records=lambda _: [])

    monkeypatch.setattr(sys.modules[__name__], "source_test_file", empty_test_file)
    with pytest.raises(AssertionError, match=r"test_demo_feed.py: sample_records\(tmp_path\) returned 0 Records "
                                             r"of \[\]; it must return Records the demo-feed Adapter emits"):
        sample_records("demo-feed", tmp_path)


@pytest.mark.parametrize("source_id", [*SOURCES, *FIXTURE_ADAPTERS])
def test_sample_records_read_as_the_payload_shape_declares(source_id: str, tmp_path: Path) -> None:
    """A payload shape the Adapter does not emit fails here instead of projecting to empty text,
    a title-only chunk and a read with no lines. Documents-form samples carrying the
    body field have text; table-form samples hold every value their table's columns show; the
    URL, the document's own title, the native table and the images are where the shape says."""
    declared = specs()[source_id]
    shape, where = declared.shape, f"{package_name(source_id)}: SPEC.shape"
    records = sample_records(source_id, tmp_path)
    for record in records:
        assert source_url(record), f"{where} url_fields {shape.url_fields} hold no URL in {record.record_id}"
    if declared.catalog["form"] == "documents":
        bodies = [record for record in records if record.payload.get(shape.body_field)]
        assert bodies, f"{where} body_field {shape.body_field!r} is in no sample Record's payload"
        for record in bodies:
            assert project(record).text, f"{where} handler {shape.handler!r} gives no text: {record.record_id}"
            assert shape.body_field not in structured_data(record)
        kinds = declared.catalog.get("table_kinds") or ()
        if kinds:
            # Documents with their numbers as table rows: the sample holds rows, each with every
            # value the table shows.
            columns = [key for _, key in declared.catalog["table"]["columns"]]
            table_rows = [record for record in records if record.payload_kind in kinds]
            assert table_rows, f"{package_name(source_id)}: no sample Record of table_kinds {list(kinds)}"
            for record in table_rows:
                missing = [key for key in columns if key not in structured_data(record)]
                assert not missing, f"{package_name(source_id)}: table columns {missing} are not in {record.record_id}"
            # A document and its rows share the table_link value, which is how one leads to the other.
            link = declared.catalog["table_link"]
            shared = ({r.payload.get(link) for r in records if r.payload_kind not in kinds}
                      & {r.payload.get(link) for r in table_rows}) - {None}
            assert shared, f"{package_name(source_id)}: no sample document shares its {link!r} with a table row"
    else:
        columns = [key for _, key in declared.catalog["table"]["columns"]]
        for record in records:
            if record.payload_kind == TOMBSTONE:
                continue                                # a deletion shows no row
            missing = [key for key in columns if key not in structured_data(record)]
            assert not missing, f"{package_name(source_id)}: table columns {missing} are not in {record.record_id}"
            assert project(record).text == ""
    if shape.title_field:
        assert any(shape.title_field in record.payload for record in records), \
            f"{where} title_field {shape.title_field!r} is in no sample Record's payload"
    if shape.table_field:
        tables = [table for record in records for table in project(record).tables
                  if table["format"] == "native_rows"]
        assert tables and all(table["rows"] for table in tables), \
            f"{where} table_field {shape.table_field!r} holds no table with cells"
    if any(record.payload_kind == TOMBSTONE for record in records):
        # A tombstone hides only the versions it replaces (worldreset/adapters/snapshot_rows.py).
        assert declared.catalog["versions"] == "replace", \
            f"{package_name(source_id)}: emits tombstones, so SPEC versions must be 'replace'"
    images = [record for record in records if record.payload_kind == "image"]
    assert bool(images) == shape.images, f"{where} images={shape.images}, samples hold {len(images)}"
    for image in images:                     # the keys publication, read and the image route use
        attachment = image.payload.get("attachment") or {}
        assert re.fullmatch(r"[0-9a-f]{64}", str(attachment.get("sha256"))), image.record_id
        assert isinstance(attachment.get("bytes"), int) and attachment.get("media_type") == "image/png"
        assert attachment.get("raw_locator"), image.record_id


@pytest.mark.parametrize("source_id", [*SOURCES, *FIXTURE_ADAPTERS])
def test_sample_records_store_each_filter_field_as_the_catalog_declares(source_id: str, tmp_path: Path) -> None:
    """A filter value stored in another type than its catalog field declares (the integer 101
    stored as "101") passes every other check, then matches no filter once served, while the
    empty result lists it among the visible values. Publication refuses it too."""
    problem = mistyped_filter_value(specs()[source_id].catalog["fields"], sample_records(source_id, tmp_path))
    assert problem is None, (f"{package_name(source_id)}: {problem}; make the Adapter store the declared "
                             "type, or declare the type it stores in SPEC.catalog['fields']")


@pytest.mark.parametrize("source_id", [source_id for source_id in [*SOURCES, *FIXTURE_ADAPTERS]
                                       if "naming" in specs()[source_id].catalog])
def test_sample_rows_carry_every_field_their_naming_reads(source_id: str, tmp_path: Path) -> None:
    """The full service names each group of table rows from the rows themselves (``naming`` in
    adapters/spec.py): a row without a key or label field stops the Source's publication there,
    and a label field held as None names the group "None"."""
    catalog = specs()[source_id].catalog
    naming, kinds = catalog["naming"], catalog.get("table_kinds")
    reads = [*naming["key"], *(name for _, name, _, _ in string.Formatter().parse(naming["label"]) if name)]
    rows = [record for record in sample_records(source_id, tmp_path) if record.payload_kind != TOMBSTONE
            and (kinds is None or record.payload_kind in kinds)]
    assert rows, f"{package_name(source_id)}: no sample table row to name"
    for record in rows:
        values = {**record.payload, "payload_kind": record.payload_kind}
        missing = [name for name in reads if values.get(name) is None]
        assert not missing, f"{package_name(source_id)}: SPEC naming reads {missing}, which {record.record_id} lacks"


@pytest.mark.parametrize(("kind", "fmt", "value", "fits"), [
    ("integer", None, 101, True), ("integer", None, "101", False), ("integer", None, True, False),
    ("boolean", None, False, True), ("boolean", None, "true", False),
    ("datetime", None, "2025-01-01T00:00:00+00:00", True), ("datetime", None, "2025-01-01", True),
    ("datetime", None, "last week", False),
    ("string", None, "AL012024", True), ("string", None, 7, False), ("string", "upper", "btcusdt", True),
    ("string", "quarter", "2024Q3", True), ("string", "quarter", "Q3 of 2024", False),
    ("string", "month", "2024-11", True), ("string", "date", "2024/11/8", True),
    ("string", "date", "2024-11-08T10:00:00", False), ("integer", None, None, True),
])
def test_a_stored_filter_value_fits_as_search_normalises_filters(kind: str, fmt: str | None, value: object,
                                                                  fits: bool) -> None:
    """Search compares integers and booleans as stored and normalises times and formatted text
    first (research/service.py), so only those need the stored form a filter input takes."""
    assert stored_value_fits(field(kind, "a filter", fmt=fmt), value) is fits
    record = Record(record_id="x:1", source_id="x", archetype="a", logical_key="k", vintage_key="v",
                    native_order=None, available_at=datetime(2026, 1, 1, tzinfo=UTC),
                    availability=AvailabilityEvidence("exact", "direct_public_time", "ref"),
                    payload_kind="text", payload={"f": value}, provenance={}, license_tag="t")
    problem = mistyped_filter_value({"f": field(kind, "a filter", fmt=fmt)}, [record])
    assert (problem is None) is fits
    if not fits:
        assert problem.startswith(f"filter field 'f' is declared {kind}") and f"x:1 stores {value!r}" in problem


def identities() -> dict[str, tuple[str, str]]:
    """The projection and chunk identity of every registered Source, fixture Sources included."""
    return {source_id: (projection_identity(source_id), chunk_identity(source_id)) for source_id in specs()}


@pytest.mark.parametrize("source_id", [*SOURCES, *FIXTURE_SOURCES])
def test_a_new_title_or_shape_changes_only_that_sources_identity(source_id: str, monkeypatch) -> None:
    """Indexes are keyed by projection identity and vector segments by chunk identity,
    so a change to one Source rebuilds that Source's and no other's; a new title leaves the
    chunks of a Source whose chunks lead with the document's own title (news) as they were."""
    declared, before = specs()[source_id], identities()

    def changed(identities_now: dict[str, tuple[str, str]]) -> dict[str, tuple[bool, bool]]:
        return {name: (now[0] != before[name][0], now[1] != before[name][1])
                for name, now in identities_now.items() if now != before[name]}

    monkeypatch.setitem(specs(), source_id, replace(declared, title=lambda record: "Another label"))
    assert changed(identities()) == {source_id: (True, declared.shape.title_field is None)}
    url = replace(declared.shape, url_fields=(*declared.shape.url_fields, "provenance.mirror_url"))
    monkeypatch.setitem(specs(), source_id, replace(declared, shape=url))
    assert changed(identities()) == {source_id: (True, False)}          # a URL is in no chunk
    if declared.shape.body_field:
        body = replace(declared.shape, body_field="another_body")
        monkeypatch.setitem(specs(), source_id, replace(declared, shape=body))
        assert changed(identities()) == {source_id: (True, True)}
    monkeypatch.setitem(specs(), source_id, declared)
    assert identities() == before


def load_module(name: str, path: Path, monkeypatch) -> object:
    """Import ``path`` as module ``name`` (a fresh module object each time)."""
    module_spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(module_spec)
    monkeypatch.setitem(sys.modules, name, module)
    module_spec.loader.exec_module(module)
    return module


HELPER = """PREFIX = {prefix!r}


def label(record):
    return f"{{PREFIX}} {{record.payload.get('target_year')}}"


def table_title(prefix):
    def title(record):
        return f"{{prefix}} {{record.payload.get('target_year')}}"
    return title
"""


TITLES = {
    "imported-helper": """from worldreset.adapters.fixture_survey_distribution.labels_probe import label


def title(record):
    return label(record)
""",
    "helper-module": """from worldreset.adapters.fixture_survey_distribution import labels_probe


def title(record):
    return labels_probe.label(record)
""",
    "factory": """from worldreset.adapters.fixture_survey_distribution.labels_probe import table_title

title = table_title({prefix!r})
""",
}


@pytest.mark.parametrize("title_module", TITLES.values(), ids=TITLES.keys())
def test_the_identity_follows_everything_a_title_reaches(title_module: str, tmp_path: Path, monkeypatch) -> None:
    """Source authors are told to share code, so a title may call a helper of another module or
    come from a factory. A change there, with the title's own text the same, changes that
    Source's identities and no other's. The Source is a table Source with no
    ``title_field``, so its chunks lead with its label."""
    survey, package = "fixture-survey-distribution", "worldreset.adapters.fixture_survey_distribution"
    declared, before = specs()[survey], identities()

    def survey_identity(prefix: str) -> str:
        version = tmp_path / prefix.replace(" ", "_")
        version.mkdir()
        (version / "labels_probe.py").write_text(HELPER.format(prefix=prefix))
        (version / "titles_probe.py").write_text(title_module.format(prefix=prefix))
        load_module(f"{package}.labels_probe", version / "labels_probe.py", monkeypatch)
        titles = load_module(f"{package}.titles_probe", version / "titles_probe.py", monkeypatch)
        monkeypatch.setitem(specs(), survey, replace(declared, title=titles.title))
        assert titles.title(Record(f"{survey}:x", survey, "a", "k", "v", None, datetime(2026, 1, 1, tzinfo=UTC),
                                   AvailabilityEvidence("exact", "direct_public_time", "ref"), "x",
                                   {"target_year": 2025}, {}, "t")) == f"{prefix} 2025"
        now = identities()
        assert {name for name in now if now[name] != before[name]} == {survey}
        return now[survey]

    first, second = survey_identity("Survey"), survey_identity("Survey of forecasters")
    assert first[0] != second[0] and first[1] != second[1]     # its chunks lead with the label


def test_projection_identities_are_the_same_in_every_process() -> None:
    """Indexes built by one process are reused by another only if both compute the same
    identities, whatever their hash seed (set order) or object addresses. Each process
    registers the fixture Sources as the test session does."""
    code = (f"import json, sys; sys.path.insert(0, {str(ROOT / 'tests')!r}); import fixture_sources; "
            "fixture_sources.register(); from worldreset.adapters.registry import specs; "
            "from worldreset.research.projection import projection_identity as p; "
            "from worldreset.research.chunking import chunk_identity as c; "
            "print(json.dumps({s: [p(s), c(s)] for s in specs()}))")
    runs = [subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                           env={**dict(__import__("os").environ), "PYTHONHASHSEED": seed}).stdout
            for seed in ("1", "2")]
    assert runs[0] == runs[1] and json.loads(runs[0]) == {s: list(i) for s, i in identities().items()}


def test_new_source_scaffold_registers_cleanly(tmp_path: Path) -> None:
    """The scaffold's package satisfies the declarations above before any Adapter code exists;
    only its card fails, on the placeholder sentences the author replaces."""
    subprocess.run([sys.executable, str(ROOT / "scripts" / "new-source.py"), "demo-feed",
                    "--name", "Demo feed", "--archetype", "text_documents",
                    "--root", str(tmp_path)], check=True, capture_output=True)
    package = tmp_path / "src" / "worldreset" / "adapters" / "demo_feed"
    spec = importlib.util.spec_from_file_location("demo_feed", package / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SPEC.source_id == "demo-feed" and module.SPEC.adapter == "DemoFeedAdapter"
    headings = re.findall(r"^## (.+?)\s*$", (package / "README.md").read_text(), re.MULTILINE)
    assert headings == list(CARD_SECTIONS)
    assert len(placeholder_lines((package / "README.md").read_text())) == 1 + len(CARD_SECTIONS)
    for path in [*package.glob("*.py"), tmp_path / "tests" / "adapters" / "test_demo_feed.py"]:
        compile(path.read_text(), str(path), "exec")
    # The Adapter-run Manifest contract below runs the Adapter over this hook, and the
    # template's sample_records reuse it, so both contracts read the same synthetic capture.
    test_text = (tmp_path / "tests" / "adapters" / "test_demo_feed.py").read_text()
    assert "def write_sample(raw_root: Path)" in test_text
    assert "DemoFeedAdapter(tmp_path, write_sample(tmp_path)).run(" in test_text
    # Every new Source captures through acquire.py: SAMPLE for samples/, any range for a backfill.
    acquire = (package / "acquire.py").read_text()
    assert "SAMPLE: dict[str, Any] = {}" in acquire
    assert "def acquire(raw_root: Path, selection: Mapping[str, Any], *," in acquire


def test_every_acquire_names_the_selection_of_its_sample() -> None:
    """acquire.py captures whatever selection it is given; its SAMPLE is the one the Source's
    sample in samples/ came from, which scripts/acquire-samples.py captures by default."""
    with_acquire = [source for source in specs() if acquire_function(source)]
    assert with_acquire
    for source_id in with_acquire:
        assert isinstance(sample_selection(source_id), dict) and sample_selection(source_id), source_id


def test_acquire_samples_captures_a_given_selection_for_one_source(tmp_path: Path, monkeypatch, capsys) -> None:
    """--selection replaces SAMPLE (a backfill's range) and names one Source's files only."""
    script = load_module("_acquire_samples_given", ROOT / "scripts" / "acquire-samples.py", monkeypatch)
    seen = []

    def fetched(raw_root: Path, selection: dict, *, contact_email: str | None = None) -> dict:
        seen.append((raw_root, selection))
        return dict(selection)

    monkeypatch.setattr(script, "source_ids", lambda: frozenset({"fixture-vintaged-table"}))
    monkeypatch.setattr(script, "acquire_function", lambda source: fetched)
    monkeypatch.setattr(script, "sample_selection", lambda source: {"start_day": "2026-08-01"})
    chosen = tmp_path / "full.json"
    chosen.write_text(json.dumps({"start_day": "2017-01-01", "end_day": "2026-08-31"}))
    monkeypatch.setattr(sys, "argv", ["acquire-samples.py", "--source", "fixture-vintaged-table",
                                      "--selection", str(chosen), "--raw-root", str(tmp_path)])
    script.main()
    assert seen == [(tmp_path / "fixture-vintaged-table", {"start_day": "2017-01-01", "end_day": "2026-08-31"})]
    monkeypatch.setattr(sys, "argv", ["acquire-samples.py", "--source", "all", "--selection", str(chosen)])
    with pytest.raises(SystemExit):
        script.main()
    assert "give --source <id>" in capsys.readouterr().err


def test_acquire_samples_reports_an_unwritten_acquire_and_acquires_the_others(
    tmp_path: Path, monkeypatch, capsys,
) -> None:
    """A new Source's acquire.py stub raises NotImplementedError; ``--source all`` names that
    Source and what to do, acquires every other Source, then exits with status 1."""
    script = load_module("_acquire_samples_script", ROOT / "scripts" / "acquire-samples.py", monkeypatch)

    def stub(raw_root: Path, selection: dict, *, contact_email: str | None = None) -> dict:
        raise NotImplementedError("capture the sample's files")

    def fetched(raw_root: Path, selection: dict, *, contact_email: str | None = None) -> dict:
        return dict(selection)

    acquire = {"demo-feed": stub, "fixture-vintaged-table": fetched}
    monkeypatch.setattr(script, "source_ids", lambda: frozenset(acquire))
    monkeypatch.setattr(script, "acquire_function", acquire.get)
    monkeypatch.setattr(script, "sample_selection", lambda source: {"files": ["one.html"]})
    monkeypatch.setattr(sys, "argv", ["acquire-samples.py", "--source", "all", "--raw-root", str(tmp_path)])
    with pytest.raises(SystemExit, match="not acquired: demo-feed"):
        script.main()
    out, err = capsys.readouterr()
    assert json.loads(out) == {"source_id": "fixture-vintaged-table", "selection": {"files": ["one.html"]}}
    assert "demo-feed: not acquired" in err and "adapters/demo_feed/acquire.py" in err


def test_run_adapter_counts_raw_captures_and_warns_about_records_without_a_body(
    tmp_path: Path, monkeypatch, capsys,
) -> None:
    """The dry run's summary says how many Raw captures the Manifest lists, and stderr names the
    Records of a documents-form Source that have no body to read: here a Reddit link post with
    no text. An image Record has no body by design and is not reported."""
    script = load_module("_run_adapter_script", ROOT / "scripts" / "run-adapter.py", monkeypatch)
    for source_id, warning in (("reddit-submissions", "warning: 1 of 3 Records have no 'text'"),
                               ("fixture-image-advisory", "")):
        raw = tmp_path / source_id
        selection = _write_sample(source_id, raw)
        (raw / "selection.json").write_text(json.dumps(selection))
        monkeypatch.setattr(sys, "argv", ["run-adapter.py", "--source", source_id, "--raw-root", str(raw)])
        script.main()
        out, err = capsys.readouterr()
        assert json.loads(out)["raw_captures_listed"] == len(list(raw.rglob("*.capture.json"))) > 0
        assert err.startswith(warning) and bool(err) == bool(warning), err


def _write_sample(source_id: str, raw_root: Path) -> dict:
    """The selection a Source's test file (a fixture Source's ``sample.py``) writes a small
    Raw-capture sample for."""
    if source_id in FIXTURE_SOURCES:
        return write_fixture_sample(source_id, raw_root)
    with source_test_file(source_id) as (test_file, module):
        assert callable(getattr(module, "write_sample", None)), (
            f"{test_file.relative_to(ROOT)} must define write_sample(raw_root) -> selection")
        return module.write_sample(raw_root)


@pytest.mark.parametrize("source_id", [*SOURCES, *FIXTURE_ADAPTERS])
def test_sample_run_declares_a_complete_adapter_run_manifest(source_id: str, tmp_path: Path) -> None:
    """Every Source's run over its test sample fills the standard Manifest, and the store keeps it."""
    raw_root = tmp_path / "raw"
    cls = adapter_class(source_id)
    run = cls(raw_root, _write_sample(source_id, raw_root)).run(run_id="contract")
    manifest = run.manifest
    assert run.records, f"{source_id}: the test sample gives no Records"
    # The version is declared once, in the module, and every run carries it.
    assert manifest.adapter_version == importlib.import_module(cls.__module__).ADAPTER_VERSION
    # Every Raw capture the run read is listed with the checksum of the bytes it holds; the
    # sample's selection reads every capture the sample wrote, so each one is listed.
    assert manifest.raw_captures, f"{source_id}: no Raw capture listed; load each capture with RunRecorder.load"
    for entry in manifest.raw_captures:
        data = (raw_root / entry.locator).read_bytes()
        assert (hashlib.sha256(data).hexdigest(), len(data)) == (entry.sha256, entry.size)
    sidecars = {str(path.relative_to(raw_root)).removesuffix(".capture.json")
                for path in raw_root.rglob("*.capture.json")}
    assert sidecars <= {entry.locator for entry in manifest.raw_captures}, (
        f"{source_id}: read through RunRecorder.load so the Manifest lists every capture")
    assert manifest.license_tags and manifest.first_available_at is not None
    assert manifest.counts.emitted_records == len(run.records)
    # Plain JSON both ways (selection and extras included), and staging keeps it unchanged.
    assert AdapterRunManifest.from_json(json.loads(json.dumps(manifest.as_json()))) == manifest
    store = RecordStore(tmp_path / "store")
    assert store.staged_run(store.stage(run)).manifest == manifest


def license_section(card: str) -> str:
    """The text of a Source card's "License and use" section."""
    return card.split("\n## License and use\n", 1)[1].split("\n## ", 1)[0]


@pytest.mark.parametrize("source_id", SOURCES)
def test_card_and_data_licenses_name_every_license_tag_the_records_carry(
    source_id: str, tmp_path: Path,
) -> None:
    """A Record's license_tag names the license basis of its use. Each tag the sample run emits is
    explained in the card's License and use section and in the Source's row of DATA-LICENSES.md,
    so a changed tag cannot leave either behind."""
    raw_root = tmp_path / "raw"
    run = adapter_class(source_id)(raw_root, _write_sample(source_id, raw_root)).run(run_id="tags")
    card = ADAPTERS / package_name(source_id) / "README.md"
    rows = [line for line in (ROOT / "DATA-LICENSES.md").read_text().splitlines()
            if line.startswith(f"| `{source_id}` |")]
    assert len(rows) == 1, f"DATA-LICENSES.md needs exactly one table row for `{source_id}`"
    for tag in run.manifest.license_tags:
        assert f"`{tag}`" in license_section(card.read_text()), (
            f"{card.relative_to(ROOT)}: License and use does not name the license tag `{tag}`")
        assert f"`{tag}`" in rows[0], f"DATA-LICENSES.md: the `{source_id}` row does not name `{tag}`"


@pytest.mark.parametrize("source_id", [*SOURCES, *FIXTURE_ADAPTERS])
def test_missing_raw_captures_are_gaps_and_the_manifest_is_still_complete(
    source_id: str, tmp_path: Path,
) -> None:
    """A missing capture is a Gap, never an exception, and the run still declares itself."""
    selection = _write_sample(source_id, tmp_path / "raw")
    cls = adapter_class(source_id)
    full = cls(tmp_path / "raw", selection).run(run_id="full").manifest
    empty = cls(tmp_path / "absent", selection).run(run_id="empty").manifest
    assert empty.gaps and not empty.raw_captures and empty.counts.emitted_records == 0
    assert empty.complete_coverage_frontier is None
    # What the selection asks for, and where discovery resumes, do not depend on what was read.
    assert (empty.adapter_version, empty.counts.expected_records, empty.discovery_cursor) == (
        full.adapter_version, full.counts.expected_records, full.discovery_cursor)
