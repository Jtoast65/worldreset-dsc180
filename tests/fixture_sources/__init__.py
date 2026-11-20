"""Fixture Sources: Source packages that are registered only while the tests run.

The shared code (projection, search, read, publication, the research Tools) never names a
Source: it reads what each Source declares in its ``SPEC`` (catalog fields with their types
and formats, the form, the version policy, the payload shape; see
``worldreset/adapters/spec.py``). The shared tests exercise each kind of declaration through a
Source that makes it. The packages in this directory make those declarations, so the shared
tests do not depend on which real Sources the repository ships:

- ``fixture-vintaged-table``: a table of values by period and release vintage (``replace``
  versions named by ``vintage_month``; upper, quarter and month formats).
- ``fixture-survey-distribution``: a table of probability distributions (integer filters, a
  list value, two version fields).
- ``fixture-candles``: a table of time-keyed rows with no versions (a datetime filter, upper and
  lower formats, a ``combine`` line).
- ``fixture-amended-filing``: HTML filings with ``amend`` versions, a cover page, an integer
  ``cik``, a ``contains`` text filter and a date format.
- ``fixture-image-advisory``: plain-text advisories and image Records with attachments
  (``replace`` versions named by a boolean); it has a small Adapter and ``sample.py``.
- ``fixture-wiki-revisions``: wikitext revisions (``replace`` versions named by integer fields).
- ``fixture-narrative-table``: one headed narrative section with a native table (the
  ``section`` handler and ``table_field``).
- ``fixture-snapshot-table``: a leaderboard read only as whole snapshots: row versions and
  tombstones from ``snapshot_rows`` (``replace`` versions named by ``snapshot``); it has a small
  Adapter and ``sample.py``.
- ``fixture-statement-rates``: statements (documents) and the rate decisions in them as table
  rows (``table_kinds``), the rows in another vertical (``vertical_of``); it has a small Adapter
  and ``sample.py``.

Each package follows the Source package contract of ``src/worldreset/adapters/``: its
``__init__.py`` defines ``SPEC`` and stays light, its id is the package name with "_" replaced
by "-", and it has an ``adapter.py`` only when a test runs its Adapter. Every id starts with
``fixture-``, and the catalogs say "(tests only)".

:func:`register` appends this directory to the search path (``__path__``) of the
``worldreset.adapters`` package. The registry's own discovery (``registry.specs()``) then finds
these packages exactly as it finds the real ones and imports them as
``worldreset.adapters.<package>``, so code that follows module names (``adapter_class``, the
code digest behind a projection identity) treats them like real Sources. ``tests/conftest.py``
calls it once per session, before any test module is imported. Nothing in ``src/`` knows this
directory: a process outside pytest registers only the real Sources.
"""

from __future__ import annotations

import importlib
import pkgutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
PREFIX = "fixture-"
# Reads the registry once, at import (``catalog.SOURCES``); it must see the fixture Sources.
_READS_REGISTRY_AT_IMPORT = "worldreset.research.catalog"


def register() -> None:
    """Make every package in this directory a registered Source for this process.

    Idempotent. Raises when a module that freezes the registry at import was imported first,
    or when a fixture package would shadow a real one.
    """
    from worldreset import adapters
    from worldreset.adapters import registry

    if str(ROOT) not in adapters.__path__:
        if _READS_REGISTRY_AT_IMPORT in sys.modules:
            raise RuntimeError(f"register the fixture Sources before importing {_READS_REGISTRY_AT_IMPORT}: "
                               "it reads the registry once, at import")
        real = {module.name for module in pkgutil.iter_modules(adapters.__path__)}
        clashes = sorted(real & {module.name for module in pkgutil.iter_modules([str(ROOT)])})
        if clashes:
            raise ValueError(f"fixture packages {clashes} would shadow real Source packages")
        adapters.__path__.append(str(ROOT))
        # specs() and source_ids() are cached; whatever they returned before is stale now.
        registry.specs.cache_clear()
        registry.source_ids.cache_clear()
    unprefixed = [source_id for source_id in fixture_source_ids() if not source_id.startswith(PREFIX)]
    if unprefixed:
        raise ValueError(f"fixture Source ids must start with {PREFIX!r}: {unprefixed}")


def is_fixture_source(source_id: str) -> bool:
    """Whether a registered Source's package lives in this directory (not in ``src/``)."""
    from worldreset.adapters.registry import package_name

    package = importlib.import_module(f"worldreset.adapters.{package_name(source_id)}")
    return Path(package.__file__).resolve().parent.parent == ROOT


def fixture_source_ids() -> list[str]:
    """The registered fixture Sources, by id."""
    from worldreset.adapters.registry import specs

    return [source_id for source_id in specs() if is_fixture_source(source_id)]


def real_source_ids() -> list[str]:
    """The registered Sources the repository ships (``src/worldreset/adapters/``), by id."""
    from worldreset.adapters.registry import specs

    return [source_id for source_id in specs() if not is_fixture_source(source_id)]


def write_sample(source_id: str, raw_root: Path) -> dict[str, Any]:
    """Write the small Raw-capture sample of a fixture Source with an Adapter (its ``sample.py``)
    under ``raw_root``; return its selection."""
    from worldreset.adapters.registry import package_name

    sample = importlib.import_module(f"worldreset.adapters.{package_name(source_id)}.sample")
    return sample.write_sample(raw_root)
