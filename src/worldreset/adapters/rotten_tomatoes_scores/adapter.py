"""Rotten Tomatoes scores from Wayback page captures (see README.md)."""

from __future__ import annotations

import gzip
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "rotten-tomatoes-scores"
ARCHETYPE = "web_page_snapshots"
ADAPTER_VERSION = "rotten-tomatoes-scores-v1"
LICENSE_TAG = "fandango:rottentomatoes-terms:wayback-only-no-training"
_SCORE_FIELDS = ("tomatometer", "review_count", "audience_score", "audience_count",
                 "certified", "audience_verified")


def _open(body: bytes) -> str:
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body.decode("utf-8", "replace")


def _instant(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _int(value: str | None) -> int | None:
    if value is None:
        return None
    text = value.strip().replace(",", "").rstrip("%")
    return int(text) if text.isdigit() else None


def _reject(html: str) -> str | None:
    lowered = html.lower()
    if "just a moment" in lowered or "captcha" in lowered or "access denied" in lowered:
        return "bot_wall"
    if "soft 404" in lowered or "we can't find" in lowered or "page not found" in lowered:
        return "soft_404"
    if "<title>redirect" in lowered or "got an http 3" in lowered:
        return "redirect"
    return None


def _attrs(tag: str) -> dict[str, str]:
    return {key.lower(): value for key, value in re.findall(r"([A-Za-z]+)=\"([^\"]*)\"", tag)}


def _title(html: str) -> str:
    match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\s+", " ", match.group(1)).strip() if match else ""
    return text.split(" - ")[0].strip() or text


def _scores(html: str) -> dict[str, Any] | None:
    """Scores from one layout era, or None when the layout is not one this Source reads."""
    board = re.search(r"<score-board\b[\s\S]*?>", html, re.IGNORECASE)
    media = re.search(r"<media-scorecard\b[\s\S]*?>", html, re.IGNORECASE)
    critics = re.search(r"criticsScore[\"']?\s*[:=]\s*[\"']?(\d+)", html)
    audience = re.search(r"audienceScore[\"']?\s*[:=]\s*[\"']?(\d+)", html)
    if media is not None or (critics and audience and board is None):
        attrs = _attrs(media.group(0)) if media else {}
        values = _blank()
        values["tomatometer"] = _int(attrs.get("criticsscore")) or (_int(critics.group(1)) if critics else None)
        values["audience_score"] = _int(attrs.get("audiencescore")) or (_int(audience.group(1)) if audience else None)
        values["certified"] = "certified" in html.lower()
        values["audience_verified"] = "verified" in html.lower() and "popcornmeter" in html.lower()
        values["review_count"] = _review_count(html)
        return values if values["tomatometer"] is not None or values["audience_score"] is not None else None
    if board is not None:
        attrs = _attrs(board.group(0))
        values = _blank()
        values["tomatometer"] = _int(attrs.get("tomatometerscore"))
        values["audience_score"] = _int(attrs.get("audiencescore"))
        state = (attrs.get("tomatometerstate") or "").lower()
        values["certified"] = "certified" in state
        values["audience_verified"] = "verified" in (attrs.get("audiencestate") or "").lower()
        values["review_count"] = _review_count(html)
        return values if values["tomatometer"] is not None or values["audience_score"] is not None else None
    meters = [int(item) for item in re.findall(r"meter-value[\s\S]{0,120}?(\d+)\s*%", html, re.IGNORECASE)]
    if not meters:
        return None
    values = _blank()
    values["tomatometer"] = meters[0]
    if len(meters) > 1:
        values["audience_score"] = meters[1]
    values["review_count"] = _review_count(html)
    values["certified"] = "certified" in html.lower() and "fresh" in html.lower()
    return values


def _blank() -> dict[str, Any]:
    return {"tomatometer": None, "review_count": None, "audience_score": None, "audience_count": None,
            "certified": False, "audience_verified": False}


def _review_count(html: str) -> int | None:
    match = re.search(r"ratingCount\"?\s*[:=]\s*\"?(\d+)", html)
    if match:
        return int(match.group(1))
    counted = re.search(r"Reviews Counted:\s*([\d,]+)", html, re.IGNORECASE)
    return _int(counted.group(1)) if counted else None


def _identity(scores: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(scores[key] for key in _SCORE_FIELDS)


class RottenTomatoesScoresAdapter:
    """One Record per film-page state. Identical extracted scores collapse; bad pages are counted."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        aliases = {}
        films = []
        for film in self.selection.get("films") or []:
            path = film["path"]
            films.append(path)
            aliases[path] = path
            for alias in film.get("aliases") or []:
                aliases[alias] = path
        grouped: dict[str, list[dict[str, Any]]] = {path: [] for path in films}
        rejected: dict[str, int] = {}
        for item in self.selection.get("captures") or []:
            path = aliases.get(item.get("path"), item.get("path"))
            if path not in grouped:
                grouped[path] = []
            self._one(recorder, item, grouped[path], rejected)
        for path, captures in grouped.items():
            usable = [item for item in captures if item.get("scores")]
            if not usable:
                recorder.gap(path, "no_usable_capture")
                continue
            previous: tuple[Any, ...] | None = None
            for item in sorted(usable, key=lambda item: item["captured_at"]):
                identity = _identity(item["scores"])
                if identity == previous:
                    continue
                previous = identity
                self._record(recorder, path, item)
        return recorder.finish(extras={"rejected_captures": rejected} if rejected else None)

    def _one(self, recorder: RunRecorder, item: dict[str, Any], bucket: list[dict[str, Any]],
             rejected: dict[str, int]) -> None:
        filename = item["filename"]
        try:
            capture = recorder.load(filename)
            html = _open(capture.path.read_bytes())
        except (OSError, ValueError, KeyError, TypeError) as error:
            recorder.gap(filename, f"snapshot_invalid:{error}")
            return
        reason = _reject(html)
        scores = None if reason else _scores(html)
        if scores is None:
            reason = reason or "unknown_layout"
            rejected[reason] = rejected.get(reason, 0) + 1
            bucket.append({"captured_at": _instant(item["captured_at"]), "scores": None})
            return
        bucket.append({"captured_at": _instant(item["captured_at"]), "scores": scores,
                       "title": _title(html), "provenance": capture.as_provenance(), "url": capture.url})

    def _record(self, recorder: RunRecorder, path: str, item: dict[str, Any]) -> None:
        captured: datetime = item["captured_at"]
        vintage = captured.strftime("%Y-%m-%dT%H:%M:%SZ")
        payload = dict(item["scores"])
        payload["path"] = path
        payload["title"] = item["title"]
        payload["since"] = vintage
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:{path}:{vintage}", source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=path, vintage_key=vintage, native_order=vintage, available_at=captured,
            availability=AvailabilityEvidence("exact", "exact_payload_capture", item["url"]),
            payload_kind="score", payload=payload, provenance=dict(item["provenance"]),
            license_tag=LICENSE_TAG))
