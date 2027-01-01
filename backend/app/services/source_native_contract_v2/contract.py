"""Source-native semantic descriptors and exact mapping evaluation.

Mapping rules are server-owned and never loaded from source payloads. The
default catalog contains only reviewed mappings for exact, named synthetic IEC
test fixture identities in the TEST environment. Real institutional metrics
remain unmapped unless an operator approves an exact source/schema/key rule.
Unknown source objects remain inventoried; they are not discarded.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import date, datetime, timezone
from decimal import Decimal
import math
from hashlib import sha256
import json
import re
from typing import Any, Iterable, Mapping, Sequence

CONTRACT_VERSION = "TTL-SOURCE-NATIVE-CONTRACT-1.3"
DIMENSIONS = frozenset({
    "MONETARY", "PRICE", "RATIO", "PERCENT", "COUNT", "DURATION",
    "QUANTITY", "SCORE", "BOOLEAN", "TEXT", "DATE", "UNKNOWN",
})

_DIMENSION_ALIASES = {
    "MONEY": "MONETARY", "CURRENCY_AMOUNT": "MONETARY", "AMOUNT": "MONETARY",
    "PERCENTAGE": "PERCENT", "PCT": "PERCENT", "%": "PERCENT",
    "INTEGER_COUNT": "COUNT", "NUMBER_OF": "COUNT", "TIME": "DURATION",
    "SECONDS": "DURATION", "MILLISECONDS": "DURATION", "PRICE_PER_UNIT": "PRICE",
    "ENUM": "TEXT", "STRING": "TEXT", "UNKNOWN_DIMENSION": "UNKNOWN",
}


def _token(value: Any) -> str:
    raw = getattr(value, "value", value)
    return re.sub(r"[^A-Z0-9]+", "_", str(raw or "").strip().upper()).strip("_")


def _trusted_canonical_metadata(obj: Any) -> Mapping[str, Any] | None:
    """Return server-persisted canonical acquisition metadata only.

    Raw Registry rows keep this context under ``metadata.__ttl_canonical_payload``.
    The claim-scoped Registry serializer removes that wrapper from ``metadata``
    and exposes the same stored body as top-level ``canonical_payload``. Accept
    that serialized form only when it also carries the server-owned Registry row
    identity/lifecycle envelope and the canonical payload identity agrees with
    the outer Registry identity. An arbitrary source-supplied ``canonical_payload``
    by itself is not trusted for source family, schema, or environment approval.
    """
    metadata = _read_direct(obj, "metadata")
    if isinstance(metadata, Mapping):
        canonical = metadata.get("__ttl_canonical_payload")
        if isinstance(canonical, Mapping):
            canonical_metadata = canonical.get("metadata")
            return canonical_metadata if isinstance(canonical_metadata, Mapping) else None

    # get_v2_claim_registry_context serializes durable Registry rows by popping
    # the private wrapper from metadata and returning its body as canonical_payload.
    # Use that projection only when its server-owned identity/lifecycle envelope
    # proves that this is a registered row, not an arbitrary source payload.
    canonical = _read_direct(obj, "canonical_payload")
    if not isinstance(canonical, Mapping):
        return None
    canonical_evidence_id = _read_direct(obj, "canonical_evidence_id")
    workspace_id = _read_direct(obj, "workspace_id")
    registered_at = _read_direct(obj, "registered_at")
    lifecycle = _read_direct(obj, "lifecycle")
    identity = canonical.get("identity")
    payload_evidence_id = identity.get("canonical_evidence_id") if isinstance(identity, Mapping) else None
    if (
        canonical_evidence_id in (None, "")
        or workspace_id is None
        or registered_at in (None, "")
        or lifecycle in (None, "")
        or payload_evidence_id in (None, "")
        or str(payload_evidence_id) != str(canonical_evidence_id)
    ):
        return None
    canonical_metadata = canonical.get("metadata")
    return canonical_metadata if isinstance(canonical_metadata, Mapping) else None


def _read_trusted_source_context(obj: Any, *names: str) -> Any:
    """Read source identity from registered fields and canonical acquisition context.

    This function reads direct registered fields, the server-normalized
    canonical metadata wrapper, and explicitly named descriptors persisted in
    Registry metadata. It never uses raw_payload or custom_fields to authorize
    source family/system/schema/environment identity. Mapping approval still
    comes only from a server-owned exact MappingRule.
    """
    for name in names:
        value = _read_direct(obj, name)
        if value is not None:
            return value

    metadata = _read_direct(obj, "metadata")
    canonical_metadata = _trusted_canonical_metadata(obj)
    for container in (metadata, canonical_metadata):
        if not isinstance(container, Mapping):
            continue
        for name in names:
            value = container.get(name)
            if value is not None:
                return value

    # The Registry can persist a server-produced descriptor inside its
    # first-party metadata wrapper. Read these explicit descriptor names only
    # from metadata/canonical metadata; never discover them inside raw_payload.
    descriptor_names = (
        "source_native_metric_descriptor",
        "source_native_descriptor",
        "source_metric_descriptor",
        "native_metric_descriptor",
    )
    for container in (metadata, canonical_metadata):
        if not isinstance(container, Mapping):
            continue
        for descriptor_name in descriptor_names:
            descriptor = container.get(descriptor_name)
            if not isinstance(descriptor, Mapping):
                continue
            for name in names:
                value = descriptor.get(name)
                if value is not None:
                    return value

    # Source metric identity is part of the persisted canonical metadata
    # contract for metric rows; do not search the outer raw source payload.
    for container in (metadata, canonical_metadata):
        if not isinstance(container, Mapping):
            continue
        metric = container.get("source_metric")
        if isinstance(metric, Mapping):
            for name in names:
                value = metric.get(name)
                if value is not None:
                    return value

    # Native record keys/field names may be held by the canonical structured
    # field projection. These fields nominate a native key only; they cannot
    # approve it without an exact server-owned source/schema/key rule.
    if any(name in {"institutional_source_record_type", "source_record_type", "record_type", "native_type", "native_key", "source_metric_key", "metric_key", "source_metric_id", "metric_id"} for name in names):
        for container in (metadata, canonical_metadata):
            if not isinstance(container, Mapping):
                continue
            for child_name in ("institutional_source_fields", "institutional_source_scope", "source_metric"):
                child = container.get(child_name)
                if not isinstance(child, Mapping):
                    continue
                for name in names:
                    value = child.get(name)
                    if value is not None:
                        return value
    return None


def _read_source_environment(obj: Any) -> Any:
    """Read only a persisted acquisition environment, never a raw payload label."""
    return _read_trusted_source_context(
        obj, "institutional_source_environment", "source_environment", "source_metric_environment"
    )


def _read(obj: Any, *names: str) -> Any:
    """Read fields from an object and explicitly named Registry envelopes.

    The trusted canonical wrapper is consulted directly after record metadata
    and before provider/raw payload envelopes. It is not recursively searched;
    its exact metadata and named source_metric/native-field children are the
    only added paths. Mapping authority remains in server-owned MappingRules.
    """
    for name in names:
        value = _read_direct(obj, name)
        if value is not None:
            return value

    descriptor_names = (
        "source_native_metric_descriptor",
        "source_native_descriptor",
        "source_metric_descriptor",
        "native_metric_descriptor",
    )
    for descriptor_name in descriptor_names:
        descriptor = _read_direct(obj, descriptor_name)
        if isinstance(descriptor, Mapping):
            for name in names:
                value = descriptor.get(name)
                if value is not None:
                    return value

    envelope_names = (
        "identity", "provenance", "metadata", "provider",
        "canonical_payload", "provenance_payload", "raw_payload",
        "custom_fields", "institutional_source_fields",
        "institutional_source_scope", "source_metric",
    )
    nested_names = (
        "source_metric", "institutional_source_fields",
        "institutional_source_scope",
    )

    envelopes: list[Mapping[str, Any]] = []
    canonical_metadata = _trusted_canonical_metadata(obj)
    for envelope_name in envelope_names:
        envelope = _read_direct(obj, envelope_name)
        if isinstance(envelope, Mapping):
            envelopes.append(envelope)
        if envelope_name == "metadata" and isinstance(canonical_metadata, Mapping):
            # Place server-normalized acquisition context immediately after the
            # ordinary metadata wrapper and before raw provider/source payloads.
            envelopes.append(canonical_metadata)

    # Check direct named fields in recognized envelopes before nested envelopes.
    for envelope in envelopes:
        for name in names:
            value = envelope.get(name)
            if value is not None:
                return value

    # Registry read models may persist the server-produced semantic descriptor
    # under metadata/provenance rather than flattening its fields onto the
    # canonical evidence envelope. Read only these named descriptor containers
    # from trusted Registry wrappers; never traverse a source raw_payload to
    # discover a descriptor, because a source must not self-assert approval.
    trusted_descriptor_envelopes = (
        "identity", "provenance", "metadata", "provider",
        "canonical_payload", "provenance_payload", "custom_fields",
    )
    for envelope_name in trusted_descriptor_envelopes:
        envelope = _read_direct(obj, envelope_name)
        if not isinstance(envelope, Mapping):
            continue
        for descriptor_name in descriptor_names:
            descriptor = envelope.get(descriptor_name)
            if not isinstance(descriptor, Mapping):
                continue
            for name in names:
                value = descriptor.get(name)
                if value is not None:
                    return value

    # Legacy adapters may use one specifically named nested container.
    # Keep this bounded to one level rather than recursively searching payloads.
    for envelope in envelopes:
        for nested_name in nested_names:
            nested = envelope.get(nested_name)
            if not isinstance(nested, Mapping):
                continue
            for name in names:
                value = nested.get(name)
                if value is not None:
                    return value
    return None


def _read_direct(obj: Any, name: str) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def _iso(value: Any) -> str | None:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None:
        return None
    text = str(value).strip()
    return text or None


_PRESENTATION_SENSITIVE_TOKENS = frozenset({
    "PASSWORD", "PASSCODE", "SECRET", "TOKEN", "AUTHORIZATION",
    "CREDENTIAL", "API_KEY", "ACCESS_KEY", "PRIVATE_KEY", "SESSION",
    "EMAIL", "PHONE", "MOBILE", "CONTACT", "ADDRESS", "SSN", "PASSPORT", "NATIONAL_ID",
    "TAX_ID", "BANK_ACCOUNT", "ACCOUNT_NUMBER", "ROUTING_NUMBER",
    "IBAN", "BIC", "SWIFT_CODE", "DATE_OF_BIRTH", "BIRTH_DATE",
    "CUSTOMER_NAME", "PERSON_NAME", "FIRST_NAME", "LAST_NAME", "FULL_NAME", "OWNER_NAME",
})

_SOURCE_METRIC_STANDARD_FIELDS = frozenset({
    "SOURCE_METRIC_KEY", "METRIC_KEY", "SOURCE_METRIC_ID", "METRIC_ID",
    "NATIVE_KEY", "SOURCE_METRIC_VALUE", "METRIC_VALUE", "VALUE",
    "SOURCE_REPORTED_VALUE", "SOURCE_METRIC_UNIT", "UNIT",
    "SOURCE_REPORTED_UNIT", "SOURCE_METRIC_CURRENCY", "CURRENCY",
    "SOURCE_REPORTED_CURRENCY", "SOURCE_METRIC_QUANTITY_DIMENSION",
    "SOURCE_METRIC_DIMENSION", "QUANTITY_DIMENSION", "MEASURE_DIMENSION",
    "QUANTITY_KIND", "SOURCE_METRIC_QUANTITY_KIND", "METRIC_DIMENSION",
    "SOURCE_METRIC_PRODUCER", "PRODUCER", "PROVIDER_NAME",
    "SOURCE_METRIC_PRODUCER_VERSION", "PRODUCER_VERSION",
    "SOURCE_METRIC_METHODOLOGY_NAME", "METHODOLOGY_NAME", "METHOD",
    "SOURCE_METRIC_METHODOLOGY_VERSION", "METHODOLOGY_VERSION",
    "SOURCE_METRIC_PERIOD_SEMANTICS", "PERIOD_SEMANTICS",
    "SOURCE_METRIC_PERIOD_START", "PERIOD_START",
    "SOURCE_METRIC_PERIOD_END", "PERIOD_END",
    "SOURCE_METRIC_REPORTED_AT", "REPORTED_AT",
    "SOURCE_METRIC_GRANULARITY", "GRANULARITY",
    "SOURCE_METRIC_INPUT_BASIS", "INPUT_BASIS",
    "SOURCE_METRIC_INPUT_EVIDENCE_REFS", "INPUT_EVIDENCE_REFS",
    "SOURCE_METRIC_SOURCE_INPUT_REFS", "SOURCE_INPUT_REFS",
    "SOURCE_METRIC_LIMITATIONS", "LIMITATIONS",
})


def _presentation_field_is_sensitive(name: Any) -> bool:
    token = _token(name)
    if not token or token.startswith("__"):
        return True
    parts = set(token.split("_"))
    single_tokens = {item for item in _PRESENTATION_SENSITIVE_TOKENS if "_" not in item}
    compound_tokens = {item for item in _PRESENTATION_SENSITIVE_TOKENS if "_" in item}
    compound_match = any(
        token == item or token.startswith(item + "_") or token.endswith("_" + item) or ("_" + item + "_") in token
        for item in compound_tokens
    )
    return bool(parts.intersection(single_tokens)) or compound_match


def _presentation_value(value: Any, *, depth: int = 0) -> Any:
    """Return bounded JSON-safe source detail values; never reads raw_payload."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned[:1000] if cleaned else None
    if depth >= 2:
        return None
    if isinstance(value, Mapping):
        projected: dict[str, Any] = {}
        for raw_name, raw_value in list(value.items())[:50]:
            name = str(raw_name).strip()
            if not name or len(name) > 128 or _presentation_field_is_sensitive(name):
                continue
            safe_value = _presentation_value(raw_value, depth=depth + 1)
            if safe_value is not None:
                projected[name] = safe_value
        return projected or None
    if isinstance(value, (list, tuple)):
        projected_items = [
            safe_value for item in list(value)[:50]
            if (safe_value := _presentation_value(item, depth=depth + 1)) is not None
        ]
        return projected_items or None
    return None


def _trusted_source_attribute_containers(obj: Any) -> tuple[tuple[str, Mapping[str, Any]], ...]:
    """Read only named Registry structured projections, never raw provider payloads."""
    candidates: list[tuple[str, Mapping[str, Any]]] = []

    for name in ("source_metric", "institutional_source_fields", "institutional_source_scope"):
        value = _read_direct(obj, name)
        if isinstance(value, Mapping):
            candidates.append((name, value))

    metadata = _read_direct(obj, "metadata")
    canonical_metadata = _trusted_canonical_metadata(obj)
    for container_name, container in (("metadata", metadata), ("canonical_metadata", canonical_metadata)):
        if not isinstance(container, Mapping):
            continue
        for name in ("source_metric", "institutional_source_fields", "institutional_source_scope"):
            value = container.get(name)
            if isinstance(value, Mapping):
                candidates.append((name, value))

    # The serialized Registry context uses canonical_payload rather than the
    # private metadata wrapper. _trusted_canonical_metadata validates its
    # server-owned row identity/lifecycle envelope before it is included above.
    deduplicated: list[tuple[str, Mapping[str, Any]]] = []
    seen_containers: set[tuple[str, int]] = set()
    for name, container in candidates:
        identity = (name, id(container))
        if identity not in seen_containers:
            seen_containers.add(identity)
            deduplicated.append((name, container))
    return tuple(deduplicated)


def _source_adaptive_attributes(obj: Any, *, object_kind: str) -> tuple[dict[str, Any], ...]:
    """Create display-only attributes from approved structured source envelopes.

    These values are observations for presentation. They never authorize a
    source mapping, scope, requirement match, metric calculation or verification.
    """
    attributes: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    normalized_kind = _token(object_kind)

    for container_name, container in _trusted_source_attribute_containers(obj):
        for raw_name, raw_value in container.items():
            if len(attributes) >= 100:
                return tuple(attributes)
            field_name = str(raw_name).strip()
            if (
                not field_name
                or len(field_name) > 128
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,127}", field_name)
                or _presentation_field_is_sensitive(field_name)
            ):
                continue
            field_token = _token(field_name)
            if normalized_kind == "SOURCE_METRIC" and field_token in _SOURCE_METRIC_STANDARD_FIELDS:
                continue
            identity = field_name.casefold()
            if identity in seen_names:
                continue
            safe_value = _presentation_value(raw_value)
            if safe_value is None:
                continue
            seen_names.add(identity)
            if isinstance(safe_value, bool):
                value_type = "BOOLEAN"
            elif isinstance(safe_value, int):
                value_type = "INTEGER"
            elif isinstance(safe_value, float):
                value_type = "NUMBER"
            elif isinstance(safe_value, dict):
                value_type = "OBJECT"
            elif isinstance(safe_value, list):
                value_type = "ARRAY"
            else:
                value_type = "TEXT"
            attributes.append({
                "field": field_name,
                "display_label": re.sub(r"[_.-]+", " ", field_name).strip().title(),
                "source_container": container_name,
                "source_reported_value": safe_value,
                "value_type": value_type,
                "presentation_role": "SOURCE_REPORTED_DETAIL",
                "semantic_status": "NOT_INFERRED_FROM_FIELD_NAME",
                "display_only": True,
                "requirement_eligible": False,
            })

    return tuple(attributes)


def _explicit_quantity_dimension(metric: Any) -> str:
    explicit = _read(
        metric,
        "source_metric_quantity_dimension", "source_metric_dimension",
        "quantity_dimension", "measure_dimension", "quantity_kind",
        "source_metric_quantity_kind", "metric_dimension",
    )
    token = _token(explicit)
    if token:
        token = _DIMENSION_ALIASES.get(token, token)
        return token if token in DIMENSIONS else "UNKNOWN"
    return "UNKNOWN"


def _unit_quantity_dimension(metric: Any) -> str:
    unit = _token(_read(metric, "source_metric_unit", "unit", "measurement_unit", "source_reported_unit"))
    currency = _token(_read(metric, "source_metric_currency", "currency", "native_currency", "source_reported_currency"))
    # Unit and currency agree: unit expresses denomination, currency provides
    # the code. The currency attribute by itself is intentionally insufficient.
    if unit and currency and unit == currency and re.fullmatch(r"[A-Z]{3}", unit):
        return "MONETARY"
    unit_aliases = {
        "PERCENT": "PERCENT", "PCT": "PERCENT", "PERCENTAGE": "PERCENT",
        "BPS": "PERCENT", "BASIS_POINTS": "PERCENT", "RATIO": "RATIO",
        "COUNT": "COUNT", "SECONDS": "DURATION", "MILLISECONDS": "DURATION",
        "MS": "DURATION", "S": "DURATION", "MINUTES": "DURATION",
        "HOURS": "DURATION", "DAYS": "DURATION", "SCORE": "SCORE",
        "PRICE": "PRICE", "BOOLEAN": "BOOLEAN", "TEXT": "TEXT",
    }
    return unit_aliases.get(unit, "UNKNOWN")


def _source_dimension_conflict(metric: Any) -> bool:
    explicit = _explicit_quantity_dimension(metric)
    unit_dimension = _unit_quantity_dimension(metric)
    return explicit != "UNKNOWN" and unit_dimension != "UNKNOWN" and explicit != unit_dimension


def metric_quantity_dimension(metric: Any, mapping_rules: Sequence[MappingRule] = ()) -> str:
    """Resolve a typed dimension without treating currency alone as proof of money.

    A unit explicitly denominated in the same currency (e.g. unit=USD and
    currency=USD) is a typed monetary declaration. If the source omitted a
    dimension, an exact approved server-owned MappingRule may provide it.
    """
    if _source_dimension_conflict(metric):
        return "UNKNOWN"
    explicit_dimension = _explicit_quantity_dimension(metric)
    if explicit_dimension != "UNKNOWN":
        return explicit_dimension
    unit_dimension = _unit_quantity_dimension(metric)
    if unit_dimension != "UNKNOWN":
        return unit_dimension
    if mapping_rules:
        mapped = resolve_mapping(metric, mapping_rules, object_kind="SOURCE_METRIC")
        if mapped.get("mapping_status") == "APPROVED" and mapped.get("quantity_dimension"):
            return str(mapped["quantity_dimension"])
    return "UNKNOWN"


@dataclass(frozen=True, slots=True)
class MappingRule:
    """Server-approved exact mapping for one source-native object identity."""

    source_adapter_family: str
    source_schema_version: str
    native_object_kind: str
    native_key: str
    target_semantic_type: str
    mapping_version: str
    approved: bool = False
    source_system_id: str | None = None
    quantity_dimension: str | None = None
    field_projection: tuple[tuple[str, str], ...] = ()  # (target field, source field)
    field_dimensions: tuple[tuple[str, str], ...] = ()
    unit: str | None = None
    currency_policy: str = "PRESERVE"
    metric_definition_id: str | None = None
    methodology_name: str | None = None
    methodology_version: str | None = None
    period_semantics: str | None = None
    allowed_environments: tuple[str, ...] = ()
    required_scope_fields: tuple[str, ...] = ()
    required_lineage_fields: tuple[str, ...] = ()
    requires_input_basis: bool = False
    requires_input_references: bool = False
    domain_views: tuple[str, ...] = ()
    claim_types: tuple[str, ...] = ()
    evidence_role: str = "SUPPORTING"
    valid_from: str | None = None
    valid_until: str | None = None
    # Optional server-approved canonical metric key. This is deliberately distinct
    # from target_semantic_type=SOURCE_METRIC, which only says that the object is
    # a source metric and does not define what that metric measures.
    canonical_metric_key: str | None = None
    # Exact canonical requirement targets this approved source metric may satisfy.
    # This is per-mapping governance, not a provider-wide or global name allowlist.
    approved_requirement_targets: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        # Freeze sequence-valued inputs even when callers pass mutable lists.
        # The catalog fingerprint must describe an immutable reviewed rule set.
        for field_name in ("domain_views", "claim_types", "allowed_environments", "required_scope_fields", "required_lineage_fields"):
            object.__setattr__(self, field_name, tuple(getattr(self, field_name) or ()))
        approved_targets = tuple(sorted({_token(value) for value in (self.approved_requirement_targets or ()) if _token(value)}))
        object.__setattr__(self, "approved_requirement_targets", approved_targets)
        object.__setattr__(self, "field_projection", tuple(tuple(pair) for pair in (self.field_projection or ())))
        object.__setattr__(self, "field_dimensions", tuple(tuple(pair) for pair in (self.field_dimensions or ())))
        required = (self.source_adapter_family, self.source_schema_version,
                    self.native_object_kind, self.native_key,
                    self.target_semantic_type, self.mapping_version)
        if any(not str(v or "").strip() for v in required):
            raise ValueError("MappingRule requires exact source family, schema, kind, key, target and version.")
        if self.quantity_dimension is not None:
            dimension = _DIMENSION_ALIASES.get(_token(self.quantity_dimension), _token(self.quantity_dimension))
            if dimension not in DIMENSIONS:
                raise ValueError(f"Unsupported quantity_dimension: {self.quantity_dimension!r}")
        field_name_pattern = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
        projection_targets = [str(target).strip() for target, _source in self.field_projection]
        projection_sources = [str(source).strip() for _target, source in self.field_projection]
        if (
            any(not field_name_pattern.fullmatch(name) for name in projection_targets + projection_sources)
            or len(projection_targets) != len(set(projection_targets))
        ):
            raise ValueError("field_projection must use unique simple field identifiers for target and source fields.")
        for field_name, dimension_name in self.field_dimensions:
            dimension = _DIMENSION_ALIASES.get(_token(dimension_name), _token(dimension_name))
            if not field_name_pattern.fullmatch(str(field_name).strip()) or dimension not in DIMENSIONS:
                raise ValueError("field_dimensions must contain simple field identifiers and supported dimensions.")
        policy = _token(self.currency_policy)
        if policy not in {"PRESERVE", "FX_NORMALIZE", "MONETARY_NORMALIZE"}:
            raise ValueError("currency_policy must be PRESERVE, FX_NORMALIZE or MONETARY_NORMALIZE.")
        if self.evidence_role.strip().upper() not in {"REQUIRED", "REQUIREMENT_ALTERNATIVE", "SUPPORTING", "CORROBORATING", "DISPLAY_ONLY"}:
            raise ValueError("evidence_role must be REQUIRED, REQUIREMENT_ALTERNATIVE, SUPPORTING, CORROBORATING, or DISPLAY_ONLY.")
        canonical_metric_key = str(self.canonical_metric_key or "").strip().lower()
        if canonical_metric_key:
            if _token(self.native_object_kind) not in {"SOURCE_METRIC", "METRIC"}:
                raise ValueError("canonical_metric_key is supported only for SOURCE_METRIC mappings.")
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,127}", canonical_metric_key):
                raise ValueError("canonical_metric_key must be a canonical lowercase snake_case identifier.")
            object.__setattr__(self, "canonical_metric_key", canonical_metric_key)
        else:
            object.__setattr__(self, "canonical_metric_key", None)
        if approved_targets:
            if _token(self.native_object_kind) != "SOURCE_METRIC" or _token(self.target_semantic_type) != "SOURCE_METRIC":
                raise ValueError("approved_requirement_targets may only be declared by SOURCE_METRIC mappings.")
            if self.evidence_role.strip().upper() not in {"REQUIRED", "REQUIREMENT_ALTERNATIVE"}:
                raise ValueError("A source-metric requirement target requires evidence_role REQUIRED or REQUIREMENT_ALTERNATIVE.")

    def fingerprint(self) -> str:
        payload = asdict(self)
        # Preserve all legacy fingerprints when this new opt-in field is absent.
        # Explicit canonical mappings are fingerprinted so changing the target
        # invalidates the prior mapping identity.
        if not payload.get("canonical_metric_key"):
            payload.pop("canonical_metric_key", None)
        if not payload.get("approved_requirement_targets"):
            payload.pop("approved_requirement_targets", None)
        else:
            payload["approved_requirement_targets"] = sorted(_token(v) for v in payload["approved_requirement_targets"])
        payload["source_adapter_family"] = _token(payload["source_adapter_family"])
        payload["source_schema_version"] = str(payload["source_schema_version"]).strip()
        payload["native_object_kind"] = _token(payload["native_object_kind"])
        payload["native_key"] = _token(payload["native_key"])
        payload["target_semantic_type"] = _token(payload["target_semantic_type"])
        payload["domain_views"] = sorted(_token(v) for v in self.domain_views)
        payload["claim_types"] = sorted(_token(v) for v in self.claim_types)
        return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def describe_source_metric(metric: Any, *, mapping_rules: Sequence[MappingRule] = ()) -> dict[str, Any]:
    """Return a source-attributed inventory descriptor without changing input."""
    source_family = _read(metric, "source_adapter_family", "dispatch_family")
    schema = _read(metric, "source_schema_version", "institutional_source_schema_version")
    native_key = _read(metric, "source_metric_key", "metric_key", "source_metric_id", "metric_id", "native_key")
    dimension_conflict = _source_dimension_conflict(metric)
    descriptor = {
        "contract_version": CONTRACT_VERSION,
        "object_kind": "SOURCE_METRIC",
        "evidence_id": _read(metric, "canonical_evidence_id", "evidence_id", "id"),
        "source_adapter_family": str(source_family) if source_family is not None else None,
        "source_system_id": _read(metric, "institutional_source_system_id", "source_system_id", "source_system"),
        "source_schema_version": str(schema) if schema is not None else None,
        "source_profile_id": _read_trusted_source_context(metric, "source_profile_id"),
        "source_evidence_profile_version": _read_trusted_source_context(metric, "source_evidence_profile_version"),
        "source_adapter_ref": _read_trusted_source_context(metric, "source_adapter_ref"),
        "proof_alternative_group_id": _read_trusted_source_context(metric, "proof_alternative_group_id"),
        "proof_alternative_id": _read_trusted_source_context(metric, "proof_alternative_id"),
        "proof_alternative_contract": _read_trusted_source_context(metric, "proof_alternative_contract"),
        "proof_alternative_registry_contracts": _read_trusted_source_context(metric, "proof_alternative_registry_contracts"),
        "proof_coverage_ratio": _read_trusted_source_context(metric, "proof_coverage_ratio"),
        "proof_scope_valid": _read_trusted_source_context(metric, "proof_scope_valid"),
        "proof_time_coverage_valid": _read_trusted_source_context(metric, "proof_time_coverage_valid"),
        "proof_freshness_valid": _read_trusted_source_context(metric, "proof_freshness_valid"),
        "proof_authority_valid": _read_trusted_source_context(metric, "proof_authority_valid"),
        "proof_independence_valid": _read_trusted_source_context(metric, "proof_independence_valid"),
        "proof_integrity_valid": _read_trusted_source_context(metric, "proof_integrity_valid"),
        "source_payload_hash": _read_trusted_source_context(metric, "source_native_payload_hash", "raw_payload_hash", "evidence_hash", "content_hash"),
        "native_key": str(native_key) if native_key is not None else None,
        "source_environment": _read(metric, "institutional_source_environment", "source_environment", "source_metric_environment"),
        "metric_definition_id": _read(metric, "source_metric_definition_id", "metric_definition_id", "definition_id"),
        "source_reported_period_semantics": _read(metric, "source_metric_period_semantics", "period_semantics"),
        "producer": _read(metric, "source_metric_producer", "producer", "provider_name"),
        "producer_version": _read(metric, "source_metric_producer_version", "producer_version"),
        # Preserve the exact source value as reported; never convert it here.
        "source_reported_value": _read(metric, "source_metric_value", "metric_value", "value", "source_reported_value"),
        "source_reported_unit": _read(metric, "source_metric_unit", "unit", "source_reported_unit"),
        "source_reported_currency": _read(metric, "source_metric_currency", "currency", "source_reported_currency"),
        "quantity_dimension": metric_quantity_dimension(metric, mapping_rules),
        "declared_quantity_dimension": _explicit_quantity_dimension(metric),
        "unit_quantity_dimension": _unit_quantity_dimension(metric),
        "quantity_dimension_conflict": dimension_conflict,
        "quantity_dimension_source": (
            "CONFLICTING_SOURCE_DECLARATIONS" if dimension_conflict
            else "SOURCE_TYPED_DIMENSION" if _explicit_quantity_dimension(metric) != "UNKNOWN"
            else "SOURCE_TYPED_UNIT" if _unit_quantity_dimension(metric) != "UNKNOWN"
            else "APPROVED_SERVER_MAPPING" if mapping_rules and resolve_mapping(metric, mapping_rules, object_kind="SOURCE_METRIC").get("mapping_status") == "APPROVED"
            else "UNKNOWN"
        ),
        "methodology_name": _read(metric, "source_metric_methodology_name", "methodology_name", "method"),
        "methodology_version": _read(metric, "source_metric_methodology_version", "methodology_version"),
        "period_start": _iso(_read(metric, "source_metric_period_start", "period_start")),
        "period_end": _iso(_read(metric, "source_metric_period_end", "period_end")),
        "reported_at": _iso(_read(metric, "source_metric_reported_at", "reported_at")),
        "granularity": _read(metric, "source_metric_granularity", "granularity"),
        "scope": _read(metric, "institutional_source_scope", "scope"),
        "input_basis": _read(metric, "source_metric_input_basis", "input_basis"),
        "input_references": _read(metric, "source_metric_input_evidence_refs", "source_metric_source_input_refs", "input_evidence_refs", "source_input_refs", "input_references") or (),
        "limitations": _read(metric, "source_metric_limitations", "limitations") or (),
        "source_attributes": _source_adaptive_attributes(metric, object_kind="SOURCE_METRIC"),
        "mapping_status": "UNMAPPED",
        "mapping_reason": "NO_APPROVED_EXACT_MAPPING",
        "mapping_version": None,
        "mapping_fingerprint": None,
        "target_semantic_type": None,
        "canonical_metric_key": None,
        "domain_views": (),
        "claim_types": (),
        "approved_requirement_targets": (),
        "evidence_role": "SUPPORTING_ONLY_DEFAULT",
        "fx_eligible": False,
    }
    decision = resolve_mapping(metric, mapping_rules, object_kind="SOURCE_METRIC")
    resolved_dimension = descriptor["quantity_dimension"]
    descriptor.update(decision)
    descriptor["quantity_dimension"] = resolved_dimension
    descriptor["fx_eligible"] = (
        descriptor["quantity_dimension"] == "MONETARY"
        and not descriptor.get("quantity_dimension_conflict")
        and bool(descriptor.get("source_reported_currency"))
        and descriptor.get("mapping_status") != "MAPPING_CONTRACT_MISMATCH"
        and (
            descriptor["quantity_dimension_source"] in {"SOURCE_TYPED_DIMENSION", "SOURCE_TYPED_UNIT"}
            or (
                descriptor.get("mapping_status") == "APPROVED"
                and str(descriptor.get("currency_policy") or "PRESERVE").upper() in {"FX_NORMALIZE", "MONETARY_NORMALIZE"}
            )
        )
    )
    return descriptor



def _validity_datetime(value: Any, *, end_of_day: bool = False) -> datetime | None:
    """Parse ISO validity bounds; a date-only end bound includes that whole day."""
    if value is None or not str(value).strip():
        return None
    if isinstance(value, datetime):
        parsed = value
        has_time = True
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
        has_time = False
    else:
        raw = str(value).strip()
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            has_time = "T" in raw or " " in raw
        except ValueError:
            try:
                day = date.fromisoformat(raw)
            except ValueError:
                # Invalid validity bounds fail closed: no mapping should be active.
                raise ValueError(f"Invalid ISO mapping validity bound: {value!r}")
            parsed = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
            has_time = False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)
    if end_of_day and not has_time:
        from datetime import timedelta
        parsed = parsed + timedelta(days=1, microseconds=-1)
    return parsed


def _mapping_mismatch(rule: MappingRule, reason: str) -> dict[str, Any]:
    return {
        "mapping_status": "MAPPING_CONTRACT_MISMATCH",
        "mapping_reason": reason,
        "mapping_version": rule.mapping_version,
        "mapping_fingerprint": rule.fingerprint(),
        "target_semantic_type": None,
        "domain_views": (),
        "claim_types": (),
        "approved_requirement_targets": (),
        "period_semantics": None,
        "evidence_role": "SUPPORTING_ONLY_DEFAULT",
        "currency_policy": "PRESERVE",
        "field_projection": (),
        "field_dimensions": (),
        "quantity_dimension": None,
    }


def _validate_rule_against_object(obj: Any, rule: MappingRule, object_kind: str) -> str | None:
    """Return the first incompatibility between an approved rule and its source object."""
    environment = _read_source_environment(obj)
    if rule.allowed_environments:
        allowed = {_token(value) for value in rule.allowed_environments}
        if environment is None or _token(environment) not in allowed:
            return "SOURCE_ENVIRONMENT_NOT_ALLOWED_OR_MISSING"

    scope = _read(obj, "institutional_source_scope", "source_scope", "scope")
    if rule.required_scope_fields:
        if not isinstance(scope, Mapping):
            return "REQUIRED_SOURCE_SCOPE_MISSING"
        missing = [name for name in rule.required_scope_fields if scope.get(name) is None]
        if missing:
            return "REQUIRED_SOURCE_SCOPE_FIELDS_MISSING"

    if rule.required_lineage_fields:
        if any(_read(obj, field_name) is None for field_name in rule.required_lineage_fields):
            return "REQUIRED_SOURCE_LINEAGE_MISSING"

    is_metric = _token(object_kind) in {"SOURCE_METRIC", "METRIC"}
    if is_metric:
        checks = (
            (rule.unit, _read(obj, "source_metric_unit", "unit", "source_reported_unit"), "SOURCE_METRIC_UNIT_MISMATCH"),
            (rule.metric_definition_id, _read(obj, "source_metric_definition_id", "metric_definition_id", "definition_id"), "SOURCE_METRIC_DEFINITION_MISMATCH"),
            (rule.methodology_name, _read(obj, "source_metric_methodology_name", "methodology_name", "method"), "SOURCE_METRIC_METHODOLOGY_MISMATCH"),
            (rule.methodology_version, _read(obj, "source_metric_methodology_version", "methodology_version"), "SOURCE_METRIC_METHODOLOGY_VERSION_MISMATCH"),
            (rule.period_semantics, _read(obj, "source_metric_period_semantics", "period_semantics"), "SOURCE_METRIC_PERIOD_SEMANTICS_MISMATCH"),
        )
        for expected, actual, reason in checks:
            if expected is not None and (actual is None or _token(expected) != _token(actual)):
                return reason
        if rule.requires_input_basis and not _read(obj, "source_metric_input_basis", "input_basis"):
            return "SOURCE_METRIC_INPUT_BASIS_MISSING"
        if rule.requires_input_references:
            references = _read(obj, "source_metric_input_evidence_refs", "source_metric_source_input_refs", "input_evidence_refs", "source_input_refs")
            if not isinstance(references, (list, tuple, set, frozenset)) or not references:
                return "SOURCE_METRIC_INPUT_REFERENCES_MISSING"

    return None


def resolve_mapping(
    obj: Any,
    mapping_rules: Sequence[MappingRule] = (),
    *,
    object_kind: str | None = None,
) -> dict[str, Any]:
    """Resolve only a server-supplied, approved exact mapping; fail closed."""
    family = _token(_read_trusted_source_context(obj, "source_adapter_family", "dispatch_family"))
    schema = str(_read_trusted_source_context(obj, "source_schema_version", "institutional_source_schema_version") or "").strip()
    source_system = str(_read_trusted_source_context(obj, "institutional_source_system_id", "source_system_id", "source_system") or "").strip()
    kind = _token(object_kind or _read(obj, "evidence_type", "type", "evidence_kind") or "SOURCE_METRIC")
    if kind in {"SOURCE_METRIC", "METRIC"}:
        key = _token(_read_trusted_source_context(obj, "source_metric_key", "metric_key", "source_metric_id", "metric_id", "native_key"))
    else:
        key = _token(_read_trusted_source_context(obj, "institutional_source_record_type", "source_record_type", "record_type", "native_type", "native_key"))
    matching: list[MappingRule] = []
    for rule in mapping_rules:
        if not isinstance(rule, MappingRule) or not rule.approved:
            continue
        if _token(rule.source_adapter_family) != family:
            continue
        if str(rule.source_schema_version).strip() != schema:
            continue
        if _token(rule.native_object_kind) != kind or _token(rule.native_key) != key:
            continue
        if rule.source_system_id is not None and str(rule.source_system_id).strip() != source_system:
            continue
        # Date-only end bounds include the whole declared UTC date; malformed
        # bounds fail closed instead of being compared lexicographically.
        now = datetime.now(timezone.utc)
        try:
            valid_from = _validity_datetime(rule.valid_from)
            valid_until = _validity_datetime(rule.valid_until, end_of_day=True)
        except ValueError:
            # Invalid server configuration fails closed for this mapping only;
            # it must not turn a source inventory read into a service error.
            continue
        if valid_from is not None and now < valid_from:
            continue
        if valid_until is not None and now > valid_until:
            continue
        matching.append(rule)
    if len(matching) != 1:
        return {
            "mapping_status": "UNMAPPED" if not matching else "MAPPING_AMBIGUOUS",
            "mapping_reason": "NO_APPROVED_EXACT_MAPPING" if not matching else "MULTIPLE_APPROVED_EXACT_MAPPINGS",
            "mapping_version": None,
            "mapping_fingerprint": None,
            "target_semantic_type": None,
            "canonical_metric_key": None,
            "domain_views": (),
            "claim_types": (),
            "approved_requirement_targets": (),
            "period_semantics": None,
            "evidence_role": "SUPPORTING_ONLY_DEFAULT",
            "currency_policy": "PRESERVE",
            "field_projection": (),
            "field_dimensions": (),
            "quantity_dimension": None,
        }
    rule = matching[0]
    contract_mismatch = _validate_rule_against_object(obj, rule, kind)
    if contract_mismatch:
        return _mapping_mismatch(rule, contract_mismatch)
    dimension = _DIMENSION_ALIASES.get(_token(rule.quantity_dimension), _token(rule.quantity_dimension)) if rule.quantity_dimension else None
    observed_dimension = metric_quantity_dimension(obj) if kind == "SOURCE_METRIC" else None
    if kind == "SOURCE_METRIC" and _source_dimension_conflict(obj):
        return _mapping_mismatch(rule, "SOURCE_DIMENSION_CONFLICT")
    if dimension and observed_dimension and observed_dimension != "UNKNOWN" and dimension != observed_dimension:
        return _mapping_mismatch(rule, "DECLARED_DIMENSION_CONFLICTS_WITH_APPROVED_MAPPING")
    return {
        "mapping_status": "APPROVED",
        "mapping_reason": "EXACT_APPROVED_SOURCE_SCHEMA_NATIVE_KEY_MATCH",
        "mapping_version": rule.mapping_version,
        "mapping_fingerprint": rule.fingerprint(),
        "target_semantic_type": rule.target_semantic_type,
        # Only the exact server-owned MappingRule may assign this key. Never
        # promote a provider-supplied canonical_metric_key field by itself.
        "canonical_metric_key": rule.canonical_metric_key,
        "domain_views": tuple(rule.domain_views),
        "claim_types": tuple(rule.claim_types),
        "approved_requirement_targets": tuple(rule.approved_requirement_targets),
        "period_semantics": rule.period_semantics,
        "evidence_role": rule.evidence_role.strip().upper(),
        "currency_policy": rule.currency_policy.strip().upper(),
        "field_projection": tuple(rule.field_projection),
        "field_dimensions": tuple(rule.field_dimensions),
        "quantity_dimension": dimension,
    }



def describe_source_native_record(record: Any, *, mapping_rules: Sequence[MappingRule] = ()) -> dict[str, Any]:
    """Describe an institutional native record without forcing a semantic type."""
    source_family = _read(record, "source_adapter_family", "dispatch_family")
    schema = _read(record, "source_schema_version", "institutional_source_schema_version")
    native_key = _read(record, "institutional_source_record_type", "source_record_type", "record_type", "native_type", "native_key")
    if native_key is None:
        native_key = _read(record, "evidence_type", "type", "canonical_type")
    native_fields = _read_trusted_source_context(record, "institutional_source_fields")
    mapping = resolve_mapping(record, mapping_rules, object_kind="INSTITUTIONAL_SOURCE_RECORD")
    return {
        "contract_version": CONTRACT_VERSION,
        "object_kind": "INSTITUTIONAL_SOURCE_RECORD",
        "evidence_id": _read(record, "canonical_evidence_id", "evidence_id", "id"),
        "source_adapter_family": str(source_family) if source_family is not None else None,
        "source_system_id": _read(record, "institutional_source_system_id", "source_system_id", "source_system"),
        "source_schema_version": str(schema) if schema is not None else None,
        "source_profile_id": _read_trusted_source_context(record, "source_profile_id"),
        "source_evidence_profile_version": _read_trusted_source_context(record, "source_evidence_profile_version"),
        "source_adapter_ref": _read_trusted_source_context(record, "source_adapter_ref"),
        "proof_alternative_group_id": _read_trusted_source_context(record, "proof_alternative_group_id"),
        "proof_alternative_id": _read_trusted_source_context(record, "proof_alternative_id"),
        "proof_alternative_contract": _read_trusted_source_context(record, "proof_alternative_contract"),
        "proof_alternative_registry_contracts": _read_trusted_source_context(record, "proof_alternative_registry_contracts"),
        "proof_coverage_ratio": _read_trusted_source_context(record, "proof_coverage_ratio"),
        "proof_scope_valid": _read_trusted_source_context(record, "proof_scope_valid"),
        "proof_time_coverage_valid": _read_trusted_source_context(record, "proof_time_coverage_valid"),
        "proof_freshness_valid": _read_trusted_source_context(record, "proof_freshness_valid"),
        "proof_authority_valid": _read_trusted_source_context(record, "proof_authority_valid"),
        "proof_independence_valid": _read_trusted_source_context(record, "proof_independence_valid"),
        "proof_integrity_valid": _read_trusted_source_context(record, "proof_integrity_valid"),
        "source_payload_hash": _read_trusted_source_context(record, "source_native_payload_hash", "raw_payload_hash", "evidence_hash", "content_hash"),
        "native_key": str(native_key) if native_key is not None else None,
        "native_field_names": tuple(sorted(str(key) for key in native_fields.keys())) if isinstance(native_fields, Mapping) else (),
        "source_attributes": _source_adaptive_attributes(record, object_kind="INSTITUTIONAL_SOURCE_RECORD"),
        "scope": _read(record, "institutional_source_scope", "source_scope", "scope"),
        "environment": _read(record, "institutional_source_environment", "source_environment"),
        "observed_at": _iso(_read(record, "observed_at", "effective_at", "source_timestamp", "timestamp")),
        "source_payload_hash": _read(record, "source_native_payload_hash", "raw_payload_hash", "evidence_hash", "content_hash"),
        "mapping_status": mapping["mapping_status"],
        "mapping_reason": mapping["mapping_reason"],
        "mapping_version": mapping["mapping_version"],
        "mapping_fingerprint": mapping["mapping_fingerprint"],
        "target_semantic_type": mapping["target_semantic_type"],
        "domain_views": mapping["domain_views"],
        "claim_types": mapping["claim_types"],
        "evidence_role": mapping["evidence_role"],
        "field_projection": mapping.get("field_projection", ()),
        "field_dimensions": mapping.get("field_dimensions", ()),
        "quantity_dimension": mapping.get("quantity_dimension"),
        "currency_policy": mapping.get("currency_policy", "PRESERVE"),
    }


def project_source_native_record(
    record: Any,
    *,
    mapping_rules: Sequence[MappingRule] = (),
    allowed_target_types: Sequence[str],
    allowed_domain_views: Sequence[str],
    claim_type: str | None,
) -> dict[str, Any] | None:
    """Build a derived read-through semantic view under an exact approved map.

    This never registers or mutates evidence and never projects SOURCE_METRIC
    objects into event/lifecycle collections. A raw institutional record must
    match its exact source family/schema/native key, an approved rule, the
    current claim type, a permitted domain view, and a target type explicitly
    supported by the calling engine.
    """
    decision = resolve_mapping(record, mapping_rules, object_kind="INSTITUTIONAL_SOURCE_RECORD")
    if decision.get("mapping_status") != "APPROVED":
        return None
    current_claim_type = _token(claim_type)
    mapped_claim_types = {_token(value) for value in decision.get("claim_types", ())}
    if not current_claim_type or current_claim_type not in mapped_claim_types:
        return None
    target = _token(decision.get("target_semantic_type"))
    allowed_targets = {_token(value) for value in allowed_target_types}
    if not target or target not in allowed_targets:
        return None
    requested_views = {_token(value) for value in allowed_domain_views}
    mapped_views = {_token(value) for value in decision.get("domain_views", ())}
    if not mapped_views or not requested_views.intersection(mapped_views):
        return None
    projection = tuple(decision.get("field_projection", ()))
    if not projection:
        return None

    metadata = _read_direct(record, "metadata")
    canonical_metadata = _trusted_canonical_metadata(record)
    native_container = (
        metadata.get("institutional_source_fields")
        if isinstance(metadata, Mapping) else None
    )
    if not isinstance(native_container, Mapping) and isinstance(canonical_metadata, Mapping):
        native_container = canonical_metadata.get("institutional_source_fields")
    if not isinstance(native_container, Mapping):
        native_container = {}
    projection_metadata_containers = tuple(
        container for container in (metadata, canonical_metadata)
        if isinstance(container, Mapping)
    )
    dimensions = {
        str(field).strip(): _DIMENSION_ALIASES.get(_token(dim), _token(dim))
        for field, dim in decision.get("field_dimensions", ())
    }
    values: dict[str, Any] = {}
    source_values: dict[str, Any] = {}
    normalized_fields: list[str] = []
    missing_fields: list[str] = []
    normalization_missing_fields: list[str] = []
    currency_policy = _token(decision.get("currency_policy") or "PRESERVE")
    for target_field, source_field in projection:
        source_name = str(source_field).strip()
        direct_value = _read_direct(record, source_name)
        if direct_value is None:
            direct_value = native_container.get(source_name)
        if direct_value is None:
            for projection_metadata in projection_metadata_containers:
                for container_name in ("source_record", "record_fields"):
                    container = projection_metadata.get(container_name)
                    if isinstance(container, Mapping) and container.get(source_name) is not None:
                        direct_value = container[source_name]
                        break
                if direct_value is not None:
                    break
        if direct_value is None:
            missing_fields.append(source_name)
            continue
        source_values[source_name] = direct_value
        mapped_value = direct_value
        if (
            dimensions.get(source_name) == "MONETARY"
            and currency_policy in {"FX_NORMALIZE", "MONETARY_NORMALIZE"}
        ):
            normalized_value = _read_direct(record, f"normalized_{source_name}")
            if normalized_value is None:
                # A mapped money field must not enter a domain calculation in
                # native currency when its approved policy requires normalized
                # currency. Keep the source record inventoried and fail closed.
                normalization_missing_fields.append(source_name)
                continue
            mapped_value = normalized_value
            normalized_fields.append(str(target_field).strip())
        values[str(target_field).strip()] = mapped_value
    if not values:
        return None

    evidence_id = _read(record, "canonical_evidence_id", "evidence_id", "id")
    source_currency = _read(record, "source_metric_currency", "currency", "native_currency", "source_currency")
    normalized_currency = _read_direct(record, "normalized_currency")
    observed_at = _iso(_read(record, "observed_at", "effective_at", "source_timestamp", "timestamp"))
    source_scope = _read_trusted_source_context(record, "institutional_source_scope", "source_scope", "scope")
    environment = _read_source_environment(record)
    period_start = _iso(_read(record, "source_metric_period_start", "period_start", "effective_from", "period_start_at"))
    period_end = _iso(_read(record, "source_metric_period_end", "period_end", "effective_to", "period_end_at"))
    raw_type = _read(record, "institutional_source_record_type", "source_record_type", "record_type", "native_type")
    source_hash = _read(record, "source_native_payload_hash", "raw_payload_hash", "evidence_hash", "content_hash")
    return {
        **values,
        "id": str(evidence_id) if evidence_id is not None else None,
        "evidence_id": str(evidence_id) if evidence_id is not None else None,
        "canonical_evidence_id": str(evidence_id) if evidence_id is not None else None,
        "evidence_type": target,
        "source_evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "source_evidence_id": str(evidence_id) if evidence_id is not None else None,
        "source_native_record_type": str(raw_type) if raw_type is not None else None,
        "source_native_payload_hash": source_hash,
        "source_adapter_family": _read_trusted_source_context(record, "source_adapter_family", "dispatch_family"),
        "source_schema_version": _read_trusted_source_context(record, "source_schema_version", "institutional_source_schema_version"),
        "source_native_environment": environment,
        "source_native_scope": source_scope,
        "source_native_observed_at": observed_at,
        "source_native_period_start": period_start,
        "source_native_period_end": period_end,
        "source_native_currency": source_currency,
        "currency": normalized_currency if normalized_fields else source_currency,
        "normalized_currency": normalized_currency if normalized_fields else None,
        "source_reported_fields": source_values,
        "metadata": {
            "source_native_projection": {
                "contract_version": CONTRACT_VERSION,
                "mapping_status": "APPROVED",
                "mapping_reason": decision.get("mapping_reason"),
                "mapping_version": decision.get("mapping_version"),
                "mapping_fingerprint": decision.get("mapping_fingerprint"),
                "target_semantic_type": target,
                "domain_views": tuple(decision.get("domain_views", ())),
                "claim_types": tuple(decision.get("claim_types", ())),
                "evidence_role": decision.get("evidence_role"),
                "source_evidence_id": str(evidence_id) if evidence_id is not None else None,
                "source_native_payload_hash": source_hash,
                "mapped_fields": tuple(sorted(values)),
                "normalized_fields": tuple(sorted(normalized_fields)),
                "missing_source_fields": tuple(sorted(missing_fields)),
                "normalization_missing_fields": tuple(sorted(normalization_missing_fields)),
                "source_native_currency": source_currency,
                "normalized_currency": normalized_currency if normalized_fields else None,
                "source_native_environment": environment,
                "source_native_scope": source_scope,
                "source_native_observed_at": observed_at,
                "source_native_period_start": period_start,
                "source_native_period_end": period_end,
                "source_values_are_preserved": True,
                "projection_is_not_new_registry_evidence": True,
            }
        },
    }


def build_source_native_record_inventory(
    records: Iterable[Any], *, mapping_rules: Sequence[MappingRule] = ()
) -> dict[str, Any]:
    """Inventory institutional raw records; unmapped objects remain preserved."""
    descriptors = [describe_source_native_record(record, mapping_rules=mapping_rules) for record in records]
    states: dict[str, int] = {}
    for item in descriptors:
        state = str(item.get("mapping_status") or "UNMAPPED")
        states[state] = states.get(state, 0) + 1
    return {
        "contract_version": CONTRACT_VERSION,
        "total_records": len(descriptors),
        "mapping_status_counts": dict(sorted(states.items())),
        "source_records": descriptors,
        "policy": "PRESERVE_ALL_SOURCE_NATIVE_RECORDS; UNKNOWN_TYPES_REMAIN_UNMAPPED",
    }

def evaluate_metric_fitness(
    metric_descriptor: Mapping[str, Any],
    requirement: Mapping[str, Any] | None,
    *,
    claim_type: str | None = None,
) -> dict[str, Any]:
    """Assess fitness only; never changes eligibility, score or truth state."""
    reasons: list[str] = []
    if metric_descriptor.get("mapping_status") != "APPROVED":
        reasons.append("SOURCE_METRIC_NOT_APPROVED_MAPPED")
    if not isinstance(requirement, Mapping):
        reasons.append("NO_AUTHORITATIVE_METRIC_REQUIREMENT")
    else:
        expected_key = _token(requirement.get("metric_key") or requirement.get("source_metric_key"))
        actual_key = _token(metric_descriptor.get("native_key"))
        if expected_key and actual_key != expected_key:
            reasons.append("METRIC_KEY_MISMATCH")
        expected_dimension = _token(requirement.get("quantity_dimension") or requirement.get("dimension"))
        actual_dimension = _token(metric_descriptor.get("quantity_dimension"))
        expected_dimension = _DIMENSION_ALIASES.get(expected_dimension, expected_dimension)
        actual_dimension = _DIMENSION_ALIASES.get(actual_dimension, actual_dimension)
        if expected_dimension and expected_dimension != actual_dimension:
            reasons.append("QUANTITY_DIMENSION_MISMATCH")
        for expected_name, actual_name, reason in (
            ("unit", "source_reported_unit", "UNIT_MISMATCH"),
            ("methodology_name", "methodology_name", "METHODOLOGY_MISMATCH"),
            ("methodology_version", "methodology_version", "METHODOLOGY_VERSION_MISMATCH"),
            ("metric_definition_id", "metric_definition_id", "METRIC_DEFINITION_MISMATCH"),
            ("period_semantics", "period_semantics", "PERIOD_SEMANTICS_MISMATCH"),
            ("source_environment", "source_environment", "SOURCE_ENVIRONMENT_MISMATCH"),
            ("period_start", "period_start", "PERIOD_START_MISMATCH"),
            ("period_end", "period_end", "PERIOD_END_MISMATCH"),
            ("granularity", "granularity", "GRANULARITY_MISMATCH"),
        ):
            expected = requirement.get(expected_name)
            actual = metric_descriptor.get(actual_name)
            if expected is not None and str(expected) != str(actual):
                reasons.append(reason)
        expected_scope = requirement.get("scope")
        actual_scope = metric_descriptor.get("scope")
        if expected_scope is not None and expected_scope != actual_scope:
            reasons.append("SCOPE_MISMATCH")
        if requirement.get("requires_input_basis") and not metric_descriptor.get("input_basis"):
            reasons.append("INPUT_BASIS_MISSING")
        if requirement.get("requires_input_references") and not metric_descriptor.get("input_references"):
            reasons.append("INPUT_REFERENCES_MISSING")
        if claim_type and metric_descriptor.get("claim_types"):
            if _token(claim_type) not in {_token(value) for value in metric_descriptor.get("claim_types", ())}:
                reasons.append("CLAIM_TYPE_NOT_APPROVED_BY_MAPPING")
    return {
        "fitness_state": "COMPATIBLE" if not reasons else "NOT_ESTABLISHED",
        "eligible_for_claim": False,  # UCS remains the sole eligibility authority.
        "reasons": tuple(dict.fromkeys(reasons)),
        "contract_version": CONTRACT_VERSION,
    }


def build_source_metric_inventory(
    metrics: Iterable[Any],
    *,
    mapping_rules: Sequence[MappingRule] = (),
) -> dict[str, Any]:
    """Build auditable per-metric descriptors and a non-destructive summary."""
    descriptors = [describe_source_metric(metric, mapping_rules=mapping_rules) for metric in metrics]
    states: dict[str, int] = {}
    dimensions: dict[str, int] = {}
    for item in descriptors:
        state = str(item.get("mapping_status") or "UNMAPPED")
        dimension = str(item.get("quantity_dimension") or "UNKNOWN")
        states[state] = states.get(state, 0) + 1
        dimensions[dimension] = dimensions.get(dimension, 0) + 1
    return {
        "contract_version": CONTRACT_VERSION,
        "total_metrics": len(descriptors),
        "mapping_status_counts": dict(sorted(states.items())),
        "quantity_dimension_counts": dict(sorted(dimensions.items())),
        "source_metrics": descriptors,
        "policy": "PRESERVE_ALL_SOURCE_METRICS; DO_NOT_INFER_ELIGIBILITY_OR_TRUTH",
    }


@dataclass(frozen=True, slots=True)
class SourceNativeMappingCatalog:
    """Immutable server-owned catalog shared across TTL downstream boundaries.

    An empty catalog is the safe default. Catalog rules must be supplied by
    reviewed server configuration/code; source payloads can never populate it.
    """

    rules: tuple[MappingRule, ...] = ()
    catalog_version: str = "TTL-SOURCE-NATIVE-CATALOG-1"

    def __post_init__(self) -> None:
        if not str(self.catalog_version or "").strip():
            raise ValueError("catalog_version must be nonblank.")
        normalized = tuple(self.rules)
        if any(not isinstance(rule, MappingRule) for rule in normalized):
            raise TypeError("SourceNativeMappingCatalog only accepts MappingRule instances.")
        object.__setattr__(self, "rules", normalized)

    @property
    def fingerprint(self) -> str:
        payload = {
            "catalog_version": self.catalog_version,
            "contract_version": CONTRACT_VERSION,
            "rules": [rule.fingerprint() for rule in self.rules],
        }
        return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    @property
    def approved_rule_count(self) -> int:
        return sum(1 for rule in self.rules if rule.approved)

    def describe(self) -> dict[str, Any]:
        return {
            "contract_version": CONTRACT_VERSION,
            "catalog_version": self.catalog_version,
            "catalog_fingerprint": self.fingerprint,
            "rule_count": len(self.rules),
            "approved_rule_count": self.approved_rule_count,
            "policy": "SERVER_OWNED_EXACT_MATCH_ONLY; SOURCE_DECLARATIONS_NEVER_SELF_APPROVE",
        }


# Explicitly reviewed mappings for the named synthetic IEC test fixtures only.
# These rules are restricted by exact system ID, schema, adapter family, native key and TEST environment.
# They are not a production mapping policy and do not approve any arbitrary firm/source metric.
_SYNTHETIC_TEST_SOURCE_METRIC_RULES: tuple[MappingRule, ...] = (
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='aml_escalated_case_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='compliance_breach_open_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='filing_completion_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='regulatory_filing_on_time_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='sanctions_unresolved_alert_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE', 'IDENTITY'),
        claim_types=('COMPLIANCE', 'IDENTITY'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='screening_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='surveillance_alert_open_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='training_completion_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-compliance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='training_completion_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-compliance-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='dd_remediation_overdue_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-due-diligence-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE', 'GOVERNANCE'),
        claim_types=('DUE_DILIGENCE', 'GOVERNANCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='investment_dd_completion_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-due-diligence-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE',),
        claim_types=('DUE_DILIGENCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='open_item_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-due-diligence-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE',),
        claim_types=('DUE_DILIGENCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='operational_dd_completion_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-due-diligence-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE',),
        claim_types=('DUE_DILIGENCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='operational_dd_critical_finding_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-due-diligence-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE',),
        claim_types=('DUE_DILIGENCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='questionnaire_completion_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-due-diligence-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE',),
        claim_types=('DUE_DILIGENCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='review_completion_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-due-diligence-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE',),
        claim_types=('DUE_DILIGENCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='vendor_dd_open_issue_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-due-diligence-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE', 'INFRASTRUCTURE'),
        claim_types=('DUE_DILIGENCE', 'INFRASTRUCTURE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='cash_balance',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL',),
        claim_types=('FINANCIAL',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='fee_accrual_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL',),
        claim_types=('FINANCIAL',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='financial_audit_open_findings',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL', 'GOVERNANCE'),
        claim_types=('FINANCIAL', 'GOVERNANCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='leverage_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL', 'RISK'),
        claim_types=('FINANCIAL', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='monthly_net_flow_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL',),
        claim_types=('FINANCIAL',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='nav',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL',),
        claim_types=('FINANCIAL',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='nav_reconciliation_break_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL', 'INTEGRITY'),
        claim_types=('FINANCIAL', 'INTEGRITY'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='outstanding_payables_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL',),
        claim_types=('FINANCIAL',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-financial-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='valuation_observation_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-financial-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL',),
        claim_types=('FINANCIAL',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-governance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='approval_cycle_time',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-governance-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE',),
        claim_types=('GOVERNANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-governance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='committee_decision_latency_days',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-governance-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE',),
        claim_types=('GOVERNANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-governance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='control_owner_actions_open',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-governance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE',),
        claim_types=('GOVERNANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-governance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='delegated_authority_exception_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-governance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE', 'IDENTITY'),
        claim_types=('GOVERNANCE', 'IDENTITY'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-governance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='key_person_change_notification_lag_days',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-governance-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE', 'IDENTITY'),
        claim_types=('GOVERNANCE', 'IDENTITY'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-governance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='open_conflict_register_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-governance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE', 'INTEGRITY'),
        claim_types=('GOVERNANCE', 'INTEGRITY'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-governance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='open_exception_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-governance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE',),
        claim_types=('GOVERNANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-governance-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='policy_attestation_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-governance-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE', 'COMPLIANCE'),
        claim_types=('GOVERNANCE', 'COMPLIANCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-identity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='account_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-identity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY',),
        claim_types=('IDENTITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-identity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='active_authorized_person_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-identity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY',),
        claim_types=('IDENTITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-identity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='beneficial_owner_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-identity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY',),
        claim_types=('IDENTITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-identity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='kyc_refresh_completion_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-identity-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY',),
        claim_types=('IDENTITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-identity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='onboarding_cycle_hours',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-identity-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY', 'DUE_DILIGENCE'),
        claim_types=('IDENTITY', 'DUE_DILIGENCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-identity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='ownership_concentration_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-identity-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY',),
        claim_types=('IDENTITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-identity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='ownership_percentage',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-identity-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY',),
        claim_types=('IDENTITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-identity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='sanctions_unresolved_match_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-identity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY', 'COMPLIANCE'),
        claim_types=('IDENTITY', 'COMPLIANCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='continuity_open_issue_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='incident_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='patch_compliance_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='privileged_access_review_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='recovery_time',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='recovery_time_objective_minutes',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='security_incident_containment_minutes',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='uptime_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-infrastructure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='vendor_critical_service_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-infrastructure-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-integrity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='access_revocation_required_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-integrity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY', 'COMPLIANCE'),
        claim_types=('INTEGRITY', 'COMPLIANCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-integrity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='audit_event_exception_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-integrity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY', 'GOVERNANCE'),
        claim_types=('INTEGRITY', 'GOVERNANCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-integrity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='data_quality_pass_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-integrity-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY',),
        claim_types=('INTEGRITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-integrity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='reconciliation_break_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-integrity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY', 'FINANCIAL'),
        claim_types=('INTEGRITY', 'FINANCIAL'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-integrity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='reconciliation_break_value_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-integrity-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY', 'FINANCIAL'),
        claim_types=('INTEGRITY', 'FINANCIAL'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-integrity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='signature_validation_failure_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-integrity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY',),
        claim_types=('INTEGRITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-integrity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='unresolved_reconciliation_break_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-integrity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY', 'FINANCIAL'),
        claim_types=('INTEGRITY', 'FINANCIAL'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-integrity-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='validation_failure_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-integrity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY',),
        claim_types=('INTEGRITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='asset_class_allocation_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING', 'RISK'),
        claim_types=('TRADING', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='benchmark_tracking_error_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='gross_exposure',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='net_exposure',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='portfolio_active_holding_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('TRADING', 'RISK'),
        claim_types=('TRADING', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='portfolio_gross_exposure_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='portfolio_liquidation_days_95pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='portfolio_net_exposure_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_drawdown',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING', 'RISK'),
        claim_types=('TRADING', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_return',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-portfolio-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='strategy_allocation_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-portfolio-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING', 'RISK'),
        claim_types=('TRADING', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-reputation-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='active_regulatory_action_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-reputation-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION', 'COMPLIANCE'),
        claim_types=('REPUTATION', 'COMPLIANCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-reputation-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='adverse_media_open_review_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-reputation-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION',),
        claim_types=('REPUTATION',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-reputation-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='investor_complaint_unresolved_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-reputation-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION',),
        claim_types=('REPUTATION',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-reputation-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='litigation_update_lag_days',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-reputation-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION',),
        claim_types=('REPUTATION',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-reputation-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='open_case_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-reputation-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION',),
        claim_types=('REPUTATION',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-reputation-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='public_disclosure_correction_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-reputation-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION', 'TRANSPARENCY'),
        claim_types=('REPUTATION', 'TRANSPARENCY'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-reputation-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='reference_check_score',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-reputation-api',
        quantity_dimension='SCORE',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION',),
        claim_types=('REPUTATION',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-reputation-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='resolved_case_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-reputation-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION',),
        claim_types=('REPUTATION',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='collateral_haircut_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='counterparty_net_exposure_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='factor_exposure_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='gross_exposure',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='liquidity_liquidation_days',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='liquidity_stress_loss_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='net_exposure',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='risk_limit_utilization_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='risk_model_open_findings',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'GOVERNANCE'),
        claim_types=('RISK', 'GOVERNANCE'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_stress_loss',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_var',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='stress_loss',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='top_five_concentration_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='var_99_1d',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='average_slippage_bps',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='benchmark_return_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='borrow_fee_usd',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('TRADING', 'FINANCIAL'),
        claim_types=('TRADING', 'FINANCIAL'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='execution_benchmark_hit_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_drawdown',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING', 'RISK'),
        claim_types=('TRADING', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_return',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_win_rate',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='strategy_gross_return_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-trading-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='strategy_net_return_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-transparency-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='disclosure_completeness_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-transparency-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY',),
        claim_types=('TRANSPARENCY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-transparency-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='holdings_disclosure_coverage_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-transparency-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY',),
        claim_types=('TRANSPARENCY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-transparency-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='investor_reporting_timeliness_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-transparency-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY',),
        claim_types=('TRANSPARENCY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-transparency-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='methodology_version_age_days',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-transparency-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY',),
        claim_types=('TRANSPARENCY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-transparency-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='publication_latency',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-transparency-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY',),
        claim_types=('TRANSPARENCY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-transparency-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='report_correction_latency_hours',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-transparency-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY', 'INTEGRITY'),
        claim_types=('TRANSPARENCY', 'INTEGRITY'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-transparency-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='report_schedule_completion_pct',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-transparency-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY',),
        claim_types=('TRANSPARENCY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='mcc-transparency-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='valuation_exception_disclosure_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='meridian-crown-transparency-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY', 'FINANCIAL'),
        claim_types=('TRANSPARENCY', 'FINANCIAL'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='compliance-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='filing_completion_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-compliance-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='compliance-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='screening_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-compliance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='compliance-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='training_completion_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-compliance-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('COMPLIANCE',),
        claim_types=('COMPLIANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='open_item_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-due-diligence-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE',),
        claim_types=('DUE_DILIGENCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='due-diligence-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='review_completion_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-due-diligence-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('DUE_DILIGENCE',),
        claim_types=('DUE_DILIGENCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='financial-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='cash_balance',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-financial-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL',),
        claim_types=('FINANCIAL',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='financial-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='leverage_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-financial-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL', 'RISK'),
        claim_types=('FINANCIAL', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='financial-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='nav',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-financial-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('FINANCIAL',),
        claim_types=('FINANCIAL',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='governance-controls-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='approval_cycle_time',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-governance-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE',),
        claim_types=('GOVERNANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='governance-controls-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='open_exception_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-governance-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('GOVERNANCE',),
        claim_types=('GOVERNANCE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='identity-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='account_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-identity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY',),
        claim_types=('IDENTITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='identity-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='ownership_percentage',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-identity-api',
        quantity_dimension='PERCENT',
        allowed_environments=('TEST',),
        domain_views=('IDENTITY',),
        claim_types=('IDENTITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='infrastructure-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='incident_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-infrastructure-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='infrastructure-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='recovery_time',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-infrastructure-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='infrastructure-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='uptime_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-infrastructure-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('INFRASTRUCTURE',),
        claim_types=('INFRASTRUCTURE',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='integrity-controls-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='reconciliation_break_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-integrity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY', 'FINANCIAL'),
        claim_types=('INTEGRITY', 'FINANCIAL'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='integrity-controls-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='validation_failure_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-integrity-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('INTEGRITY',),
        claim_types=('INTEGRITY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='portfolio-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='gross_exposure',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-portfolio-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='portfolio-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='net_exposure',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-portfolio-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='portfolio-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_drawdown',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-portfolio-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING', 'RISK'),
        claim_types=('TRADING', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='portfolio-source-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_return',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-portfolio-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='reputation-cases-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='open_case_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-reputation-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION',),
        claim_types=('REPUTATION',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='reputation-cases-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='resolved_case_count',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-reputation-api',
        quantity_dimension='COUNT',
        allowed_environments=('TEST',),
        domain_views=('REPUTATION',),
        claim_types=('REPUTATION',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='trading-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_drawdown',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING', 'RISK'),
        claim_types=('TRADING', 'RISK'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='trading-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_return',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='trading-operations-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_reported_win_rate',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-trading-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRADING',),
        claim_types=('TRADING',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='transparency-disclosure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='disclosure_completeness_ratio',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-transparency-api',
        quantity_dimension='RATIO',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY',),
        claim_types=('TRANSPARENCY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='transparency-disclosure-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='publication_latency',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-lab-transparency-api',
        quantity_dimension='DURATION',
        allowed_environments=('TEST',),
        domain_views=('TRANSPARENCY',),
        claim_types=('TRANSPARENCY',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='sample-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='gross_exposure',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-wave16-sample-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='sample-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='net_exposure',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-wave16-sample-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK', 'TRADING'),
        claim_types=('RISK', 'TRADING'),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='sample-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_stress_loss',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-wave16-sample-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='sample-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='source_var',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-wave16-sample-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='sample-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='stress_loss',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-wave16-sample-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
    MappingRule(
        source_adapter_family='INSTITUTIONAL_SOURCE_ADAPTER',
        source_schema_version='sample-risk-v1',
        native_object_kind='SOURCE_METRIC',
        native_key='var_99_1d',
        target_semantic_type='SOURCE_METRIC',
        mapping_version='TTL_SYNTHETIC_TEST_SOURCE_METRICS_V1',
        approved=True,
        source_system_id='ttl-iec-wave16-sample-risk-api',
        quantity_dimension='MONETARY',
        allowed_environments=('TEST',),
        domain_views=('RISK',),
        claim_types=('RISK',),
        evidence_role='SUPPORTING',
    ),
)



# Exact source-native raw-record mappings for the named synthetic IEC TEST fixtures.
# These cover only source/schema/native-key combinations that already match an explicit
# canonical institutional supporting-evidence requirement. They are never production rules,
# never required-evidence rules, and cannot fill missing historical environment attribution.
_SYNTHETIC_TEST_SOURCE_RECORD_IDENTITIES: tuple[tuple[str, str, str, str], ...] = (
    ('meridian-crown-compliance-api', 'mcc-compliance-v1', 'CONTROL_TEST', 'COMPLIANCE'),
    ('meridian-crown-compliance-api', 'mcc-compliance-v1', 'FILING_RECEIPT', 'COMPLIANCE'),
    ('meridian-crown-compliance-api', 'mcc-compliance-v1', 'LICENSE_RECORD', 'COMPLIANCE'),
    ('meridian-crown-compliance-api', 'mcc-compliance-v1', 'REGULATORY_NOTICE', 'COMPLIANCE'),
    ('ttl-iec-lab-compliance-api', 'compliance-operations-v1', 'CONTROL_TEST', 'COMPLIANCE'),
    ('ttl-iec-lab-compliance-api', 'compliance-operations-v1', 'FILING_RECEIPT', 'COMPLIANCE'),
    ('ttl-iec-lab-compliance-api', 'compliance-operations-v1', 'LICENSE_RECORD', 'COMPLIANCE'),
    ('ttl-iec-lab-compliance-api', 'compliance-operations-v1', 'REGULATORY_NOTICE', 'COMPLIANCE'),
    ('meridian-crown-due-diligence-api', 'mcc-due-diligence-v1', 'DILIGENCE_OPEN_ITEM', 'DUE_DILIGENCE'),
    ('meridian-crown-due-diligence-api', 'mcc-due-diligence-v1', 'QUESTIONNAIRE_RESPONSE', 'DUE_DILIGENCE'),
    ('meridian-crown-due-diligence-api', 'mcc-due-diligence-v1', 'SUPPORTING_DOCUMENT', 'DUE_DILIGENCE'),
    ('ttl-iec-lab-due-diligence-api', 'due-diligence-v1', 'DILIGENCE_OPEN_ITEM', 'DUE_DILIGENCE'),
    ('ttl-iec-lab-due-diligence-api', 'due-diligence-v1', 'QUESTIONNAIRE_RESPONSE', 'DUE_DILIGENCE'),
    ('ttl-iec-lab-due-diligence-api', 'due-diligence-v1', 'SUPPORTING_DOCUMENT', 'DUE_DILIGENCE'),
    ('meridian-crown-financial-api', 'mcc-financial-v1', 'BANK_STATEMENT', 'FINANCIAL'),
    ('meridian-crown-financial-api', 'mcc-financial-v1', 'CUSTODY_HOLDING', 'FINANCIAL'),
    ('meridian-crown-financial-api', 'mcc-financial-v1', 'FINANCIAL_STATEMENT', 'FINANCIAL'),
    ('meridian-crown-financial-api', 'mcc-financial-v1', 'LEDGER_ENTRY', 'FINANCIAL'),
    ('ttl-iec-lab-financial-api', 'financial-operations-v1', 'BANK_STATEMENT', 'FINANCIAL'),
    ('ttl-iec-lab-financial-api', 'financial-operations-v1', 'CUSTODY_HOLDING', 'FINANCIAL'),
    ('ttl-iec-lab-financial-api', 'financial-operations-v1', 'FINANCIAL_STATEMENT', 'FINANCIAL'),
    ('ttl-iec-lab-financial-api', 'financial-operations-v1', 'LEDGER_ENTRY', 'FINANCIAL'),
    ('meridian-crown-governance-api', 'mcc-governance-v1', 'REMEDIATION_RECORD', 'GOVERNANCE'),
    ('ttl-iec-lab-governance-api', 'governance-controls-v1', 'REMEDIATION_RECORD', 'GOVERNANCE'),
    ('meridian-crown-identity-api', 'mcc-identity-v1', 'ACCOUNT_IDENTITY', 'IDENTITY'),
    ('meridian-crown-identity-api', 'mcc-identity-v1', 'LEGAL_ENTITY', 'IDENTITY'),
    ('meridian-crown-identity-api', 'mcc-identity-v1', 'OWNERSHIP_RECORD', 'IDENTITY'),
    ('ttl-iec-lab-identity-api', 'identity-source-v1', 'ACCOUNT_IDENTITY', 'IDENTITY'),
    ('ttl-iec-lab-identity-api', 'identity-source-v1', 'LEGAL_ENTITY', 'IDENTITY'),
    ('ttl-iec-lab-identity-api', 'identity-source-v1', 'OWNERSHIP_RECORD', 'IDENTITY'),
    ('meridian-crown-infrastructure-api', 'mcc-infrastructure-v1', 'INCIDENT_RECORD', 'INFRASTRUCTURE'),
    ('meridian-crown-infrastructure-api', 'mcc-infrastructure-v1', 'RECOVERY_TEST', 'INFRASTRUCTURE'),
    ('meridian-crown-infrastructure-api', 'mcc-infrastructure-v1', 'SYSTEM_ASSET', 'INFRASTRUCTURE'),
    ('ttl-iec-lab-infrastructure-api', 'infrastructure-source-v1', 'INCIDENT_RECORD', 'INFRASTRUCTURE'),
    ('ttl-iec-lab-infrastructure-api', 'infrastructure-source-v1', 'RECOVERY_TEST', 'INFRASTRUCTURE'),
    ('ttl-iec-lab-infrastructure-api', 'infrastructure-source-v1', 'SYSTEM_ASSET', 'INFRASTRUCTURE'),
    ('meridian-crown-integrity-api', 'mcc-integrity-v1', 'CONTENT_HASH', 'INTEGRITY'),
    ('meridian-crown-integrity-api', 'mcc-integrity-v1', 'CORRECTION_EVENT', 'INTEGRITY'),
    ('meridian-crown-integrity-api', 'mcc-integrity-v1', 'DIGITAL_SIGNATURE', 'INTEGRITY'),
    ('meridian-crown-integrity-api', 'mcc-integrity-v1', 'RECONCILIATION_ITEM', 'INTEGRITY'),
    ('ttl-iec-lab-integrity-api', 'integrity-controls-v1', 'CONTENT_HASH', 'INTEGRITY'),
    ('ttl-iec-lab-integrity-api', 'integrity-controls-v1', 'CORRECTION_EVENT', 'INTEGRITY'),
    ('ttl-iec-lab-integrity-api', 'integrity-controls-v1', 'DIGITAL_SIGNATURE', 'INTEGRITY'),
    ('ttl-iec-lab-integrity-api', 'integrity-controls-v1', 'RECONCILIATION_ITEM', 'INTEGRITY'),
    ('meridian-crown-reputation-api', 'mcc-reputation-v1', 'DISPUTE_RESOLUTION', 'REPUTATION'),
    ('meridian-crown-reputation-api', 'mcc-reputation-v1', 'LITIGATION_DOCKET', 'REPUTATION'),
    ('meridian-crown-reputation-api', 'mcc-reputation-v1', 'PUBLIC_CASE', 'REPUTATION'),
    ('meridian-crown-reputation-api', 'mcc-reputation-v1', 'REGULATORY_FINDING', 'REPUTATION'),
    ('ttl-iec-lab-reputation-api', 'reputation-cases-v1', 'DISPUTE_RESOLUTION', 'REPUTATION'),
    ('ttl-iec-lab-reputation-api', 'reputation-cases-v1', 'LITIGATION_DOCKET', 'REPUTATION'),
    ('ttl-iec-lab-reputation-api', 'reputation-cases-v1', 'PUBLIC_CASE', 'REPUTATION'),
    ('ttl-iec-lab-reputation-api', 'reputation-cases-v1', 'REGULATORY_FINDING', 'REPUTATION'),
    ('meridian-crown-portfolio-api', 'mcc-portfolio-v1', 'RISK_POSITION', 'RISK'),
    ('meridian-crown-portfolio-api', 'mcc-portfolio-v1', 'RISK_SNAPSHOT', 'RISK'),
    ('meridian-crown-risk-api', 'mcc-risk-v1', 'RISK_LIMIT', 'RISK'),
    ('meridian-crown-risk-api', 'mcc-risk-v1', 'RISK_LIMIT_BREACH', 'RISK'),
    ('meridian-crown-risk-api', 'mcc-risk-v1', 'RISK_POSITION', 'RISK'),
    ('meridian-crown-risk-api', 'mcc-risk-v1', 'RISK_SNAPSHOT', 'RISK'),
    ('meridian-crown-risk-api', 'mcc-risk-v1', 'STRESS_TEST', 'RISK'),
    ('ttl-iec-lab-portfolio-api', 'portfolio-source-v1', 'RISK_POSITION', 'RISK'),
    ('ttl-iec-lab-portfolio-api', 'portfolio-source-v1', 'RISK_SNAPSHOT', 'RISK'),
    ('ttl-iec-wave16-sample-risk-api', 'sample-risk-v1', 'RISK_SNAPSHOT', 'RISK'),
    ('meridian-crown-portfolio-api', 'mcc-portfolio-v1', 'POSITION', 'TRADING'),
    ('meridian-crown-portfolio-api', 'mcc-portfolio-v1', 'TRADE', 'TRADING'),
    ('ttl-iec-lab-portfolio-api', 'portfolio-source-v1', 'POSITION', 'TRADING'),
    ('ttl-iec-lab-portfolio-api', 'portfolio-source-v1', 'TRADE', 'TRADING'),
    ('ttl-iec-lab-trading-api', 'trading-operations-v1', 'EXECUTION', 'TRADING'),
    ('ttl-iec-lab-trading-api', 'trading-operations-v1', 'ORDER', 'TRADING'),
    ('ttl-iec-lab-trading-api', 'trading-operations-v1', 'POSITION', 'TRADING'),
    ('ttl-iec-lab-trading-api', 'trading-operations-v1', 'TRADE', 'TRADING'),
    ('ttl-iec-lab-transparency-api', 'transparency-disclosure-v1', 'DISCLOSURE_DOCUMENT', 'TRANSPARENCY'),
    ('ttl-iec-lab-transparency-api', 'transparency-disclosure-v1', 'PUBLICATION_EVENT', 'TRANSPARENCY'),
    ('ttl-iec-lab-transparency-api', 'transparency-disclosure-v1', 'VERSION_RECORD', 'TRANSPARENCY'),
)


def _synthetic_test_source_record_rule(
    source_system_id: str, schema_version: str, native_key: str, claim_type: str,
) -> MappingRule:
    return MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version=schema_version,
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key=native_key,
        target_semantic_type=native_key,
        mapping_version="TTL_SYNTHETIC_TEST_SOURCE_RECORDS_V1",
        approved=True,
        source_system_id=source_system_id,
        allowed_environments=("TEST",),
        domain_views=(claim_type,),
        claim_types=(claim_type,),
        evidence_role="SUPPORTING",
        currency_policy="PRESERVE",
    )


_SYNTHETIC_TEST_SOURCE_RECORD_RULES: tuple[MappingRule, ...] = tuple(
    _synthetic_test_source_record_rule(*identity)
    for identity in _SYNTHETIC_TEST_SOURCE_RECORD_IDENTITIES
)


DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG = SourceNativeMappingCatalog(
    rules=(*_SYNTHETIC_TEST_SOURCE_METRIC_RULES, *_SYNTHETIC_TEST_SOURCE_RECORD_RULES),
    catalog_version="TTL-SOURCE-NATIVE-CATALOG-SYNTHETIC-TEST-V2",
)
