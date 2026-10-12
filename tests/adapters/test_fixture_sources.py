"""The fixture Sources (``tests/fixture_sources/``) join the registry in the test session only.

They are registered the way the registry finds every Source (its own discovery, under
``worldreset.adapters``), never by a hook in ``src/``: a process outside pytest registers the
real Sources alone, and a session registers both.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import fixture_sources
import pytest
from fixture_sources import fixture_source_ids, real_source_ids

import worldreset.adapters
from worldreset.adapters.registry import adapter_class, package_name, source_ids, specs
from worldreset.research.catalog import SOURCES

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"


def python(code: str) -> subprocess.CompletedProcess:
    """``code`` in a fresh interpreter that can import ``fixture_sources``, as the session can."""
    return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(TESTS)!r}); {code}"],
                          capture_output=True, text=True, check=False)


def test_every_fixture_package_is_a_registered_fixture_source() -> None:
    packages = {path.name for path in fixture_sources.ROOT.iterdir()
                if (path / "__init__.py").exists() and not path.name.startswith("_")}
    assert packages and packages == {package_name(source_id) for source_id in fixture_source_ids()}
    assert all(source_id.startswith(fixture_sources.PREFIX) for source_id in fixture_source_ids())
    assert all("(tests only)" in specs()[source_id].catalog["name"] for source_id in fixture_source_ids())
    # Real and fixture Sources partition the registry, and every view of it agrees.
    assert sorted([*real_source_ids(), *fixture_source_ids()]) == list(specs()) == sorted(source_ids())
    assert set(SOURCES) == set(specs())                      # the research catalog saw them at import
    assert not set(real_source_ids()) & set(fixture_source_ids())


def test_fixture_sources_import_as_packages_of_worldreset_adapters() -> None:
    """Code that follows module names (an Adapter import, a title's code digest) sees a fixture
    Source exactly as a real one, while its files stay under tests/."""
    adapter = adapter_class("fixture-image-advisory")
    assert adapter.__module__ == "worldreset.adapters.fixture_image_advisory.adapter"
    assert Path(sys.modules[adapter.__module__].__file__).is_relative_to(fixture_sources.ROOT)
    assert worldreset.adapters.__path__.count(str(fixture_sources.ROOT)) == 1


def test_registering_again_changes_nothing() -> None:
    before = dict(specs())
    fixture_sources.register()
    assert specs() == before and worldreset.adapters.__path__.count(str(fixture_sources.ROOT)) == 1


def test_a_process_outside_the_tests_registers_only_the_real_sources() -> None:
    """Nothing in src/ names tests/fixture_sources: the production registry is unchanged."""
    shown = python("import json, pathlib; from worldreset.adapters.registry import specs; "
                   "import worldreset.adapters as a; "
                   "print(json.dumps([sorted(specs()), [str(pathlib.Path(p).resolve()) for p in a.__path__]]))")
    ids, path = json.loads(shown.stdout)
    assert ids == real_source_ids() and path == [str(ROOT / "src" / "worldreset" / "adapters")]


@pytest.mark.parametrize(("code", "error"), [
    # The research catalog reads the registry once, at import: registering later would leave the
    # fixture Sources out of the search Tools while the registry lists them.
    ("import worldreset.research.catalog; import fixture_sources; fixture_sources.register()",
     "RuntimeError: register the fixture Sources before importing worldreset.research.catalog"),
    # A fixture package named like a real one would be shadowed by it, or shadow it.
    (("import fixture_sources, pathlib, tempfile; root = pathlib.Path(tempfile.mkdtemp()); "
      "(root / 'reddit_submissions').mkdir(); (root / 'reddit_submissions' / '__init__.py').write_text(''); "
      "fixture_sources.ROOT = root; fixture_sources.register()"),
     "ValueError: fixture packages ['reddit_submissions'] would shadow real Source packages"),
])
def test_registration_refuses_what_would_hide_a_source(code: str, error: str) -> None:
    failed = python(code)
    assert failed.returncode != 0 and error in failed.stderr, failed.stderr
