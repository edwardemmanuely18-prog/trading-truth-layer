from __future__ import annotations

import hashlib
import json
import zlib
from collections import OrderedDict
from contextlib import contextmanager
from datetime import date, datetime
from threading import Lock, RLock
from time import monotonic
from typing import Any, Iterator, Mapping

TI_MATERIALIZED_STATE_SCHEMA_VERSION = 1
TI_MATERIALIZED_STATE_FORMAT = "TTL_TI_MATERIALIZED_STATE_PROJECTION_V1"
MAX_TI_MATERIALIZED_STATE_BYTES = 64 * 1024 * 1024


class TIBoundedRawPayloadCache:
    """Process-local LRU for checksum-verified TI state JSON bytes.

    Callers must build keys from the complete database/workspace/source identity
    and the payload checksum. Only immutable ``bytes`` are retained. The cache
    never decides whether a caller is authorized: the caller must resolve the
    current source identity under the active tenant/RLS context before lookup.
    """

    def __init__(
        self,
        *,
        max_entries: int = 128,
        max_bytes: int = 64 * 1024 * 1024,
        max_entry_bytes: int = 16 * 1024 * 1024,
        ttl_seconds: float = 120.0,
    ) -> None:
        if min(max_entries, max_bytes, max_entry_bytes) < 1 or ttl_seconds <= 0:
            raise ValueError("TI payload cache limits and TTL must be positive.")
        self.max_entries = int(max_entries)
        self.max_bytes = int(max_bytes)
        self.max_entry_bytes = min(int(max_entry_bytes), self.max_bytes)
        self.ttl_seconds = float(ttl_seconds)
        self._lock = RLock()
        self._items: OrderedDict[tuple[Any, ...], tuple[bytes, float]] = OrderedDict()
        self._key_locks: dict[tuple[Any, ...], tuple[Lock, int]] = {}
        self._bytes = 0
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def get(self, key: tuple[Any, ...], *, record_miss: bool = True) -> bytes | None:
        now = monotonic()
        with self._lock:
            item = self._items.get(key)
            if item is None:
                if record_miss:
                    self._misses += 1
                return None
            payload, expires_at = item
            if expires_at <= now:
                self._items.pop(key, None)
                self._bytes -= len(payload)
                if record_miss:
                    self._misses += 1
                return None
            self._items.move_to_end(key)
            self._hits += 1
            return payload

    def put(self, key: tuple[Any, ...], payload: bytes) -> bool:
        if not isinstance(payload, bytes) or not payload:
            return False
        payload_bytes = len(payload)
        if payload_bytes > self.max_entry_bytes:
            return False
        now = monotonic()
        with self._lock:
            previous = self._items.pop(key, None)
            if previous is not None:
                self._bytes -= len(previous[0])
            while self._items and (
                len(self._items) >= self.max_entries
                or self._bytes + payload_bytes > self.max_bytes
            ):
                _, (evicted, _) = self._items.popitem(last=False)
                self._bytes -= len(evicted)
                self._evictions += 1
            if len(self._items) >= self.max_entries or self._bytes + payload_bytes > self.max_bytes:
                return False
            self._items[key] = (payload, now + self.ttl_seconds)
            self._bytes += payload_bytes
            return True

    @contextmanager
    def lock_for(self, key: tuple[Any, ...]) -> Iterator[None]:
        """Serialize cold loads for one exact cache key without blocking other keys."""
        with self._lock:
            entry = self._key_locks.get(key)
            if entry is None:
                key_lock = Lock()
                self._key_locks[key] = (key_lock, 1)
            else:
                key_lock, users = entry
                self._key_locks[key] = (key_lock, users + 1)
        key_lock.acquire()
        try:
            yield
        finally:
            key_lock.release()
            with self._lock:
                current = self._key_locks.get(key)
                if current is not None and current[0] is key_lock:
                    if current[1] <= 1:
                        self._key_locks.pop(key, None)
                    else:
                        self._key_locks[key] = (key_lock, current[1] - 1)

    def discard(self, key: tuple[Any, ...]) -> None:
        with self._lock:
            previous = self._items.pop(key, None)
            if previous is not None:
                self._bytes -= len(previous[0])

    def clear(self, *, reset_stats: bool = True) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0
            if reset_stats:
                self._hits = 0
                self._misses = 0
                self._evictions = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._items),
                "bytes": self._bytes,
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
            }


# The production backend currently runs with a 512 MiB memory ceiling.
# Keep process-local retention bounded; one large compressed projection may still
# be parsed per request, but cached raw JSON cannot consume the full worker budget.
TI_MATERIALIZED_STATE_CACHE_MAX_ENTRIES = 32
TI_MATERIALIZED_STATE_CACHE_MAX_BYTES = 16 * 1024 * 1024
TI_MATERIALIZED_STATE_CACHE_MAX_ENTRY_BYTES = 8 * 1024 * 1024
TI_MATERIALIZED_STATE_CACHE_TTL_SECONDS = 45.0

TI_MATERIALIZED_STATE_PAYLOAD_CACHE = TIBoundedRawPayloadCache(
    max_entries=TI_MATERIALIZED_STATE_CACHE_MAX_ENTRIES,
    max_bytes=TI_MATERIALIZED_STATE_CACHE_MAX_BYTES,
    max_entry_bytes=TI_MATERIALIZED_STATE_CACHE_MAX_ENTRY_BYTES,
    ttl_seconds=TI_MATERIALIZED_STATE_CACHE_TTL_SECONDS,
)

OVERVIEW_FIELDS = (
    "materialization_status", "state", "current_trust_state", "historical_trust_state",
    "trust_trend", "trust_stability", "revalidation_trigger_state", "confidence",
    "confidence_rating", "institutional_confidence_index", "capital_allocation_readiness",
    "synthesis_status", "pillar_count", "established_pillar_count", "limited_pillar_count",
    "unavailable_pillar_count", "trust_drivers", "revalidation_triggers", "revalidation_reasons",
    "temporal_revalidation_context", "revalidation_plan", "diligence_delta", "decision_context",
    "dependencies", "engine_metadata", "analytical_relationship_graph",
)

GRAPH_FIELDS = (
    "institutional_trust_state_timeline", "dependency_graph", "cross_pillar_dependency_graph",
    "trust_pillar_matrix", "trust_composition_graph", "trust_layer_composition_graph",
    "trust_verification_composition_graph", "trust_analytical_composition_graph",
    "trust_driver_graph", "trust_state_determination_trace_graph", "trust_driver_interaction_graph",
    "trust_layer_driver_heatmap", "trust_stability_timeline", "verification_coverage_graph",
    "capital_allocation_readiness_state_graph", "confidence_evidence_quality_graph", "revalidation_graph",
)

# This graph belongs to the TI-04 response contract only. It is cached in the
# envelope but must not be exposed on the other seven Subdomain responses.
_ENVELOPE_GRAPH_FIELDS = GRAPH_FIELDS + ("pillar_coverage_heatmap_graph",)

DECISION_CONTEXT_FIELDS = (
    "state_determination", "institutional_confidence_index", "allocation_readiness",
    "contextual_reconsideration_signals", "formal_temporal_trigger_references",
    "formal_temporal_trigger_reasons", "revalidation_plan",
)

_MISSING = object()


def _path(root: Any, *keys: str) -> Any:
    value = root
    for key in keys:
        if not isinstance(value, Mapping) or key not in value:
            return _MISSING
        value = value[key]
    return value


def _coalesce(*values: Any) -> Any:
    """Match PostgreSQL JSONB COALESCE, retaining explicit JSON null as a value."""
    for value in values:
        if value is not _MISSING:
            return value
    return None


def _json_safe(value: Any) -> Any:
    if value is _MISSING:
        return None
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _first_nonempty_mapping(*values: Any) -> dict[str, Any]:
    first_mapping: dict[str, Any] | None = None
    for value in values:
        if isinstance(value, Mapping):
            candidate = dict(value)
            if first_mapping is None:
                first_mapping = candidate
            if candidate:
                return candidate
    return first_mapping or {}


def build_ti_materialized_state_payload(
    *,
    composite_snapshot_id: str,
    generated_at: Any,
    trust_projection_json: Any,
    canonical_trust_intelligence: Any,
    canonical_elite_fallback: Any,
) -> tuple[dict[str, Any], list[str]]:
    """Build the bounded, response-compatible state consumed by TI Overview and subdomains.

    This deliberately excludes workspace-wide analytics, raw source metrics, duplicate
    pillar intelligence (reconstructed from TI-01), and unrelated canonical bundle roots.
    """
    manifest = trust_projection_json if isinstance(trust_projection_json, Mapping) else {}
    bundle_ti = canonical_trust_intelligence if isinstance(canonical_trust_intelligence, Mapping) else {}
    bundle_elite = canonical_elite_fallback if isinstance(canonical_elite_fallback, Mapping) else {}

    ti_source = _coalesce(_path(manifest, "trust_intelligence"), bundle_ti)
    ti_source = ti_source if isinstance(ti_source, Mapping) else {}

    canonical_state = _coalesce(
        _path(manifest, "canonical_state"),
        _path(bundle_ti, "canonical_state"),
    )
    canonical_state = dict(canonical_state) if isinstance(canonical_state, Mapping) else {}

    manifest_subdomains = _path(manifest, "subdomains")
    bundle_subdomains = _path(bundle_ti, "subdomains")
    elite_subdomains = _path(bundle_elite, "subdomains")
    subdomains = _first_nonempty_mapping(
        manifest_subdomains,
        bundle_subdomains,
        elite_subdomains,
    )
    # The legacy Subdomain reader coalesces each exact key independently. Keep
    # that behavior separate from the Overview's first-nonempty-root selection.
    subdomains_by_key: dict[str, Any] = {}
    for subdomain_key in ("TI-01", "TI-02", "TI-03", "TI-04", "TI-05", "TI-06", "TI-07", "TI-08"):
        value = _coalesce(
            _path(manifest_subdomains, subdomain_key),
            _path(bundle_subdomains, subdomain_key),
            _path(elite_subdomains, subdomain_key),
        )
        if value is not _MISSING and value is not None:
            subdomains_by_key[subdomain_key] = value

    relationships = _coalesce(
        _path(manifest, "pillar_relationships"),
        _path(bundle_ti, "pillar_relationships"),
    )
    if isinstance(relationships, (tuple, list)):
        relationships = [dict(item) for item in relationships if isinstance(item, Mapping)]
    else:
        relationships = []

    dependency_manifest = _coalesce(
        _path(manifest, "dependency_manifest"),
        _path(bundle_ti, "dependency_manifest"),
    )
    temporal_context = _coalesce(
        _path(manifest, "temporal_context"),
        _path(bundle_ti, "temporal_context"),
    )

    elite_source = _coalesce(
        _path(manifest, "elite_analytics"),
        _path(bundle_ti, "elite_analytics"),
        bundle_elite,
    )
    elite_source_present = isinstance(elite_source, Mapping) and bool(elite_source)
    elite_source = elite_source if isinstance(elite_source, Mapping) else {}

    elite: dict[str, Any] = {}
    metadata = elite_source.get("metadata")
    if isinstance(metadata, Mapping):
        elite["metadata"] = dict(metadata)
    for field in ("methodology_version", "basis", "limitations"):
        value = elite_source.get(field)
        if value is not None:
            elite[field] = value

    graphs_source = elite_source.get("graphs") if isinstance(elite_source.get("graphs"), Mapping) else {}
    for field in _ENVELOPE_GRAPH_FIELDS:
        value = _coalesce(_path(elite_source, field), _path(graphs_source, field))
        if value is not _MISSING and value is not None:
            elite[field] = value

    for field in DECISION_CONTEXT_FIELDS:
        value = _path(elite_source, field)
        if value is not _MISSING and value is not None:
            elite[field] = value

    # The legacy ORM adapter omits JSONB paths whose decoded value is None,
    # even when the key existed as an explicit JSON null.
    overview_fields = {
        field: ti_source[field]
        for field in OVERVIEW_FIELDS
        if field in ti_source and ti_source[field] is not None
    }
    missing: list[str] = []
    if not canonical_state:
        missing.append("canonical_state")
    if not subdomains:
        missing.append("subdomains")
    if not elite_source_present:
        missing.append("elite_analytics")

    payload = {
        "format": TI_MATERIALIZED_STATE_FORMAT,
        "schema_version": TI_MATERIALIZED_STATE_SCHEMA_VERSION,
        "composite_snapshot_id": str(composite_snapshot_id),
        "generated_at": _json_safe(generated_at),
        "projection_version": _json_safe(manifest.get("projection_version")),
        "overview_fields": _json_safe(overview_fields),
        "canonical_state": _json_safe(canonical_state),
        "subdomains": _json_safe(subdomains),
        "subdomains_by_key": _json_safe(subdomains_by_key),
        "pillar_relationships": _json_safe(relationships),
        "dependency_manifest": _json_safe(dependency_manifest),
        "temporal_context": _json_safe(temporal_context),
        "elite_analytics": _json_safe(elite),
    }
    return payload, missing


def build_ti_materialized_state_projection_values(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    composite_snapshot_id: str,
    snapshot_revision_id: str | None,
    source_kind: str,
    source_claim_hash: str | None,
    bundle_json: Mapping[str, Any] | None = None,
    trust_projection_json: Mapping[str, Any] | None = None,
    canonical_trust_intelligence: Mapping[str, Any] | None = None,
    canonical_elite_fallback: Mapping[str, Any] | None = None,
    generated_at: Any = None,
) -> dict[str, Any]:
    if min(int(workspace_id), int(claim_id), int(version_number)) < 1:
        raise ValueError("workspace_id, claim_id, and version_number must be positive.")
    if source_kind not in {"IMMUTABLE_REVISION", "LEGACY_SNAPSHOT"}:
        raise ValueError("Unsupported TI materialized-state source_kind.")

    bundle = bundle_json if isinstance(bundle_json, Mapping) else {}
    trust_projection = trust_projection_json if isinstance(trust_projection_json, Mapping) else {}
    ti_root = canonical_trust_intelligence
    if ti_root is None:
        candidate = bundle.get("trust_intelligence")
        ti_root = candidate if isinstance(candidate, Mapping) else {}
    elite_fallback = canonical_elite_fallback
    if elite_fallback is None:
        analytics = bundle.get("analytics") if isinstance(bundle.get("analytics"), Mapping) else {}
        candidate = analytics.get("trust_intelligence_elite")
        elite_fallback = candidate if isinstance(candidate, Mapping) else {}

    if source_kind == "IMMUTABLE_REVISION":
        digest = str(source_claim_hash or "").strip().lower()
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise ValueError("Immutable TI state projections require a SHA-256 source hash.")
        if not snapshot_revision_id:
            raise ValueError("Immutable TI state projections require snapshot_revision_id.")
        verified = True
        digest_value: str | None = digest
    else:
        if snapshot_revision_id is not None or source_claim_hash is not None:
            raise ValueError("Legacy TI state projections must not claim revision/hash verification.")
        verified = False
        digest_value = None

    payload, missing = build_ti_materialized_state_payload(
        composite_snapshot_id=composite_snapshot_id,
        generated_at=generated_at,
        trust_projection_json=trust_projection,
        canonical_trust_intelligence=ti_root,
        canonical_elite_fallback=elite_fallback,
    )
    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    if len(raw) > MAX_TI_MATERIALIZED_STATE_BYTES:
        raise ValueError("TI materialized-state projection exceeds the 64 MiB safety limit.")
    compressed = zlib.compress(raw, level=6)
    return {
        "workspace_id": int(workspace_id),
        "claim_id": int(claim_id),
        "version_number": int(version_number),
        "composite_snapshot_id": str(composite_snapshot_id),
        "projection_schema_version": TI_MATERIALIZED_STATE_SCHEMA_VERSION,
        "snapshot_revision_id": str(snapshot_revision_id) if snapshot_revision_id else None,
        "source_kind": source_kind,
        "source_claim_hash": digest_value,
        "source_hash_verified": verified,
        "projection_status": "PARTIAL" if missing else "COMPLETE",
        "missing_fields": missing,
        "payload_zlib": compressed,
        "payload_sha256": hashlib.sha256(raw).hexdigest(),
        "payload_uncompressed_bytes": len(raw),
        "payload_compressed_bytes": len(compressed),
        "source_generated_at": generated_at,
    }


def decode_ti_materialized_state_payload_bytes(
    payload_zlib: bytes,
    *,
    expected_sha256: str,
    expected_uncompressed_bytes: int,
) -> bytes:
    """Decode and verify the compressed payload, returning immutable JSON bytes."""
    if not isinstance(payload_zlib, (bytes, bytearray, memoryview)):
        raise ValueError("TI materialized-state payload is not binary.")
    expected_size = int(expected_uncompressed_bytes or 0)
    if expected_size < 1 or expected_size > MAX_TI_MATERIALIZED_STATE_BYTES:
        raise ValueError("TI materialized-state payload size metadata is invalid.")
    decompressor = zlib.decompressobj()
    decoded = decompressor.decompress(bytes(payload_zlib), MAX_TI_MATERIALIZED_STATE_BYTES + 1)
    if (
        len(decoded) > MAX_TI_MATERIALIZED_STATE_BYTES
        or decompressor.unconsumed_tail
        or decompressor.unused_data
        or not decompressor.eof
    ):
        raise ValueError("TI materialized-state compressed payload exceeds its safety limit or is incomplete.")
    decoded += decompressor.flush()
    if len(decoded) != expected_size:
        raise ValueError("TI materialized-state payload length verification failed.")
    actual_hash = hashlib.sha256(decoded).hexdigest()
    if actual_hash.casefold() != str(expected_sha256 or "").casefold():
        raise ValueError("TI materialized-state payload checksum verification failed.")
    return decoded


def parse_ti_materialized_state_payload_json(decoded: bytes) -> dict[str, Any]:
    """Parse previously checksum-verified JSON bytes into a fresh response object."""
    if not isinstance(decoded, bytes) or not decoded or len(decoded) > MAX_TI_MATERIALIZED_STATE_BYTES:
        raise ValueError("TI materialized-state decoded JSON bytes are invalid.")
    value = json.loads(decoded.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("TI materialized-state payload root is not an object.")
    if value.get("format") != TI_MATERIALIZED_STATE_FORMAT:
        raise ValueError("Unsupported TI materialized-state payload format.")
    if int(value.get("schema_version") or 0) != TI_MATERIALIZED_STATE_SCHEMA_VERSION:
        raise ValueError("Unsupported TI materialized-state payload schema version.")
    return value


def decode_ti_materialized_state_payload(
    payload_zlib: bytes,
    *,
    expected_sha256: str,
    expected_uncompressed_bytes: int,
) -> dict[str, Any]:
    decoded = decode_ti_materialized_state_payload_bytes(
        payload_zlib,
        expected_sha256=expected_sha256,
        expected_uncompressed_bytes=expected_uncompressed_bytes,
    )
    return parse_ti_materialized_state_payload_json(decoded)


def overview_projection_from_payload(payload: Mapping[str, Any], pillar_builder) -> dict[str, Any]:
    trust_intelligence = dict(payload.get("overview_fields") or {})
    canonical_state = payload.get("canonical_state") if isinstance(payload.get("canonical_state"), Mapping) else {}
    subdomains = payload.get("subdomains") if isinstance(payload.get("subdomains"), Mapping) else {}
    elite_payload = payload.get("elite_analytics") if isinstance(payload.get("elite_analytics"), Mapping) else {}
    elite = {"metadata": dict(elite_payload.get("metadata") or {})}
    for field in ("methodology_version", "basis", "limitations"):
        if elite_payload.get(field) is not None:
            elite[field] = elite_payload[field]
    relationships = payload.get("pillar_relationships")
    if isinstance(relationships, list):
        relationships = tuple(dict(item) for item in relationships if isinstance(item, Mapping))
    else:
        relationships = ()

    trust_intelligence["pillar_intelligence"] = pillar_builder(subdomains)
    trust_intelligence["canonical_state"] = dict(canonical_state)
    trust_intelligence["subdomains"] = dict(subdomains)
    trust_intelligence["pillar_relationships"] = relationships
    dependency_manifest = payload.get("dependency_manifest")
    temporal_context = payload.get("temporal_context")
    if isinstance(dependency_manifest, (Mapping, list)):
        trust_intelligence["dependency_manifest"] = dependency_manifest
    if isinstance(temporal_context, (Mapping, list)):
        trust_intelligence["temporal_context"] = temporal_context
    trust_intelligence["elite_analytics"] = elite
    return {
        "trust_intelligence": trust_intelligence,
        "composite_snapshot_id": payload.get("composite_snapshot_id"),
        "generated_at": payload.get("generated_at"),
        "projection_version": payload.get("projection_version"),
    }


def subdomain_projection_from_payload(payload: Mapping[str, Any], internal_subdomain_key: str) -> dict[str, Any]:
    key = str(internal_subdomain_key or "").strip().upper()
    subdomains_by_key = payload.get("subdomains_by_key") if isinstance(payload.get("subdomains_by_key"), Mapping) else {}
    subdomain = subdomains_by_key.get(key)
    elite_payload = payload.get("elite_analytics") if isinstance(payload.get("elite_analytics"), Mapping) else {}
    elite: dict[str, Any] = {}
    if isinstance(elite_payload.get("metadata"), Mapping):
        elite["metadata"] = dict(elite_payload["metadata"])
    for field in ("methodology_version", "basis", "limitations"):
        if elite_payload.get(field) is not None:
            elite[field] = elite_payload[field]
    graph_fields = ("verification_coverage_graph", "pillar_coverage_heatmap_graph", "capital_allocation_readiness_state_graph", "confidence_evidence_quality_graph") if key == "TI-04" else GRAPH_FIELDS
    for field in graph_fields:
        if elite_payload.get(field) is not None:
            elite[field] = elite_payload[field]
    if key == "TI-08":
        for field in DECISION_CONTEXT_FIELDS:
            if elite_payload.get(field) is not None:
                elite[field] = elite_payload[field]
    canonical_state = payload.get("canonical_state") if isinstance(payload.get("canonical_state"), Mapping) else {}
    return {
        "composite_snapshot_id": payload.get("composite_snapshot_id"),
        "generated_at": payload.get("generated_at"),
        "projection_version": payload.get("projection_version"),
        "elite_analytics": elite,
        "canonical_state": dict(canonical_state),
        "subdomain": subdomain if isinstance(subdomain, Mapping) else None,
    }
