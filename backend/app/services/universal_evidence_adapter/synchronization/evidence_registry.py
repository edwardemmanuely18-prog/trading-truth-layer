from __future__ import annotations

"""
Institutional Evidence Registry

The Evidence Registry is responsible for assigning and maintaining the
institutional identity of every evidence synchronized into TTL.

Responsibilities
----------------
- Register canonical evidence
- Preserve provider identity
- Preserve canonical identity
- Maintain evidence lifecycle
- Expose lookup operations
- Export registry metrics

The registry does NOT:

- Deduplicate evidence
- Verify evidence
- Canonicalize evidence
- Publish evidence

Those responsibilities belong to other synchronization components.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    RawEvidence,
)


# ============================================================================
# Evidence Lifecycle
# ============================================================================

class EvidenceLifecycle(str, Enum):
    REGISTERED = "REGISTERED"
    CANONICALIZED = "CANONICALIZED"
    VERIFIED = "VERIFIED"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


# ============================================================================
# Provider Identity
# ============================================================================

@dataclass(slots=True)
class ProviderIdentity:
    """
    Original broker/provider identity.
    """

    provider_name: str
    provider_platform: str

    broker_server: str | None = None

    broker_account_id: str | None = None
    broker_account_name: str | None = None

    account_state: str | None = None      # LIVE / DEMO
    account_currency: str | None = None

    original_ticket_id: str | None = None
    original_deal_id: str | None = None
    original_order_id: str | None = None
    original_position_id: str | None = None
    original_execution_id: str | None = None


# ============================================================================
# Registry Record
# ============================================================================

@dataclass(slots=True)
class EvidenceRegistryRecord:

    canonical_evidence_id: str

    provider: ProviderIdentity

    workspace_id: int | None

    provider_id: str | None

    evidence_hash: str

    evidence_type: str

    evidence_version: int = 1

    lifecycle: EvidenceLifecycle = EvidenceLifecycle.REGISTERED

    synchronization_batch: str | None = None

    synchronization_session: str | None = None

    registered_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    metadata: dict[str, Any] = field(default_factory=dict)


# ============================================================================
# Registry Metrics
# ============================================================================

@dataclass(slots=True)
class RegistryMetrics:

    total_registered: int = 0

    active_records: int = 0

    archived_records: int = 0


# ============================================================================
# Evidence Registry
# ============================================================================

class EvidenceRegistry:
    """
    Institutional evidence registry.
    """

    def __init__(self) -> None:

        self._records: dict[str, EvidenceRegistryRecord] = {}

        # Content hashes are integrity fingerprints, not tenant-global record
        # identities. Scope the runtime index by workspace so identical source
        # payloads can be independently represented in separate workspaces.
        self._provider_hash_index: dict[tuple[int | None, str], str] = {}

        self._metrics = RegistryMetrics()

    # ----------------------------------------------------------------------

    @property
    def metrics(self) -> RegistryMetrics:
        return self._metrics

    # ----------------------------------------------------------------------

    def register(
        self,
        *,
        provider: ProviderIdentity,
        evidence_hash: str,
        evidence_type: str,
        workspace_id: int | None = None,
        provider_id: str | None = None,
        synchronization_batch: str | None = None,
        synchronization_session: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> EvidenceRegistryRecord:
        """
        Register new evidence.
        """

        canonical_id = f"CE-{uuid4().hex.upper()}"

        record = EvidenceRegistryRecord(
            canonical_evidence_id=canonical_id,
            provider=provider,
            workspace_id=workspace_id,
            provider_id=provider_id,
            evidence_hash=evidence_hash,
            evidence_type=evidence_type,
            synchronization_batch=synchronization_batch,
            synchronization_session=synchronization_session,
            metadata=metadata or {},
        )

        self._records[canonical_id] = record

        self._provider_hash_index[(workspace_id, evidence_hash)] = canonical_id

        self._metrics.total_registered += 1
        self._metrics.active_records += 1

        return record

    # ----------------------------------------------------------------------

    def get(
        self,
        canonical_evidence_id: str,
    ) -> EvidenceRegistryRecord | None:

        return self._records.get(canonical_evidence_id)

    # ----------------------------------------------------------------------

    def get_by_hash(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> EvidenceRegistryRecord | None:

        if workspace_id is not None:
            canonical_id = self._provider_hash_index.get((workspace_id, evidence_hash))
            return self.get(canonical_id) if canonical_id is not None else None

        # Compatibility lookup is intentionally ambiguous-safe. If the same
        # content exists in multiple workspaces, there is no safe global answer.
        matching_ids = [
            canonical_id
            for (record_workspace, record_hash), canonical_id in self._provider_hash_index.items()
            if record_hash == evidence_hash
        ]
        if len(matching_ids) != 1:
            return None
        canonical_id = matching_ids[0]

        if canonical_id is None:
            return None

        return self.get(canonical_id)

    # ----------------------------------------------------------------------

    def exists(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> bool:

        if workspace_id is not None:
            return (workspace_id, evidence_hash) in self._provider_hash_index
        return sum(1 for (_workspace_id, record_hash) in self._provider_hash_index if record_hash == evidence_hash) == 1

    # ----------------------------------------------------------------------

    def update_lifecycle(
        self,
        canonical_evidence_id: str,
        lifecycle: EvidenceLifecycle,
    ) -> None:

        record = self.get(canonical_evidence_id)

        if record is None:
            raise KeyError(
                f"Evidence '{canonical_evidence_id}' does not exist."
            )

        record.lifecycle = lifecycle

    # ----------------------------------------------------------------------

    def archive(
        self,
        canonical_evidence_id: str,
    ) -> None:

        record = self.get(canonical_evidence_id)

        if record is None:
            raise KeyError(
                f"Evidence '{canonical_evidence_id}' does not exist."
            )

        record.lifecycle = EvidenceLifecycle.ARCHIVED

        self._metrics.archived_records += 1
        self._metrics.active_records -= 1

    # ----------------------------------------------------------------------

    def records(self) -> list[EvidenceRegistryRecord]:

        return list(self._records.values())

    # ----------------------------------------------------------------------

    def statistics(self) -> dict[str, Any]:

        return {
            "registered": self._metrics.total_registered,
            "active": self._metrics.active_records,
            "archived": self._metrics.archived_records,
        }

    # ----------------------------------------------------------------------

    def validate(self) -> list[str]:
        """
        Validate registry consistency.
        """

        issues: list[str] = []

        if self._metrics.active_records < 0:
            issues.append(
                "Active record count cannot be negative."
            )

        if self._metrics.archived_records < 0:
            issues.append(
                "Archived record count cannot be negative."
            )

        if self._metrics.total_registered < (
            self._metrics.active_records +
            self._metrics.archived_records
        ):
            issues.append(
                "Registry metrics are inconsistent."
            )

        return issues

    @staticmethod
    def _provider_reference_from_evidence(
        evidence: RawEvidence,
    ) -> str | None:
        """Resolve the strongest provider-native reference for a registry row."""
        ids = evidence.provider_ids
        kind = (
            evidence.evidence_type.value
            if hasattr(evidence.evidence_type, "value")
            else str(evidence.evidence_type)
        ).strip().upper()
        metadata = evidence.custom_fields or {}
        raw_payload = evidence.raw_payload or {}

        provider_reference = (
            metadata.get("provider_reference")
            or metadata.get("native_identifier")
            or metadata.get("provider_id")
        )

        # Authentication evidence can carry its provider-native identity in
        # the Gateway payload even when a legacy transport field was omitted.
        # Resolve it here as a final registry-boundary fallback. This does not
        # synthesize an identifier; it only reuses provider-supplied fields.
        authentication_reference = None
        if kind == "AUTHENTICATION":
            authentication_reference = (
                metadata.get("authentication_id")
                or metadata.get("provider_reference")
                or metadata.get("native_identifier")
            )

            if authentication_reference is None and isinstance(raw_payload, dict):
                payload_identity = raw_payload.get("identity")
                if isinstance(payload_identity, dict):
                    authentication_reference = (
                        payload_identity.get("authentication_id")
                        or payload_identity.get("provider_reference")
                        or payload_identity.get("native_identifier")
                    )

                if authentication_reference is None:
                    authentication_reference = (
                        raw_payload.get("authentication_id")
                        or raw_payload.get("provider_reference")
                        or raw_payload.get("native_identifier")
                    )

        candidates: dict[str, tuple[Any, ...]] = {
            # Gateway-specific evidence categories do not always populate
            # desktop-style provider identifiers. The transport-level
            # provider_reference is therefore the strongest identity for
            # every category and is attempted first.
            "GATEWAY": (
                provider_reference,
                metadata.get("gateway_id"),
                ids.external_id,
            ),
            "SESSION": (
                provider_reference,
                metadata.get("session_id"),
                ids.external_id,
            ),
            "AUTHENTICATION": (
                provider_reference,
                authentication_reference,
                metadata.get("authentication_id"),
                ids.external_id,
            ),
            "ENDPOINT": (
                provider_reference,
                metadata.get("endpoint_id"),
                ids.external_id,
            ),
            "CONNECTION": (
                provider_reference,
                metadata.get("provider_connection_id"),
                metadata.get("connection_id"),
                ids.external_id,
            ),
            "ACCOUNT": (
                provider_reference,
                ids.external_id,
                metadata.get("gateway_account_id"),
                metadata.get("account_id"),
                evidence.broker_account_id,
            ),
            "INSTRUMENT": (
                provider_reference,
                metadata.get("instrument_id"),
                metadata.get("security_id"),
                ids.external_id,
            ),
            "MARKET_DATA": (
                provider_reference,
                metadata.get("market_data_id"),
                ids.external_id,
            ),
            "QUOTE": (
                provider_reference,
                metadata.get("quote_id"),
                ids.external_id,
            ),
            "ORDER": (
                provider_reference,
                ids.order_id,
                ids.ticket_id,
                metadata.get("broker_order_id"),
            ),
            "EXECUTION": (
                provider_reference,
                ids.execution_id,
                ids.order_id,
                ids.deal_id,
            ),
            "DEAL": (
                provider_reference,
                ids.deal_id,
                ids.execution_id,
                ids.order_id,
            ),
            "POSITION": (
                provider_reference,
                ids.position_id,
                ids.trade_id,
            ),
            "TRADE": (
                provider_reference,
                ids.trade_id,
                ids.order_id,
                ids.execution_id,
                ids.deal_id,
            ),
        }

        for value in candidates.get(kind, ()):
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text

        fallback = metadata.get("provider_reference")
        if fallback is not None and str(fallback).strip():
            return str(fallback).strip()
        return None

    @staticmethod
    def _normalize_source_engine(value: Any) -> str | None:
        """
        Normalize the TTL acquisition/source-engine classification.

        Provider Reporting Engine is a first-class acquisition engine alongside
        Desktop Trading, Gateway and Financial. Source-engine metadata is
        intentionally distinct from ``provider_platform`` (for example ``mt5``).
        Unknown values remain unresolved instead of being guessed.
        """
        if value is None:
            return None

        normalized = str(getattr(value, "value", value)).strip().lower()
        if not normalized:
            return None

        # Reporting synchronization methods are intentionally allowed to carry
        # the acquisition method as a suffix, e.g.
        # ``provider_reporting:AUTHENTICATED_ACCOUNT_RUNTIME``. The engine
        # identity remains the canonical prefix.
        prefix = normalized.split(":", 1)[0].strip()

        aliases = {
            "desktop": "DESKTOP_TRADING_ENGINE",
            "desktop_sync": "DESKTOP_TRADING_ENGINE",
            "desktop_trading": "DESKTOP_TRADING_ENGINE",
            "desktop_trading_engine": "DESKTOP_TRADING_ENGINE",
            "desktop-engine": "DESKTOP_TRADING_ENGINE",
            "gateway": "GATEWAY_ENGINE",
            "gateway_sync": "GATEWAY_ENGINE",
            "gateway_engine": "GATEWAY_ENGINE",
            "financial": "FINANCIAL_ENGINE",
            "financial_sync": "FINANCIAL_ENGINE",
            "financial_engine": "FINANCIAL_ENGINE",
            "provider_reporting": "PROVIDER_REPORTING_ENGINE",
            "provider_reporting_engine": "PROVIDER_REPORTING_ENGINE",
            "provider-reporting": "PROVIDER_REPORTING_ENGINE",
            "provider-reporting-engine": "PROVIDER_REPORTING_ENGINE",
            "provider reporting": "PROVIDER_REPORTING_ENGINE",
            "provider reporting engine": "PROVIDER_REPORTING_ENGINE",
            "reporting": "PROVIDER_REPORTING_ENGINE",
        }

        canonical = aliases.get(normalized) or aliases.get(prefix)
        if canonical is not None:
            return canonical

        upper = normalized.upper()
        if upper in {
            "DESKTOP_TRADING_ENGINE",
            "GATEWAY_ENGINE",
            "FINANCIAL_ENGINE",
            "PROVIDER_REPORTING_ENGINE",
            "IEAN_EXTERNAL_ACQUISITION",
        }:
            return upper

        return None

    @staticmethod
    def _build_registration_metadata(evidence: RawEvidence) -> dict[str, Any]:
        """
        Preserve canonical provenance and source timing available on RawEvidence.

        Explicit acquisition-engine metadata wins over the synchronization-method
        fallback. This is important for Provider Reporting, where the
        synchronization method also carries the specific acquisition method.
        """
        from app.services.universal_evidence_adapter.domain.transport.artifact_lineage import (
            PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY,
            validate_provider_reporting_artifact_lineage,
        )

        metadata: dict[str, Any] = {}
        transport_metadata = getattr(evidence, "metadata", None)
        synchronization = getattr(transport_metadata, "synchronization", None)
        synchronization_method = getattr(synchronization, "synchronization_method", None)

        additional_metadata = getattr(transport_metadata, "additional_metadata", None)
        additional_metadata = additional_metadata if isinstance(additional_metadata, dict) else {}
        custom_fields = getattr(evidence, "custom_fields", None)
        custom_fields = custom_fields if isinstance(custom_fields, dict) else {}
        raw_payload = getattr(evidence, "raw_payload", None)
        raw_payload = raw_payload if isinstance(raw_payload, dict) else {}

        provider_lineage = additional_metadata.get(PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY)
        if provider_lineage is None:
            provider_lineage = custom_fields.get(PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY)
        if provider_lineage is not None:
            evidence_workspace_id = getattr(
                getattr(getattr(evidence, "metadata", None), "workspace", None),
                "workspace_id",
                None,
            )
            metadata[PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY] = (
                validate_provider_reporting_artifact_lineage(
                    provider_lineage,
                    workspace_id=evidence_workspace_id,
                )
            )

        source_engine = (
            EvidenceRegistry._normalize_source_engine(
                additional_metadata.get("source_engine")
                or additional_metadata.get("acquisition_engine")
                or additional_metadata.get("engine")
            )
            or EvidenceRegistry._normalize_source_engine(
                custom_fields.get("source_engine")
                or custom_fields.get("acquisition_engine")
                or custom_fields.get("engine")
            )
            or EvidenceRegistry._normalize_source_engine(
                raw_payload.get("source_engine")
                or raw_payload.get("acquisition_engine")
                or raw_payload.get("engine")
            )
            or EvidenceRegistry._normalize_source_engine(
                synchronization_method
            )
        )

        if source_engine is not None:
            metadata["source_engine"] = source_engine

        provider_reference = EvidenceRegistry._provider_reference_from_evidence(
            evidence
        )
        if provider_reference is not None:
            metadata["provider_reference"] = provider_reference
            metadata["native_identifier"] = provider_reference

        # Preserve environment as an explicit operational dimension.
        # ``account_state`` remains the compatibility field for older registry
        # consumers, but the environment value is now persisted independently.
        custom = getattr(evidence, "custom_fields", None) or {}
        environment = custom.get("environment")
        if environment is None:
            environment = getattr(
                getattr(evidence, "metadata", None),
                "account",
                None,
            )
            environment = getattr(
                environment,
                "account_state",
                None,
            )
        if environment is not None and str(environment).strip():
            metadata["environment"] = str(environment).strip().lower()

        account_currency = getattr(
            getattr(evidence, "metadata", None),
            "account",
            None,
        )
        account_currency = getattr(
            account_currency,
            "account_currency",
            None,
        )
        if account_currency is not None and str(account_currency).strip():
            metadata["account_currency"] = str(account_currency).strip()

        # Preserve governed IEAN acquisition context at the canonical Registry
        # boundary. These fields describe provenance/scope and do not become
        # a second IEAN evidence store.
        iean_keys = (
            "acquisition_type",
            "iean_submission_id",
            "iean_request_id",
            "iean_invitation_id",
            "iean_session_id",
            "participant_id",
            "participant_type",
            "participant_display_name",
            "participant_organization",
            "participant_identity_assurance_level",
            "claim_id",
            "claim_version",
            "semantic_evidence_class",
            "iean_scope",
            "iean_purpose",
            "iean_instructions",
            "iean_period_start",
            "iean_period_end",
            "iean_submitted_at",
        )
        for key in iean_keys:
            value = additional_metadata.get(key)
            if value is None:
                value = custom_fields.get(key)
            if value is not None:
                metadata[key] = value

        # Institutional source identity and typed object semantics are projected
        # into the existing Registry index metadata. This is not a second store,
        # and the adapter family is deliberately not written as source_engine.
        institutional_keys = (
            "acquisition_type", "evidence_kind", "dispatch_family",
            "source_adapter_family", "institutional_profile_id", "source_node_id",
            "acquisition_request_id", "acquisition_correlation_id", "acquisition_purpose",
            "psc_id", "provider_source_context_id",
            "institutional_source_connection_id", "institutional_source_system_id",
            "institutional_source_system_name", "institutional_source_record_id",
            "institutional_source_record_type", "institutional_source_schema_version",
            # This source-owned environment is distinct from the generic
            # account/provider `environment` compatibility field below. Keep
            # the canonical value, original label and classifier version as
            # first-class Registry provenance for governed claim mapping.
            "institutional_source_environment",
            "institutional_source_environment_label",
            "institutional_source_environment_classification_version",
            # These bounded metadata surfaces let UCS evaluate native scope and
            # record fields without having to flatten arbitrary source payload keys.
            # The full original payload remains preserved in canonical_payload.
            "institutional_source_scope", "institutional_source_fields",
            "source_system_label", "source_native_observed_at", "source_native_effective_at",
            "source_metric_key", "source_metric_id", "source_metric_producer",
            "source_metric_producer_version", "source_metric_value", "source_metric_unit", "source_metric_currency",
            "source_metric_granularity", "source_metric_precision", "source_metric_provenance_ref",
            "source_metric_period_start", "source_metric_period_end",
            "source_metric_reported_at", "source_metric_methodology_name",
            "source_metric_methodology_version", "source_metric_input_basis",
            "source_metric_input_evidence_refs", "source_metric_source_input_refs",
            "source_metric_limitations", "claim_ref", "claim_version",
            "requirement_profile_ref", "requirement_profile_version",
            "requirement_id", "evidence_role", "mapping_contract_version",
            "mapping_state", "source_schema_version", "source_native_payload_hash",
            # Common UEA point-in-time observation provenance applies across
            # every provider adapter, not only provider-specific integrations.
            "source_observation_basis", "observation_capture_version",
        )
        for key in institutional_keys:
            value = additional_metadata.get(key)
            if value is None:
                value = custom_fields.get(key)
            if value is not None:
                metadata[key] = value

        # Evidence origin is a semantic contract, not an implicit synonym for
        # acquisition. Producers may explicitly declare the origin they are
        # asking the Registry to preserve. This is required for IEAN Reputation
        # evidence because its canonical downstream claim contract classifies
        # REVIEW / REFERENCE / COUNTERPARTY_RECORD / EXTERNAL_VALIDATION as
        # REGISTRY_DERIVED.
        valid_origins = {
            "ACQUISITION",
            "REGISTRY_DERIVED",
            "SUBSYSTEM_DERIVED",
            "CROSS_PILLAR",
        }
        explicit_origin = (
            additional_metadata.get("origin")
            or additional_metadata.get("evidence_origin")
            or custom_fields.get("origin")
            or custom_fields.get("evidence_origin")
            or raw_payload.get("origin")
            or raw_payload.get("evidence_origin")
        )
        if explicit_origin is not None:
            normalized_origin = str(
                getattr(explicit_origin, "value", explicit_origin)
            ).strip().upper()
        else:
            normalized_origin = "ACQUISITION"

        if normalized_origin not in valid_origins:
            normalized_origin = "ACQUISITION"

        metadata["origin"] = normalized_origin
        metadata["evidence_origin"] = normalized_origin

        if synchronization_method is not None:
            metadata["synchronization_method"] = str(
                getattr(synchronization_method, "value", synchronization_method)
            )
        for field_name in (
            "synchronization_id",
            "synchronization_batch",
            "synchronization_session",
        ):
            value = getattr(synchronization, field_name, None)
            if value is not None:
                metadata[field_name] = value

        timing = getattr(evidence, "timing", None)
        for field_name in (
            "created_at",
            "opened_at",
            "executed_at",
            "modified_at",
            "closed_at",
            "observed_at",
            "synchronized_at",
        ):
            value = getattr(timing, field_name, None)
            if value is not None:
                metadata[field_name] = value

        event_timestamp = (
            metadata.get("observed_at")
            or metadata.get("executed_at")
            or metadata.get("opened_at")
            or metadata.get("created_at")
            or metadata.get("closed_at")
        )
        if event_timestamp is not None:
            metadata["timestamp"] = event_timestamp

        return metadata

    def register_evidence(
        self,
        evidence: RawEvidence,
    ) -> EvidenceRegistryRecord:
        """
        Register RawEvidence using its transport metadata.
        """

        evidence_hash = evidence.evidence_hash

        if evidence_hash is None:
            raise ValueError(
                "RawEvidence does not contain an evidence hash."
            )

        return self.register(
            provider=ProviderIdentity(
                provider_name=evidence.provider_name,
                provider_platform=evidence.provider_platform,
                broker_server=evidence.metadata.provider.broker_server,
                broker_account_id=evidence.broker_account_id,
                broker_account_name=evidence.metadata.account.broker_account_name,
                account_state=evidence.account_state,
                account_currency=evidence.metadata.account.account_currency,
                original_ticket_id=evidence.provider_ids.ticket_id,
                original_deal_id=evidence.provider_ids.deal_id,
                original_order_id=evidence.provider_ids.order_id,
                original_position_id=evidence.provider_ids.position_id,
                original_execution_id=evidence.provider_ids.execution_id,
            ),
            evidence_hash=evidence_hash,
            evidence_type=(
                (
                    evidence.evidence_type.value
                    if hasattr(evidence.evidence_type, "value")
                    else str(evidence.evidence_type)
                )
                .strip()
                .upper()
            ),
            workspace_id=evidence.metadata.workspace.workspace_id,
            provider_id=(
                self._provider_reference_from_evidence(evidence)
                or (
                    (
                        evidence.custom_fields or {}
                    ).get("authentication_id")
                    if (
                        (
                            evidence.evidence_type.value
                            if hasattr(evidence.evidence_type, "value")
                            else str(evidence.evidence_type)
                        ).strip().upper()
                        == "AUTHENTICATION"
                    )
                    else None
                )
                or evidence.metadata.workspace.provider_id
            ),
            synchronization_batch=evidence.metadata.synchronization.synchronization_batch,
            synchronization_session=evidence.metadata.synchronization.synchronization_session,
            metadata=self._build_registration_metadata(evidence),
        )

    # ----------------------------------------------------------------------

    def process(
        self,
        evidence: RawEvidence,
    ) -> EvidenceRegistryRecord:
        """
        Pipeline entry point.

        Register evidence inside the institutional registry.
        """

        return self.register_evidence(evidence)
        