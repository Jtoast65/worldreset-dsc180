"""Capture sidecars preserve byte identity and redirect-safe repeatability."""

import hashlib
from datetime import UTC, datetime

import httpx
import pytest

from worldreset.adapters import capture


def test_capture_redirect_reuses_original_request_and_first_time(tmp_path, monkeypatch) -> None:
    original_client = httpx.Client
    calls = []

    def respond(request):
        calls.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "https://example.test/final"})
        return httpx.Response(200, content=b"exact bytes", headers={"content-type": "text/plain"})

    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(capture.httpx, "Client", lambda **kwargs: original_client(
        transport=transport, **kwargs))
    first = capture.capture_url(tmp_path, "one.bin", "https://example.test/start")
    second = capture.capture_url(tmp_path, "one.bin", "https://example.test/start")
    assert first == second
    assert first.url == "https://example.test/final"
    assert first.requested_url == "https://example.test/start"
    assert first.as_provenance()["raw_locator"] == "one.bin"
    assert len(calls) == 2  # Only the original redirected fetch used the network.


def test_capture_changed_bytes_rejected_and_sidecar_validated(tmp_path) -> None:
    timestamp = datetime(2026, 9, 30, tzinfo=UTC)
    first = capture.record_capture(tmp_path, "x", "https://example.test/x", b"old",
                                   captured_at=timestamp)
    repeated = capture.record_capture(tmp_path, "x", "https://example.test/x", b"old",
                                      captured_at=timestamp.replace(hour=1))
    assert repeated.captured_at == first.captured_at
    with pytest.raises(FileExistsError):
        capture.record_capture(tmp_path, "x", "https://example.test/x", b"new",
                               captured_at=timestamp)
    (tmp_path / "x").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="capture bytes changed"):
        capture.load_capture(tmp_path, "x")


def test_file_listed_in_a_bulk_manifest_is_verified_against_its_digest(tmp_path) -> None:
    finished = datetime(2026, 9, 29, 13, 46, tzinfo=UTC)
    (tmp_path / "2026" / "08").mkdir(parents=True)
    (tmp_path / "2026" / "08" / "day.parquet").write_bytes(b"day bytes")
    digest = hashlib.sha256(b"day bytes").hexdigest()
    listed = capture.load_listed_capture(tmp_path, "2026/08/day.parquet", url="https://example.test/day",
                                         sha256=digest, size=9, captured_at=finished)
    assert (listed.locator, listed.sha256, listed.size, listed.captured_at) == (
        "2026/08/day.parquet", digest, 9, finished)
    with pytest.raises(ValueError, match="digest or size mismatch"):
        capture.load_listed_capture(tmp_path, "2026/08/day.parquet", url="https://example.test/day",
                                    sha256=digest, size=10, captured_at=finished)
