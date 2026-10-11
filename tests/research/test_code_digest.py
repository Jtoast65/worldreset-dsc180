"""The digest of the code a function reaches inside the package (research/code_digest.py)."""

from __future__ import annotations

import functools
import importlib.util
import sys
from pathlib import Path

from worldreset.research.code_digest import reached_code_digest


def load(name: str, path: Path, monkeypatch):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def digest_with(helper: str, tmp_path: Path, monkeypatch, entry: str = "title") -> str:
    """Load a helper and a module whose ``title`` uses it, both under the package, and digest
    ``title``: the title module's own text is the same in every call."""
    directory = tmp_path / f"v{len(list(tmp_path.iterdir()))}"
    directory.mkdir()
    (directory / "helper.py").write_text(helper)
    (directory / "titles.py").write_text(
        "from worldreset.probe_helper import TABLE, label, partly\n\n\n"
        "def title(record):\n    return label(record) + TABLE['x'](record)\n\n\n"
        "def cycle(record):\n    return cycle(record)\n\n\n"
        "shared = partly\n")
    load("worldreset.probe_helper", directory / "helper.py", monkeypatch)
    module = load("worldreset.probe_titles", directory / "titles.py", monkeypatch)
    return reached_code_digest(getattr(module, entry))


HELPER = """import functools


def label(record):
    return {label!r}


def tail(record, sep={sep!r}):
    return sep


TABLE = {{"x": tail}}
WORDS = frozenset({{"alpha", "beta", "gamma", "delta"}})
partly = functools.partial(tail, sep={sep!r})
"""


def test_a_change_anywhere_the_title_reaches_changes_the_digest(tmp_path, monkeypatch) -> None:
    base = digest_with(HELPER.format(label="A", sep="-"), tmp_path, monkeypatch)
    assert digest_with(HELPER.format(label="A", sep="-"), tmp_path, monkeypatch) == base
    assert digest_with(HELPER.format(label="B", sep="-"), tmp_path, monkeypatch) != base   # helper code
    assert digest_with(HELPER.format(label="A", sep="+"), tmp_path, monkeypatch) != base   # a default via a table
    shared = digest_with(HELPER.format(label="A", sep="-"), tmp_path, monkeypatch, "shared")
    assert digest_with(HELPER.format(label="A", sep="+"), tmp_path, monkeypatch, "shared") != shared  # a partial
    assert digest_with(HELPER.format(label="A", sep="-"), tmp_path, monkeypatch, "cycle")          # recursion ends


def test_closures_and_code_outside_the_package() -> None:
    def factory(prefix):
        def title(record):
            return prefix + str(record)
        return title

    here = factory.__module__                  # this test module, as a package of its own
    assert reached_code_digest(factory("a"), package=here) != reached_code_digest(factory("b"), package=here)
    # Outside the package only a function's name counts, so its closure does not.
    assert reached_code_digest(factory("a")) == reached_code_digest(factory("b"))
    assert reached_code_digest(functools.partial(len)) == reached_code_digest(functools.partial(len))
