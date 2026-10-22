"""Paced immutable HTTP captures. Metadata projections omit account identifiers."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlsplit

import httpx

from worldreset.adapters.capture import load_capture, record_capture

from .parser import ParseError


def name_for(url, suffix="json"):
    return "raw/" + hashlib.sha256(url.encode()).hexdigest()[:24] + "." + suffix


def same_url(a, b):
    x, y = urlsplit(a), urlsplit(b)
    return (x.scheme, x.netloc, x.path, sorted(parse_qsl(x.query)), x.fragment) == (
        y.scheme,
        y.netloc,
        y.path,
        sorted(parse_qsl(y.query)),
        y.fragment,
    )


def metadata_projection(data):
    return {k: data[k] for k in ("id", "name", "description", "attribution") if k in data} | {
        "columns": [
            {k: c[k] for k in ("fieldName", "name", "dataTypeName") if k in c}
            for c in data["columns"]
            if not c["fieldName"].startswith(":")
        ]
    }


def catalog_projection(data):
    return {
        "resultSetSize": data["resultSetSize"],
        "results": [
            {
                "id": r["resource"]["id"],
                "name": r["resource"]["name"],
                "tags": r["classification"].get("domain_tags", []),
            }
            for r in data["results"]
        ],
    }


class Fetcher:
    def __init__(self, root, client, sleep=time.sleep):
        self.root, self.client, self.sleep = root, client, sleep

    def fetch(self, url, suffix="json", projection=None):
        filename = name_for(url, suffix)
        effective = url + ("#projection=" + projection if projection else "")
        if (self.root / filename).exists():
            capture = load_capture(self.root, filename)
            if not same_url(capture.requested_url, url) or not same_url(capture.url, effective):
                raise ParseError("capture_origin_mismatch")
            status = json.loads(load_capture(self.root, filename + ".http.json").path.read_bytes())[
                "status"
            ]
            if status != 200:
                raise ParseError("http_status_or_wrong_origin")
            return capture
        for attempt in range(6):
            response = None
            try:
                response = self.client.get(url, follow_redirects=True)
                if response.status_code == 429 or response.status_code >= 500:
                    response.raise_for_status()
                if not same_url(str(response.url), url):
                    raise ParseError("http_redirect_or_wrong_origin")
                body = response.content
                status = response.status_code
                if projection and status == 200:
                    project = {"schema": metadata_projection, "catalog": catalog_projection}[
                        projection
                    ]
                    body = json.dumps(
                        {
                            "source_sha256": hashlib.sha256(body).hexdigest(),
                            "projection": projection,
                            "data": project(response.json()),
                        },
                        sort_keys=True,
                    ).encode()
                now = datetime.now(UTC)
                record_capture(
                    self.root,
                    filename + ".http.json",
                    url + "#response",
                    json.dumps({"status": status, "url": str(response.url)}).encode(),
                    captured_at=now,
                    content_type="application/json",
                )
                artifact = record_capture(
                    self.root,
                    filename,
                    url,
                    body,
                    captured_at=now,
                    final_url=effective,
                    content_type=response.headers.get("content-type"),
                )
                if status != 200:
                    raise ParseError("http_status_or_wrong_origin")
                return artifact
            except (httpx.TransportError, httpx.HTTPStatusError):
                if attempt == 5:
                    raise
                delay = 2 ** (attempt + 1)
                if response is not None:
                    try:
                        delay = max(delay, float(response.headers.get("Retry-After", 0)))
                    except ValueError:
                        pass
                self.sleep(min(delay, 300))
            finally:
                self.sleep(1)


def load_http(recorder, url, suffix="json", projection=None):
    filename = name_for(url, suffix)
    capture = recorder.load(filename)
    proof = recorder.load(filename + ".http.json")
    expected = url + ("#projection=" + projection if projection else "")
    if (
        not same_url(capture.requested_url, url)
        or not same_url(capture.url, expected)
        or proof.url != url + "#response"
        or proof.requested_url != url + "#response"
    ):
        raise ParseError("capture_origin_mismatch")
    info = json.loads(proof.path.read_bytes())
    if info["status"] != 200 or not same_url(info["url"], url):
        raise ParseError("http_status_or_wrong_origin")
    return capture
