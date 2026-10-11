"""Shared test configuration.

The fixture Sources in ``tests/fixture_sources/`` join the registry once per session, before
any test module is imported (``pytest_configure``): the shared tests exercise each kind of
Source declaration through them, whichever real Sources the repository ships. A module that
reads the registry at import (the research catalog) must not be imported before that, so this
file imports no ``worldreset.research`` module at its top.

News is served by ``news-hybrid`` by default, which needs an embedding server and vector
segments. Tests run without either, so they serve news with exact BM25 through the same trusted
override a developer sets on a laptop without an embedding server. A service, app or publication
built without ``settings`` reads ``WORLDRESET_RETRIEVERS`` from the environment when it is
built, so the autouse fixture below sets it. A test that constructs a service, a ``Retrieval`` or
a Retriever with other settings passes a ``RetrievalSettings`` value instead (``bm25_settings``
is this default as a value); ``tests/api/test_hybrid_search.py`` checks the default itself.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import fixture_sources
import pytest

if TYPE_CHECKING:
    from worldreset.research.retrieval import RetrievalSettings

BM25_NEWS = '{"forecast-news": "exact-bm25"}'


def pytest_configure(config: pytest.Config) -> None:
    fixture_sources.register()


@pytest.fixture(autouse=True)
def news_on_exact_bm25(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORLDRESET_RETRIEVERS", BM25_NEWS)


@pytest.fixture
def bm25_settings() -> RetrievalSettings:
    """News on exact BM25, nothing else configured: the autouse default as a value."""
    from worldreset.research.retrieval import RetrievalSettings

    return RetrievalSettings(retrievers={"forecast-news": "exact-bm25"})
