"""Resumable stages for the provisional Politics & elections QA pilot."""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from question_pipeline.qa.llm import JSONModel, ModelResponse
from question_pipeline.qa.model import (
    QA_DOMAIN,
    SCHEMA_VERSION,
    QACandidate,
    QACandidateFormatError,
    parse_qa_candidate,
    qa_candidate_json,
)
from question_pipeline.qa.review import DIMENSIONS, REVIEW_RUBRIC, REVIEW_VERSION
from question_pipeline.qa.validate import (
    AuthorityRegistry,
    ValidationFinding,
    validate_candidates,
)

PIPELINE_VERSION = "politics-qa-pipeline-v0.4"
PROMPT_VERSION = "politics-qa-prompts-v3"
GENERATION_BATCH_SIZE = 1
GENERATION_SCHEMA_ATTEMPTS = 3
AUTO_REVIEW_SCHEMA_ATTEMPTS = 3
_TOKEN = re.compile(r"[a-z0-9]+")


class PipelineError(RuntimeError):
    """A stage cannot produce a trustworthy artifact."""


@dataclass(frozen=True)
class PipelineConfig:
    evidence_file: Path
    authorities_file: Path
    output_dir: Path
    candidate_count: int = 20
    select_count: int = 5
    seed: int = 20261016
    similarity_threshold: float = 0.45

    @classmethod
    def from_file(cls, path: Path) -> PipelineConfig:
        raw = _read_json(path)
        if not isinstance(raw, Mapping):
            raise TypeError("pipeline config must be a JSON object")
        base = path.resolve().parent

        def resolved(key: str) -> Path:
            value = raw.get(key)
            if not isinstance(value, str) or not value:
                raise ValueError(f"config.{key} must be a path")
            candidate = Path(value)
            return candidate if candidate.is_absolute() else base / candidate

        return cls(
            evidence_file=resolved("evidence_file"),
            authorities_file=resolved("authorities_file"),
            output_dir=resolved("output_dir"),
            candidate_count=_positive_int(raw.get("candidate_count", 20), "candidate_count"),
            select_count=_positive_int(raw.get("select_count", 5), "select_count"),
            seed=int(raw.get("seed", 20261016)),
            similarity_threshold=float(raw.get("similarity_threshold", 0.45)),
        )


def _positive_int(value: object, key: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"config.{key} must be a positive integer")
    return value


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise PipelineError(f"cannot read JSON from {path}: {error}") from error


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)


def _read_jsonl(path: Path) -> list[Any]:
    try:
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    except (OSError, json.JSONDecodeError) as error:
        raise PipelineError(f"cannot read JSONL from {path}: {error}") from error


def _write_jsonl(path: Path, values: Sequence[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n" for value in values)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(body)
    temporary.replace(path)


def _digest(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise PipelineError(f"cannot digest input {path}: {error}") from error


def _iso_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _parse_time(value: object, key: str) -> datetime:
    if not isinstance(value, str):
        raise PipelineError(f"{key} must be an ISO time with a zone")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise PipelineError(f"{key} is not an ISO time: {value!r}") from error
    if parsed.tzinfo is None:
        raise PipelineError(f"{key} has no zone")
    return parsed.astimezone(UTC)


class QAPipeline:
    """Run and resume one QA pilot in ``config.output_dir``."""

    def __init__(self, config: PipelineConfig, model: JSONModel) -> None:
        if config.select_count > config.candidate_count:
            raise ValueError("select_count cannot exceed candidate_count")
        if not 0 <= config.similarity_threshold <= 1:
            raise ValueError("similarity_threshold must be between 0 and 1")
        self.config = config
        self.model = model
        self.output = config.output_dir
        self.candidates_path = self.output / "candidates.jsonl"
        self.findings_path = self.output / "validation.jsonl"
        self.duplicates_path = self.output / "duplicates.jsonl"
        self.auto_review_path = self.output / "auto-review.jsonl"
        self.human_review_path = self.output / "human-review.jsonl"
        self.accepted_path = self.output / "accepted.jsonl"
        self.rejected_path = self.output / "rejected.jsonl"
        self.responses_path = self.output / "model-responses.jsonl"
        self.manifest_path = self.output / "manifest.json"
        self.evidence = self._load_evidence()
        authorities = _read_json(config.authorities_file)
        if not isinstance(authorities, Mapping):
            raise PipelineError("authority registry must be a JSON object")
        self.authorities = AuthorityRegistry.from_json(authorities)
        self._manifest = self._load_or_create_manifest()

    def _load_evidence(self) -> dict[str, Any]:
        value = _read_json(self.config.evidence_file)
        if not isinstance(value, Mapping):
            raise PipelineError("evidence bundle must be a JSON object")
        as_of = _parse_time(value.get("as_of"), "evidence.as_of")
        records = value.get("records")
        if not isinstance(records, list) or not records:
            raise PipelineError("evidence.records must be a non-empty list")
        seen: set[str] = set()
        for index, record in enumerate(records):
            if not isinstance(record, Mapping):
                raise PipelineError(f"evidence.records[{index}] must be an object")
            required = ("source", "record_id", "available_at", "text")
            missing = [key for key in required if not record.get(key)]
            if missing:
                raise PipelineError(
                    f"evidence.records[{index}] is missing {', '.join(missing)}"
                )
            record_id = str(record["record_id"])
            if record_id in seen:
                raise PipelineError(f"evidence Record {record_id!r} repeats")
            seen.add(record_id)
            if _parse_time(record["available_at"], f"evidence.records[{index}].available_at") > as_of:
                raise PipelineError(
                    f"evidence Record {record_id!r} becomes visible after evidence.as_of"
                )
        briefs = value.get("candidate_briefs")
        if briefs is not None:
            if not isinstance(briefs, list) or len(briefs) < self.config.candidate_count:
                raise PipelineError(
                    "evidence.candidate_briefs must contain at least candidate_count entries"
                )
            for index, brief in enumerate(briefs):
                if not isinstance(brief, Mapping) or not all(
                    isinstance(brief.get(key), str) and brief[key].strip()
                    for key in ("class", "focus")
                ):
                    raise PipelineError(
                        f"evidence.candidate_briefs[{index}] needs non-empty class and focus"
                    )
        return dict(value)

    def _load_or_create_manifest(self) -> dict[str, Any]:
        if self.manifest_path.exists():
            value = _read_json(self.manifest_path)
            if not isinstance(value, dict):
                raise PipelineError("manifest must be a JSON object")
            versions = {
                "pipeline_version": PIPELINE_VERSION,
                "prompt_version": PROMPT_VERSION,
                "review_version": REVIEW_VERSION,
            }
            if any(value.get(key) != version for key, version in versions.items()):
                raise PipelineError(
                    "pipeline, prompt or review contract changed; use a new output directory "
                    "to preserve previous artifacts"
                )
            expected = {
                "evidence": _digest(self.config.evidence_file),
                "authorities": _digest(self.config.authorities_file),
            }
            if value.get("input_sha256") != expected:
                raise PipelineError("pipeline inputs changed; use a new output directory")
            settings = {
                "candidate_count": self.config.candidate_count,
                "select_count": self.config.select_count,
                "seed": self.config.seed,
                "similarity_threshold": self.config.similarity_threshold,
            }
            if any(value.get(key) != setting for key, setting in settings.items()):
                raise PipelineError("pipeline settings changed; use a new output directory")
            return value
        manifest = {
            "pipeline_version": PIPELINE_VERSION,
            "prompt_version": PROMPT_VERSION,
            "review_version": REVIEW_VERSION,
            "created_at": _iso_now(),
            "model": self.model.model_name,
            "temperature": self.model.temperature,
            "seed": self.config.seed,
            "candidate_count": self.config.candidate_count,
            "select_count": self.config.select_count,
            "similarity_threshold": self.config.similarity_threshold,
            "input_sha256": {
                "evidence": _digest(self.config.evidence_file),
                "authorities": _digest(self.config.authorities_file),
            },
            "model_responses": self.responses_path.name,
            "stages": {},
        }
        _write_json(self.manifest_path, manifest)
        return manifest

    def _complete_stage(self, stage: str, outputs: Sequence[Path], **details: Any) -> None:
        self._manifest["stages"][stage] = {
            "status": "complete",
            "completed_at": _iso_now(),
            "outputs": [path.name for path in outputs],
            **details,
        }
        _write_json(self.manifest_path, self._manifest)

    def _done(self, stage: str, outputs: Sequence[Path], force: bool) -> bool:
        state = self._manifest.get("stages", {}).get(stage, {})
        return not force and state.get("status") == "complete" and all(
            path.exists() for path in outputs
        )

    def _capture(self, stage: str, response: ModelResponse, *, subject: str = "") -> None:
        rows = _read_jsonl(self.responses_path) if self.responses_path.exists() else []
        rows.append(
            {
                "stage": stage,
                "subject": subject,
                "attempts": response.attempts,
                "raw": response.raw,
            }
        )
        _write_jsonl(self.responses_path, rows)

    def _candidates(self) -> list[QACandidate]:
        candidates = []
        for number, value in enumerate(_read_jsonl(self.candidates_path), start=1):
            try:
                candidates.append(parse_qa_candidate(value))
            except QACandidateFormatError as error:
                raise PipelineError(f"candidates.jsonl line {number}: {error}") from error
        return candidates

    def generate(self, *, force: bool = False) -> list[QACandidate]:
        """Generate exactly ``candidate_count`` schema-valid JSON objects."""
        if self._done("generate", [self.candidates_path], force):
            return self._candidates()
        system = (
            "You design neutral historical forecasting QA questions. Return JSON only. Use only "
            "the supplied evidence, whose Records are visible at the supplied As-of time. Do not "
            "use knowledge of later events. Ask unresolved questions about events after the As-of "
            "time; do not turn facts already stated in the evidence into retrospective trivia. "
            "Each QA parent has no authority; each atomic, independently checkable sub-question "
            "has its own structured Outcome authority. Use every required field in the supplied "
            "candidate contract exactly as named; do not use aliases such as question or outcome. "
            "Replace all descriptive placeholders in the contract with specific values rather "
            "than copying phrases such as short topical class."
        )
        candidate_contract = {
            "schema_version": SCHEMA_VERSION,
            "id": "lowercase stable id",
            "type": "qa",
            "domain": QA_DOMAIN,
            "class": "short topical class",
            "title": "neutral forward-looking synthesis question",
            "background": "why the forecast matters using only supplied evidence",
            "opens_at": "exactly evidence_bundle.as_of",
            "prediction_times": ["exactly evidence_bundle.as_of"],
            "resolves_by": "zoned ISO time 6 to 24 months after opens_at",
            "answer": {"kind": "synthesis", "max_words": 500},
            "evidence": [
                {
                    "source": "exact source from one evidence Record",
                    "record_id": "exact record_id from that same Record",
                    "available_at": "exact available_at from that same Record",
                    "supports": "specific aspect of the candidate supported by the Record",
                }
            ],
            "sub_questions": [
                {
                    "id": "unique within parent",
                    "title": "atomic forward-looking question",
                    "resolution_criteria": "objective Yes/No, option, bracket, or quantity rule",
                    "resolves_by": "zoned ISO time after opens_at and no later than parent",
                    "answer": {"kind": "binary"},
                    "authority": {
                        "source": "one exact id from allowed_authorities",
                        "locate": {"stable_official_identifier": "specific locating value"},
                        "value": "specific field or observation used to resolve",
                        "version": "latest",
                    },
                    "weight": "positive number; all sub-question weights sum to 1",
                    "if_unresolved": "explicit fallback if the official Record is unavailable",
                }
            ],
        }
        raw_candidates: list[Any] = []
        batch_total = (
            self.config.candidate_count + GENERATION_BATCH_SIZE - 1
        ) // GENERATION_BATCH_SIZE
        for batch_index, start in enumerate(
            range(0, self.config.candidate_count, GENERATION_BATCH_SIZE), start=1
        ):
            batch_size = min(GENERATION_BATCH_SIZE, self.config.candidate_count - start)
            briefs = self.evidence.get("candidate_briefs", [])
            brief = briefs[start] if briefs else {
                "class": "politics-qa",
                "focus": f"a distinct evidence-grounded politics outcome numbered {start + 1}",
            }
            request = {
                "instruction": (
                    f"Generate exactly {batch_size} distinct {QA_DOMAIN} QA forecasting "
                    "candidates about outcomes not yet known at the evidence As-of. Each candidate "
                    "must contain every key in candidate_contract, including evidence, and have "
                    "three to eight independently resolvable sub-questions with positive weights "
                    "summing to 1 and a 6-to-24-month horizon. Copy evidence reference fields "
                    "exactly from the bundle. Use only allowed authority Source ids. Set the "
                    "candidate id exactly to required_candidate_id and make its substance distinct "
                    "from avoid_titles. Center the parent and all sub-questions on required_focus; "
                    "do not broaden back to the whole agenda. The parent must not have an "
                    "authority. Return "
                    "{candidates: [...]}."
                ),
                "schema_version": SCHEMA_VERSION,
                "required_candidate_id": f"politics-qa-{start + 1:02d}",
                "required_focus": brief["focus"],
                "required_class": brief["class"],
                "avoid_titles": [str(item.get("title", "")) for item in raw_candidates],
                "generation_batch": {
                    "number": batch_index,
                    "total": batch_total,
                    "count": batch_size,
                    "candidate_ordinals": [start + 1, start + batch_size],
                },
                "candidate_contract": candidate_contract,
                "evidence_bundle": self.evidence,
                "allowed_authorities": {
                    "registered": sorted(self.authorities.registered),
                    "planned": sorted(self.authorities.planned),
                },
            }
            for schema_attempt in range(1, GENERATION_SCHEMA_ATTEMPTS + 1):
                response = self.model.complete_json(
                    system, json.dumps(request, ensure_ascii=False, sort_keys=True)
                )
                self._capture(
                    "generate",
                    response,
                    subject=(
                        f"batch-{batch_index}-of-{batch_total}-attempt-{schema_attempt}"
                    ),
                )
                data = response.data
                batch = data.get("candidates") if isinstance(data, Mapping) else None
                schema_error = ""
                if not isinstance(batch, list):
                    schema_error = "response must contain a candidates list"
                elif len(batch) != batch_size:
                    schema_error = (
                        f"returned {len(batch)} candidates; expected exactly {batch_size}"
                    )
                else:
                    normalized_batch = []
                    for item in batch:
                        if not isinstance(item, Mapping):
                            normalized_batch.append(item)
                            continue
                        normalized = dict(item)
                        normalized.update(
                            {
                                "schema_version": SCHEMA_VERSION,
                                "id": request["required_candidate_id"],
                                "type": "qa",
                                "domain": QA_DOMAIN,
                                "class": request["required_class"],
                                "opens_at": self.evidence["as_of"],
                                "prediction_times": [self.evidence["as_of"]],
                                "answer": {"kind": "synthesis", "max_words": 500},
                            }
                        )
                        normalized_batch.append(normalized)
                    batch = normalized_batch
                    try:
                        for item in batch:
                            candidate = parse_qa_candidate(item)
                            if not candidate.title.strip().endswith("?"):
                                raise QACandidateFormatError(
                                    "title must be a grammatical question ending in '?'"
                                )
                            if candidate.question_class.strip().lower() in {
                                "short topical class",
                                "topical class",
                            }:
                                raise QACandidateFormatError(
                                    "class must be a specific topical classification"
                                )
                    except (QACandidateFormatError, TypeError) as error:
                        schema_error = str(error)
                if not schema_error:
                    raw_candidates.extend(batch)
                    break
                if schema_attempt == GENERATION_SCHEMA_ATTEMPTS:
                    raise PipelineError(
                        f"generation batch {batch_index} remained invalid after "
                        f"{GENERATION_SCHEMA_ATTEMPTS} attempts: {schema_error}"
                    )
                request["repair"] = {
                    "instruction": (
                        "Replace the previous response with a complete corrected response. "
                        "Do not omit required constant or evidence fields."
                    ),
                    "validation_error": schema_error,
                    "previous_response": data,
                }
        try:
            candidates = [parse_qa_candidate(item) for item in raw_candidates]
        except (QACandidateFormatError, TypeError) as error:
            raise PipelineError(f"generation returned an invalid QA candidate: {error}") from error
        _write_jsonl(self.candidates_path, [qa_candidate_json(item) for item in candidates])
        self._complete_stage("generate", [self.candidates_path], count=len(candidates))
        return candidates

    def validate(self, *, force: bool = False) -> list[ValidationFinding]:
        """Run hard validation and evidence-bundle consistency checks."""
        if self._done("validate", [self.findings_path], force):
            return [ValidationFinding(**item) for item in _read_jsonl(self.findings_path)]
        candidates = self._candidates()
        findings = validate_candidates(candidates, self.authorities)
        evidence_by_id = {str(item["record_id"]): item for item in self.evidence["records"]}
        evidence_as_of = _parse_time(self.evidence["as_of"], "evidence.as_of")
        for candidate in candidates:
            if candidate.opens_at != evidence_as_of:
                findings.append(
                    ValidationFinding(
                        candidate.id,
                        "error",
                        "opens_at_mismatch",
                        "candidate opens_at must equal the evidence bundle As-of time",
                    )
                )
            for reference in candidate.evidence:
                source = evidence_by_id.get(reference.record_id)
                if source is None:
                    findings.append(
                        ValidationFinding(
                            candidate.id,
                            "error",
                            "evidence_unknown",
                            f"evidence {reference.record_id!r} is not in the input bundle",
                        )
                    )
                    continue
                source_time = _parse_time(source["available_at"], "evidence.available_at")
                if source.get("source") != reference.source or source_time != reference.available_at:
                    findings.append(
                        ValidationFinding(
                            candidate.id,
                            "error",
                            "evidence_mismatch",
                            f"evidence {reference.record_id!r} does not match the input bundle",
                        )
                    )
                if reference.source not in self.authorities.registered | self.authorities.planned:
                    findings.append(
                        ValidationFinding(
                            candidate.id,
                            "error",
                            "evidence_source_unknown",
                            f"evidence uses unknown Source {reference.source!r}",
                        )
                    )
        rows = [item.as_json() for item in findings]
        _write_jsonl(self.findings_path, rows)
        errors = sum(item.severity == "error" for item in findings)
        warnings = sum(item.severity == "warning" for item in findings)
        self._complete_stage(
            "validate", [self.findings_path], errors=errors, warnings=warnings
        )
        return findings

    def _valid_ids(self) -> set[str]:
        errors = {
            item["candidate_id"]
            for item in _read_jsonl(self.findings_path)
            if item.get("severity") == "error"
        }
        return {item.id for item in self._candidates()} - errors

    @staticmethod
    def _tokens(candidate: QACandidate) -> set[str]:
        text = " ".join([candidate.title, *(item.title for item in candidate.sub_questions)])
        return set(_TOKEN.findall(text.lower()))

    @classmethod
    def _similarity(cls, left: QACandidate, right: QACandidate) -> float:
        a, b = cls._tokens(left), cls._tokens(right)
        return len(a & b) / len(a | b) if a or b else 1.0

    @staticmethod
    def _signature(candidate: QACandidate) -> str:
        text = " ".join([candidate.title, *(item.title for item in candidate.sub_questions)])
        return " ".join(_TOKEN.findall(text.lower()))

    def deduplicate(self, *, force: bool = False) -> list[dict[str, Any]]:
        """Find exact duplicates, then ask the model about semantically similar pairs."""
        if self._done("deduplicate", [self.duplicates_path], force):
            return _read_jsonl(self.duplicates_path)
        valid = self._valid_ids()
        candidates = [item for item in self._candidates() if item.id in valid]
        decisions: list[dict[str, Any]] = []
        duplicate_ids: set[str] = set()
        signatures: dict[str, str] = {}
        for item in candidates:
            signature = self._signature(item)
            keeper = signatures.get(signature)
            if keeper is not None:
                decisions.append(
                    {
                        "left_id": keeper,
                        "right_id": item.id,
                        "duplicate": True,
                        "method": "exact",
                        "similarity": 1.0,
                        "rationale": "normalized title and sub-questions are identical",
                    }
                )
                duplicate_ids.add(item.id)
            else:
                signatures[signature] = item.id
        for index, left in enumerate(candidates):
            if left.id in duplicate_ids:
                continue
            for right in candidates[index + 1 :]:
                if right.id in duplicate_ids:
                    continue
                similarity = self._similarity(left, right)
                if similarity < self.config.similarity_threshold:
                    continue
                response = self.model.complete_json(
                    "Decide whether two forecasting QA candidates test materially the same target. "
                    "Return JSON with duplicate (boolean) and rationale (text).",
                    json.dumps(
                        {"left": qa_candidate_json(left), "right": qa_candidate_json(right)},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                )
                self._capture("deduplicate", response, subject=f"{left.id}|{right.id}")
                value = response.data
                if not isinstance(value, Mapping) or not isinstance(value.get("duplicate"), bool):
                    raise PipelineError("deduplication model response needs duplicate: boolean")
                rationale = value.get("rationale")
                if not isinstance(rationale, str) or not rationale.strip():
                    raise PipelineError("deduplication model response needs a rationale")
                duplicate = value["duplicate"]
                decisions.append(
                    {
                        "left_id": left.id,
                        "right_id": right.id,
                        "duplicate": duplicate,
                        "method": "semantic",
                        "similarity": round(similarity, 6),
                        "rationale": rationale.strip(),
                    }
                )
                if duplicate:
                    duplicate_ids.add(right.id)
        _write_jsonl(self.duplicates_path, decisions)
        self._complete_stage(
            "deduplicate", [self.duplicates_path], duplicates=len(duplicate_ids)
        )
        return decisions

    def _duplicate_ids(self) -> set[str]:
        return {
            item["right_id"]
            for item in _read_jsonl(self.duplicates_path)
            if item.get("duplicate") is True
        }

    @staticmethod
    def _review(value: Any, candidate_id: str) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise PipelineError("review response must be a JSON object")
        scores = value.get("scores")
        reasons = value.get("reasons")
        if not isinstance(scores, Mapping) or set(scores) != set(DIMENSIONS):
            raise PipelineError(f"review scores must contain exactly {', '.join(DIMENSIONS)}")
        if not all(isinstance(score, int) and not isinstance(score, bool) and 1 <= score <= 5
                   for score in scores.values()):
            raise PipelineError("review scores must be integers from 1 to 5")
        if not isinstance(reasons, Mapping) or set(reasons) != set(DIMENSIONS) or not all(
            isinstance(reason, str) and reason.strip() for reason in reasons.values()
        ):
            raise PipelineError("review reasons must contain non-empty text for every dimension")
        summary = value.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            raise PipelineError("review response needs a summary")
        return {
            "candidate_id": candidate_id,
            "scores": dict(scores),
            "reasons": {key: str(reasons[key]).strip() for key in DIMENSIONS},
            "summary": summary.strip(),
        }

    def auto_review(self, *, force: bool = False) -> list[dict[str, Any]]:
        """Score hard-valid, non-duplicate candidates without accepting them."""
        if self._done("auto-review", [self.auto_review_path], force):
            return _read_jsonl(self.auto_review_path)
        eligible = self._valid_ids() - self._duplicate_ids()
        reviews = []
        for candidate in self._candidates():
            if candidate.id not in eligible:
                continue
            request: dict[str, Any] = {
                "instruction": (
                    "Review the candidate using the response_contract exactly. Do not flatten "
                    "scores or reasons into top-level keys. Do not accept or reject the candidate; "
                    "hard validation is separate."
                ),
                "response_contract": {
                    "scores": {dimension: "integer 1-5" for dimension in DIMENSIONS},
                    "reasons": {dimension: "brief non-empty reason" for dimension in DIMENSIONS},
                    "summary": "brief overall assessment",
                },
                "candidate": qa_candidate_json(candidate),
                "rubric": REVIEW_RUBRIC,
                "evidence_bundle": self.evidence,
            }
            for schema_attempt in range(1, AUTO_REVIEW_SCHEMA_ATTEMPTS + 1):
                response = self.model.complete_json(
                    "Review a forecasting QA candidate and return JSON matching the supplied "
                    "response contract exactly.",
                    json.dumps(request, ensure_ascii=False, sort_keys=True),
                )
                self._capture(
                    "auto-review",
                    response,
                    subject=f"{candidate.id}-attempt-{schema_attempt}",
                )
                try:
                    review = self._review(response.data, candidate.id)
                except PipelineError as error:
                    if schema_attempt == AUTO_REVIEW_SCHEMA_ATTEMPTS:
                        raise PipelineError(
                            f"automated review for {candidate.id} remained invalid after "
                            f"{AUTO_REVIEW_SCHEMA_ATTEMPTS} attempts: {error}"
                        ) from error
                    request["repair"] = {
                        "instruction": "Replace the previous response with a corrected response.",
                        "validation_error": str(error),
                        "previous_response": response.data,
                    }
                    continue
                reviews.append(review)
                break
        _write_jsonl(self.auto_review_path, reviews)
        self._complete_stage("auto-review", [self.auto_review_path], reviewed=len(reviews))
        return reviews

    def review_pack(self, *, force: bool = False) -> list[dict[str, Any]]:
        """Create a blinded, stable-order human-review template."""
        if self._done("review-pack", [self.human_review_path], force):
            return _read_jsonl(self.human_review_path)
        eligible = self._valid_ids() - self._duplicate_ids()
        candidates = [item for item in self._candidates() if item.id in eligible]
        random.Random(self.config.seed).shuffle(candidates)
        rows = [
            {
                "candidate_id": item.id,
                "candidate": qa_candidate_json(item),
                "rubric": REVIEW_RUBRIC,
                "evidence_bundle": self.evidence,
                "scores": {dimension: None for dimension in DIMENSIONS},
                "reasons": {dimension: "" for dimension in DIMENSIONS},
                "summary": "",
                "reviewer": "",
                "reviewed_at": "",
            }
            for item in candidates
        ]
        _write_jsonl(self.human_review_path, rows)
        self._complete_stage("review-pack", [self.human_review_path], candidates=len(rows))
        return rows

    @staticmethod
    def _human_review_complete(row: Mapping[str, Any]) -> bool:
        scores = row.get("scores")
        reasons = row.get("reasons")
        return (
            isinstance(scores, Mapping)
            and set(scores) == set(DIMENSIONS)
            and all(
                isinstance(score, int) and not isinstance(score, bool) and 1 <= score <= 5
                for score in scores.values()
            )
            and isinstance(reasons, Mapping)
            and set(reasons) == set(DIMENSIONS)
            and all(isinstance(reason, str) and reason.strip() for reason in reasons.values())
            and isinstance(row.get("summary"), str)
            and bool(row["summary"].strip())
            and isinstance(row.get("reviewer"), str)
            and bool(row["reviewer"].strip())
            and isinstance(row.get("reviewed_at"), str)
            and bool(row["reviewed_at"].strip())
        )

    def select(self, *, force: bool = False) -> list[dict[str, Any]]:
        """Select five provisional candidates after complete blinded human review."""
        outputs = [self.accepted_path, self.rejected_path]
        if self._done("select", outputs, force):
            return _read_jsonl(self.accepted_path)
        reviews = _read_jsonl(self.human_review_path)
        if not all(isinstance(row, Mapping) and self._human_review_complete(row) for row in reviews):
            raise PipelineError(
                f"human review is incomplete; fill every score and reason in {self.human_review_path}"
            )
        review_ids = [str(row["candidate_id"]) for row in reviews]
        expected_review_ids = self._valid_ids() - self._duplicate_ids()
        if len(review_ids) != len(set(review_ids)) or set(review_ids) != expected_review_ids:
            raise PipelineError("human review must contain every eligible candidate exactly once")
        for row in reviews:
            _parse_time(row["reviewed_at"], "human_review.reviewed_at")
        by_id = {item.id: item for item in self._candidates()}
        warnings: dict[str, list[str]] = {}
        errors: dict[str, list[str]] = {}
        for finding in _read_jsonl(self.findings_path):
            target = warnings if finding["severity"] == "warning" else errors
            target.setdefault(finding["candidate_id"], []).append(finding["code"])
        duplicates = {
            item["right_id"]: item["left_id"]
            for item in _read_jsonl(self.duplicates_path)
            if item.get("duplicate") is True
        }
        qualifying: list[tuple[float, int, str, Mapping[str, Any]]] = []
        rejection_reasons: dict[str, list[str]] = {
            candidate_id: [f"validation:{code}" for code in codes]
            for candidate_id, codes in errors.items()
        }
        for candidate_id, keeper in duplicates.items():
            rejection_reasons.setdefault(candidate_id, []).append(f"duplicate_of:{keeper}")
        for review in reviews:
            candidate_id = str(review["candidate_id"])
            if candidate_id not in by_id:
                raise PipelineError(f"human review names unknown candidate {candidate_id!r}")
            scores = review["scores"]
            mean = sum(scores.values()) / len(DIMENSIONS)
            if candidate_id in errors or candidate_id in duplicates:
                continue
            if min(scores.values()) < 3 or mean < 4.0:
                rejection_reasons.setdefault(candidate_id, []).append("below_quality_threshold")
                continue
            qualifying.append(
                (mean, int(scores["subclaim_consistency"]), candidate_id, review)
            )
        qualifying.sort(key=lambda item: (-item[0], -item[1], item[2]))
        selected = qualifying[: self.config.select_count]
        selected_ids = {item[2] for item in selected}
        for _, _, candidate_id, _ in qualifying[self.config.select_count :]:
            rejection_reasons.setdefault(candidate_id, []).append("below_top_selection")
        accepted = [
            {
                "pilot_status": "provisional",
                "promotion_blockers": sorted(set(warnings.get(candidate_id, []))),
                "candidate": qa_candidate_json(by_id[candidate_id]),
                "human_review": dict(review),
                "mean_score": round(mean, 3),
            }
            for mean, _, candidate_id, review in selected
        ]
        rejected = [
            {
                "candidate_id": candidate_id,
                "reasons": rejection_reasons.get(candidate_id, ["not_human_reviewed"]),
            }
            for candidate_id in by_id
            if candidate_id not in selected_ids
        ]
        _write_jsonl(self.accepted_path, accepted)
        _write_jsonl(self.rejected_path, rejected)
        self._complete_stage(
            "select",
            outputs,
            accepted=len(accepted),
            requested=self.config.select_count,
            shortfall=max(0, self.config.select_count - len(accepted)),
        )
        return accepted

    def run(self, *, force: bool = False) -> str:
        """Run through the review pack; select when the human review is complete."""
        self.generate(force=force)
        self.validate(force=force)
        self.deduplicate(force=force)
        self.auto_review(force=force)
        reviews = self.review_pack(force=force)
        if not reviews or not all(self._human_review_complete(row) for row in reviews):
            return "awaiting_human_review"
        self.select(force=force)
        return "complete"
