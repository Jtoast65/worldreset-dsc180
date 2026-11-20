"""Retain exact upstream bytes with a small, verifiable acquisition sidecar.

The sidecar's time proves these particular bytes existed at capture. It does
not claim the provider first published them then or make subject dates public.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from worldreset.core.models import require_utc

DEFAULT_MAX_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class CapturedArtifact:
    path: Path
    locator: str
    url: str
    requested_url: str
    captured_at: datetime
    content_type: str | None
    sha256: str
    size: int

    def as_provenance(self) -> dict[str, str | int | None]:
        return {
            "raw_locator": self.locator, "raw_sha256": self.sha256,
            "raw_bytes": self.size, "url": self.url,
            "acquired_at": self.captured_at.isoformat(), "content_type": self.content_type,
        }


def _destination(raw_root: Path, filename: str) -> Path:
    root = Path(raw_root).resolve()
    path = (root / filename).resolve()
    if path == root or root not in path.parents:
        raise ValueError("capture filename must stay beneath raw_root")
    return path


def _sidecar(path: Path) -> Path:
    return path.with_name(path.name + ".capture.json")


def load_capture(raw_root: Path, filename: str) -> CapturedArtifact:
    """Validate the sidecar and retained bytes before a parser trusts either."""
    path = _destination(raw_root, filename)
    metadata = json.loads(_sidecar(path).read_text())
    data = path.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    if sha256 != metadata["sha256"] or len(data) != metadata["bytes"]:
        raise ValueError(f"capture bytes changed: {path}")
    captured_at = require_utc(datetime.fromisoformat(metadata["captured_at"]), "captured_at")
    if not metadata["url"]:
        raise ValueError("capture URL missing")
    return CapturedArtifact(path, str(path.relative_to(Path(raw_root).resolve())),
                            metadata["url"], metadata.get("requested_url", metadata["url"]),
                            captured_at,
                            metadata.get("content_type"), sha256, len(data))


def load_listed_capture(
    raw_root: Path, filename: str, *, url: str, sha256: str, size: int,
    captured_at: datetime, content_type: str | None = None,
) -> CapturedArtifact:
    """Verify a file that a bulk download manifest lists, instead of a sidecar.

    A bulk download (a dataset revision's day files) records each file's digest, size and the
    download time once, in its own manifest; the caller reads that manifest. The result has the
    same shape as ``load_capture``'s, so a run's Adapter-run Manifest lists both alike.
    """
    if not url:
        raise ValueError("capture URL missing")
    path = _destination(raw_root, filename)
    digest = hashlib.sha256()
    with path.open("rb") as stream:     # streamed: bulk files can be large
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != sha256 or path.stat().st_size != size:
        raise ValueError("manifest digest or size mismatch")
    return CapturedArtifact(path, str(path.relative_to(Path(raw_root).resolve())), url, url,
                            require_utc(captured_at, "captured_at"), content_type, sha256, size)


def record_capture(
    raw_root: Path, filename: str, url: str, body: bytes, *,
    captured_at: datetime, content_type: str | None = None,
    final_url: str | None = None,
) -> CapturedArtifact:
    """Record acquired bytes once; changed bytes need a new vintage filename."""
    if not url:
        raise ValueError("capture URL missing")
    captured_at = require_utc(captured_at, "captured_at")
    path = _destination(raw_root, filename)
    if path.exists() or _sidecar(path).exists():
        prior = load_capture(raw_root, filename)
        if prior.sha256 != hashlib.sha256(body).hexdigest() or prior.requested_url != url:
            raise FileExistsError(f"different capture already retained at {path}")
        return prior
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = {
        "requested_url": url, "url": final_url or url,
        "captured_at": captured_at.isoformat(), "content_type": content_type,
        "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
    }
    # Exclusive creation prevents a concurrent retry from replacing a capture.
    with path.open("xb") as stream:
        stream.write(body)
    try:
        with _sidecar(path).open("x", encoding="utf-8") as stream:
            json.dump(metadata, stream, sort_keys=True)
            stream.write("\n")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return load_capture(raw_root, filename)


def capture_url(
    raw_root: Path, filename: str, url: str, *,
    headers: Mapping[str, str] | None = None, timeout: float = 30.0,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> CapturedArtifact:
    """Fetch one bounded artifact; reuse an already validated exact capture."""
    path = _destination(raw_root, filename)
    if path.exists() or _sidecar(path).exists():
        prior = load_capture(raw_root, filename)
        if prior.requested_url != url:
            raise FileExistsError(f"capture URL differs at {path}")
        return prior
    request_headers = {"User-Agent": "WorldReset-research/0.1 (source archive capture)"}
    request_headers.update(headers or {})
    chunks: list[bytes] = []
    size = 0
    with (httpx.Client(timeout=timeout, follow_redirects=True, headers=request_headers) as client,
          client.stream("GET", url) as response):
        response.raise_for_status()
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > max_bytes:
                raise ValueError(f"capture exceeds {max_bytes} bytes: {url}")
            chunks.append(chunk)
        # The time is after complete receipt, thus a conservative existence bound.
        captured_at = datetime.now(UTC)
        final_url = str(response.url)
        content_type = response.headers.get("content-type")
    return record_capture(raw_root, filename, url, b"".join(chunks),
                          captured_at=captured_at, content_type=content_type,
                          final_url=final_url)


def write_selection(raw_root: Path, selection: Mapping[str, Any], *, sort_keys: bool = False,
                    keep_existing: bool = False) -> Path:
    """Write the ``selection.json`` an Adapter run reads next to its Raw captures.

    With ``keep_existing`` an existing, different selection is an error rather than silently
    replaced: the retained captures may have been chosen for it.
    """
    path = Path(raw_root) / "selection.json"
    body = json.dumps(selection, indent=2, sort_keys=sort_keys) + "\n"
    if keep_existing and path.exists():
        if path.read_text() != body:
            raise FileExistsError(f"selection changed; inspect before replacing {path}")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


def contact_headers(contact_email: str | None) -> dict[str, str]:
    """A contact-bearing User-Agent, which some providers require.

    The address is only ever the one the caller passes (``--contact-email``): an address sent to
    a provider is a choice, so nothing is taken from the machine (git's user.email, say). Without
    one it refuses, rather than send an anonymous request.
    """
    if not contact_email or "@" not in contact_email:
        raise SystemExit("Provide --contact-email for the providers' contact-bearing User-Agent")
    return {"User-Agent": f"WorldReset research ({contact_email})"}
