"""Fixtures for the adapter tests."""

from __future__ import annotations

import pytest

from worldreset.adapters import wayback


class ArchiveClock:
    """Stands in for the ``time`` module inside ``worldreset.adapters.wayback``: a sleep moves the
    clock on at once, so pauses and retry waits cost no real time."""

    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def archive_clock(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> ArchiveClock:
    """Every test that sends the Archive a request uses this: the Wayback module paces and retries
    on a fake clock, with a pace file of its own (never the machine's, which real acquisitions
    share)."""
    clock = ArchiveClock()
    monkeypatch.setattr(wayback, "time", clock)
    monkeypatch.setattr(wayback, "PACE_FILE", tmp_path_factory.mktemp("archive") / "pace")
    return clock
