"""One-shot diagnostic pending/seal; no runtime readers or provider execution."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .capture_projection import MAX_BYTES, ProjectionError, gap, project_record
from .capture_schema import DENIED, SCHEMAS, SEAMS, UNSUPPORTED
from .capture_store import CaptureOutcome, CaptureRequest, write_capture


@dataclass
class PendingCapture:
    request: CaptureRequest
    inputs: dict[str, Any]
    sources: list[dict[str, Any]]
    gaps: list[dict[str, Any]]
    probes: list[dict[str, Any]] = field(default_factory=list)
    consumed: bool = False


def canonical_bytes(value: object) -> bytes:
    """Only called on already projected records, never on a source graph."""
    chunks: list[bytes] = []
    total = 0
    try:
        encoder = json.JSONEncoder(
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        for chunk in encoder.iterencode(value):
            encoded = chunk.encode("utf-8")
            total += len(encoded)
            if total > MAX_BYTES:
                raise ProjectionError("overflow")
            chunks.append(encoded)
    except ProjectionError:
        raise
    except (TypeError, ValueError, UnicodeError):
        raise ProjectionError("serialization") from None
    return b"".join(chunks)


def digest(value: object) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _source_records(raw: object) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise ProjectionError("missing_input", "$source_hashes")
    if len(raw) > 32:
        raise ProjectionError("overflow", "$source_hashes")
    sources = [project_record("SourceStamp", row) for row in raw]
    roles = [row["role"] for row in sources]
    required = {
        "workitems",
        "assembly",
        "active_identity",
        "active_dedupe",
        "capture",
        "quality",
    }
    if len(set(roles)) != len(roles) or not required <= set(roles):
        raise ProjectionError("conflict", "$source_hashes")
    return sources


def _input(
    raw_items: object, inputs: object, clock: float | None, gaps: list[dict[str, Any]]
) -> dict[str, Any]:
    if not isinstance(inputs, Mapping):
        raise ProjectionError("type", "$input")
    from .capture_projection import project_items

    items = (
        project_items(raw_items, gaps) if isinstance(raw_items, Mapping) else raw_items
    )
    seed = {"raw_items": items}
    for key in inputs:
        if type(key) is not str:
            raise ProjectionError("unknown_field", "$input.$unknown")
        if key in {"raw_items"}:
            raise ProjectionError("conflict", "$input.raw_items")
        if key in SCHEMAS["Input"]:
            seed[key] = inputs[key]
        elif key.lower() in DENIED | UNSUPPORTED:
            gaps.append(gap("nonexportable", "$input.$nonexportable"))
        else:
            raise ProjectionError("unknown_field", "$input.$unknown")
    if clock is not None:
        seed["now"] = clock
    return project_record("Input", seed, gaps=gaps)


def prepare_capture(
    raw_items: object = None,
    inputs: object = None,
    *,
    request: CaptureRequest | None = None,
    source_hashes: object = None,
    clock: float | None = None,
) -> PendingCapture | None:
    """Default OFF returns before touching any caller-supplied source object."""
    if request is None:
        return None
    if type(request) is not CaptureRequest:
        raise ProjectionError("type", "$request")
    gaps = [gap("not_replayed", "$coverage", seam) for seam in SEAMS]
    try:
        projected = _input(raw_items, inputs, clock, gaps)
    except ProjectionError:
        raise
    except Exception:
        raise ProjectionError("source_access", "$input") from None
    sources = _sources(source_hashes)
    for missing in ("notes", "tasks", "historical_bindings"):
        if missing not in projected:
            gaps.append(gap("missing_input", "$input." + missing, "collapse"))
    canonical_bytes(projected)
    return PendingCapture(request, projected, sources, gaps)


def record_probe(pending: PendingCapture | None, raw: object) -> None:
    if pending is None:
        return
    if pending.consumed:
        raise ProjectionError("consumed", "$probes")
    if _unsupported_probe(raw):
        pending.gaps.append(gap("nonexportable", "$probes.$nonexportable", "releases"))
        return
    projected = project_record("Probe", raw, gaps=pending.gaps)
    _probe_source(projected, pending.sources)
    _append_probe(pending, projected)


def _unsupported_probe(raw: object) -> bool:
    if not isinstance(raw, Mapping):
        return False
    try:
        method = raw.get("method")
    except Exception:
        raise ProjectionError("source_access", "$probes") from None
    return type(method) is str and method in {
        "release_facts",
        "health_ci",
        "gh_json",
        "_run",
    }


def _append_probe(pending: PendingCapture, projected: dict[str, Any]) -> None:
    key = (projected["method"], digest(projected["args"]))
    prior = next(
        (row for row in pending.probes if (row["method"], digest(row["args"])) == key),
        None,
    )
    if prior is not None and prior["result"] != projected["result"]:
        raise ProjectionError("conflict", "$probes.result")
    if len(pending.probes) >= 20000:
        raise ProjectionError("overflow", "$probes")
    pending.probes.append(projected)


def _expected(
    public: object,
    archive: object,
    details: object,
    quality: object,
    gaps: list[dict[str, Any]],
) -> tuple[str, str, dict[str, Any]]:
    # Public is a caller-supplied observation, not the full board or context graph.
    if not isinstance(public, Mapping):
        raise ProjectionError("type", "$binding")
    observation = project_record("PublishObservation", public, gaps=gaps)
    expected: dict[str, Any] = {
        "invariant_schema": "orchestra-invariants/1",
        "invariants": observation["invariants"],
    }
    for key, value in (
        ("board", observation.get("stamp")),
        ("archive", archive),
        ("details", details),
        ("quality", quality),
    ):
        if value is None:
            gaps.append(gap("missing_input", "$expected." + key, "publish"))
        else:
            expected[key] = value
    return (
        observation["generated"],
        observation["board_digest"],
        project_record("Expected", expected, gaps=gaps),
    )


def _validate_stamps(payload: dict[str, Any]) -> None:
    binding, expected = payload["binding"], payload["expected"]
    seen = set()
    for row in expected.get("details", []):
        if (
            row["id"] in seen
            or row["generated"] != binding["final_generated"]
            or row["board_digest"] != binding["final_board_digest"]
        ):
            raise ProjectionError("conflict", "$expected.details")
        seen.add(row["id"])
    names = {
        "board": "work-items.json",
        "archive": "work-items-archive.json",
        "quality": "work-items-quality.json",
    }
    for key, name in names.items():
        row = expected.get(key)
        if row and (
            row["file"] != name or row["generated"] != binding["final_generated"]
        ):
            raise ProjectionError("conflict", "$expected." + key)


def validate_capsule(raw: object) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    payload = project_record("Capsule", raw, gaps=issues)
    if issues:
        raise ProjectionError("nonexportable", "$Capsule")
    _sources(payload["source_hashes"])
    for probe in payload["probes"]:
        _probe_source(probe, payload["source_hashes"])
    binding = payload["binding"]
    for key, value in (
        ("input_digest", payload["input"]),
        ("expected_digest", payload["expected"]),
        ("source_hashes_digest", payload["source_hashes"]),
    ):
        if binding[key] != digest(value):
            raise ProjectionError("digest", "$binding." + key)
    unsigned = {key: value for key, value in payload.items() if key != "capsule_digest"}
    if payload["capsule_digest"] != digest(unsigned):
        raise ProjectionError("digest", "$capsule_digest")
    _validate_stamps(payload)
    return payload


def seal_capture(
    pending: PendingCapture | None,
    *,
    public: object = None,
    archive: object = None,
    detail_manifest: object = None,
    quality: object = None,
    emitted_at: str | None = None,
) -> CaptureOutcome | None:
    if pending is None:
        return None
    if pending.consumed:
        raise ProjectionError("consumed", "$capture")
    pending.consumed = True
    generated, board_digest, expected = _expected(
        public, archive, detail_manifest, quality, pending.gaps
    )
    if emitted_at != generated:
        raise ProjectionError("conflict", "$binding.final_generated")
    payload = {
        "schema": "orchestra-capture/1",
        "nonce": pending.request.nonce,
        "source_hashes": pending.sources,
        "input": pending.inputs,
        "probes": pending.probes,
        "coverage": {
            "mode": "PARTIAL_DIAGNOSTIC",
            "full_replay_ready": False,
            "baseline_reproduced": "NOT_RUN",
            "gaps": pending.gaps,
        },
        "binding": {
            "final_generated": generated,
            "final_board_digest": board_digest,
            "input_digest": digest(pending.inputs),
            "source_hashes_digest": digest(pending.sources),
            "expected_digest": digest(expected),
        },
        "expected": expected,
    }
    payload["capsule_digest"] = digest(payload)
    return write_capture(pending.request, validate_capsule(payload))


@dataclass
class CaptureHooks:
    """Explicit diagnostic handle; never auto-instantiated by caller adapters."""

    request: CaptureRequest
    source_hashes: object
    pending: PendingCapture | None = None
    outcome: CaptureOutcome | None = None
    started: bool = False

    def before_collapse(self, items: object, now: float) -> None:
        if self.started:
            return
        self.started = True
        try:
            self.pending = prepare_capture(
                items,
                {},
                request=self.request,
                source_hashes=self.source_hashes,
                clock=now,
            )
        except Exception:
            self.outcome = _hook_failure(self.request)

    def after_publish(self, items: object, generated: str, board_digest: str) -> None:
        if self.outcome is not None:
            return
        if self.pending is None:
            self.outcome = _hook_failure(self.request)
            return
        try:
            from .capture_projection import project_invariants

            invariants = project_invariants(items, self.pending.gaps)
            self.outcome = seal_capture(
                self.pending,
                public={
                    "generated": generated,
                    "board_digest": board_digest,
                    "invariants": invariants,
                },
                emitted_at=generated,
            )
        except Exception:
            self.outcome = _hook_failure(self.request)


def _hook_failure(request: CaptureRequest) -> CaptureOutcome:
    return CaptureOutcome(
        "NOT_COMMITTED",
        request.nonce,
        diagnostics=(gap("conflict", "$capture", "publish"),),
    )


def _sources(raw: object) -> list[dict[str, Any]]:
    try:
        return _source_records(raw)
    except ProjectionError:
        raise
    except Exception:
        raise ProjectionError("source_access", "$source_hashes") from None


def _probe_source(probe: dict[str, Any], sources: list[dict[str, Any]]) -> None:
    if probe["source_role"] not in {row["role"] for row in sources}:
        raise ProjectionError("missing_input", "$probes.source_role")
