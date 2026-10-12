"""Discover every Source package under ``worldreset/adapters/``.

Adding a Source means adding a package that defines ``SPEC`` (see ``spec.py``); no shared
file lists Sources. Discovery imports only each package's light ``__init__.py``; an Adapter's
parser dependencies load when :func:`adapter_class` is called for a run. :func:`run_adapter`
runs a Source's Adapter over its Raw captures and selection, as the dry run and publication do.
"""

from __future__ import annotations

import json
import pkgutil
from collections.abc import Callable
from functools import cache
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worldreset.adapters.spec import SourceSpec

if TYPE_CHECKING:
    from worldreset.core.models import AdapterRun


def package_name(source_id: str) -> str:
    """The package that holds a Source: its id with "-" replaced by "_"."""
    return source_id.replace("-", "_")


@cache
def specs() -> dict[str, SourceSpec]:
    """Every registered Source, keyed and ordered by Source id."""
    import worldreset.adapters as root

    found: dict[str, SourceSpec] = {}
    for module in pkgutil.iter_modules(root.__path__):
        if not module.ispkg or module.name.startswith("_"):
            continue
        package = import_module(f"{root.__name__}.{module.name}")
        spec = getattr(package, "SPEC", None)
        if not isinstance(spec, SourceSpec):
            raise TypeError(f"{package.__name__} must define SPEC = SourceSpec(...)")
        if package_name(spec.source_id) != module.name:
            raise ValueError(f"Source {spec.source_id!r} must live in package "
                             f"{package_name(spec.source_id)!r}, not {module.name!r}")
        found[spec.source_id] = spec
    return dict(sorted(found.items()))


def spec(source_id: str) -> SourceSpec:
    """One registered Source; ``KeyError`` names the known ids when it is not registered."""
    try:
        return specs()[source_id]
    except KeyError:
        raise KeyError(f"unknown Source {source_id!r}; registered: {', '.join(specs())}") from None


@cache
def source_ids() -> frozenset[str]:
    return frozenset(specs())


def adapter_class(source_id: str) -> type[Any]:
    """Import one Source's Adapter only when a run needs it."""
    declared = spec(source_id)
    module = import_module(f"worldreset.adapters.{package_name(source_id)}.adapter")
    return getattr(module, declared.adapter)


def _acquire_module(source_id: str) -> Any:
    """The Source's ``acquire`` module, or None when it has none."""
    spec(source_id)
    name = f"worldreset.adapters.{package_name(source_id)}.acquire"
    try:
        return import_module(name)
    except ModuleNotFoundError as error:
        if error.name == name:
            return None
        raise


def acquire_function(source_id: str) -> Callable[..., dict[str, Any]] | None:
    """The Source's ``acquire(raw_root, selection, *, contact_email=None)``, or None when it has
    no ``acquire.py``."""
    module = _acquire_module(source_id)
    return module.acquire if module else None


def sample_selection(source_id: str) -> dict[str, Any] | None:
    """The selection of the Source's small sample (``SAMPLE`` in its ``acquire.py``), or None
    when it has no ``acquire.py`` or no ``SAMPLE``."""
    module = _acquire_module(source_id)
    return getattr(module, "SAMPLE", None) if module else None


def load_adapter(source_id: str, raw_root: Path, selection_file: Path | None = None) -> Any:
    """A Source's Adapter over its Raw captures in ``raw_root``, with the selection read from
    ``selection_file`` (by default ``<raw_root>/selection.json``)."""
    raw_root = Path(raw_root)
    selection = json.loads((selection_file or raw_root / "selection.json").read_text())
    return adapter_class(source_id)(raw_root, selection)


def run_adapter(source_id: str, raw_root: Path, *, run_id: str,
                selection_file: Path | None = None) -> AdapterRun:
    """Run a Source's Adapter (see :func:`load_adapter`); nothing is staged or published."""
    run = load_adapter(source_id, raw_root, selection_file).run(run_id=run_id)
    if run.source_id != source_id:
        raise ValueError(f"the Adapter of {source_id} returned a run of {run.source_id}")
    return run
