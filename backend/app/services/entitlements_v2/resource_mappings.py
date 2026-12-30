"""Exact resource-mapping validation for entitlement enforcement.

Batch 2.4.3.8 adds strict, target-specific checks for Administration. Batch
2.4.3.7 adds the staged PTL mapping contracts. These are code-side expected
resource targets only; the commercial catalogue remains reserved until the
PTL product matrix is approved and a separate catalogue release is authorized.
The evaluator requires an exact, validated database mapping before any enabled
commercial decision can pass.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from .contracts import EntitlementIntegrityError


ADMINISTRATION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.administration.members.manage": (
        "operation", "feature.administration.members.manage"
    ),
    "feature.administration.roles.configure": (
        "operation", "feature.administration.roles.configure"
    ),
    "feature.administration.workspace.manage": (
        "operation", "workspace.billing_account.additional_workspace.create"
    ),
}


ADMINISTRATION_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.administration.page.members.access": (
        "subdomain", "administration:members"
    ),
    "feature.administration.page.roles_permissions.access": (
        "subdomain", "administration:roles_permissions"
    ),
    "feature.administration.page.billings.access": (
        "subdomain", "administration:billings"
    ),
    "feature.administration.page.settings.access": (
        "subdomain", "administration:settings"
    ),
    "feature.administration.roles.standard_profiles": (
        "operation", "feature.administration.roles.standard_profiles"
    ),
    "feature.administration.members.invite": (
        "operation", "feature.administration.members.invite"
    ),
    "feature.administration.iean.access": (
        "operation", "iean.external_participants"
    ),
}


# PTL D05 expected targets. These are source-side contract identifiers only;
# they do not create or validate catalogue/resource mappings in the database.
# The live database must independently contain an exact `validated` mapping
# for each key before an enabled commercial decision can pass.
PTL_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.public_trust.page.fund_institution_strategy_profile.access": (
        "subdomain", "public_trust_layer:fund_institution_strategy_profile"
    ),
    "feature.public_trust.page.public_claims_verification_records.access": (
        "subdomain", "public_trust_layer:public_claims_verification_records"
    ),
    "feature.public_trust.page.evidence_transparency_provenance.access": (
        "subdomain", "public_trust_layer:evidence_transparency_provenance"
    ),
    "feature.public_trust.page.trust_intelligence_disclosure.access": (
        "subdomain", "public_trust_layer:trust_intelligence_disclosure"
    ),
    "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access": (
        "subdomain", "public_trust_layer:institutional_reports_certificates_evidence_packages"
    ),
    "feature.public_trust.page.publication_sharing_disclosure_governance.access": (
        "subdomain", "public_trust_layer:publication_sharing_disclosure_governance"
    ),
    "feature.public_trust.profile.publish": (
        "operation", "public_trust_layer:profile.publish"
    ),
    "feature.public_trust.claims.publish": (
        "operation", "public_trust_layer:claims.publish"
    ),
    "feature.public_trust.provenance.read": (
        "operation", "public_trust_layer:provenance.read"
    ),
    "feature.public_trust.trust_disclosure.read": (
        "operation", "public_trust_layer:trust_disclosure.read"
    ),
    "feature.public_trust.institutional_reports.publish": (
        "operation", "public_trust_layer:institutional_reports.publish"
    ),
    "feature.public_trust.disclosure.manage": (
        "operation", "public_trust_layer:disclosure.manage"
    ),
    "feature.public_trust.account_subject.manage": (
        "operation", "public_trust_layer:account_subject.manage"
    ),
}


# B2-07 inbound API-client request meter. This is an expected code-side
# resource target only; it does not create a catalogue definition, validated
# resource mapping, workspace quota grant, subscription, or usage record.
# A separate commercial catalogue/release approval is required before the
# live database mapping and entitlement grant may be created.
API_REQUEST_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "quota.api_requests.monthly": (
        "operation", "api_client.external_api.accepted_request"
    ),
}


# Batch 2.4.4-D4B IEAN external-request dispatch meter. This is an expected
# resource target only; it does not create or validate a database mapping.
IEAN_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "quota.iean.external_requests.monthly": (
        "operation", "iean_evidence_requests.first_provider_accepted_dispatch"
    ),
}


# Generic outbound provider dispatch is billed separately from IEAN participant
# requests and inbound API-client requests.
PROVIDER_DISPATCH_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "quota.external_requests.monthly": (
        "operation", "provider_dispatch.external_request"
    ),
}


# Storage is the product-wide, workspace-scoped retained-content byte gauge.
# It includes Evidence Registry payloads, canonical UCS claims, immutable claim
# revisions, non-duplicated legacy snapshots, legacy ClaimSchema content,
# governance/dispute narratives and the existing retained files.
# Read projections, operational logs, templates/presets, indexes and relation
# bloat are excluded. The existing entitlement/resource identity is unchanged.
STORAGE_BYTES_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "quota.storage.bytes": (
        "operation", "ttl_artifact_integrity_records_v2.retained_workspace_bytes"
    ),
}

# Batch 1 feature mappings. These targets identify the exact protected code
# operations; the database catalogue must separately be validated before the
# optional mapped-entitlement dependencies permit an enabled-plan operation.
BATCH1_FEATURE_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.dashboard.analytics.core": (
        "operation", "dashboard.v2.institutional_overview.read"
    ),
    "feature.dashboard.analytics.advanced": (
        "operation", "dashboard.v2.claims_verification_oversight.read"
    ),
    "feature.evidence.acquisition.standard_connectors": (
        "operation", "provider_connections.standard_connector.create"
    ),
    "feature.iec.external_requests": (
        "operation", "iec.external_provider.request.dispatch"
    ),
    "feature.iec.multi_institution": (
        "operation", "iec.institutional_profile.register.additional"
    ),
    "feature.iec.provider_connectors": (
        "operation", "iec.provider_connector.attach"
    ),
    "feature.iec.standard_submission": (
        "operation", "iec.general_acquisition.submit"
    ),
}

# TI-06's public page is explicitly named "Material Change & Trust Events".
# Trust Events is a separately-priced capability on that canonical subdomain,
# not an invented second TI page or a synonym for every TI event API.
BATCH1_FEATURE_SUBDOMAIN_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.trust_intelligence.page.trust_events.access": (
        "subdomain", "trust_intelligence:material_change"
    ),
}

# These mapping targets are retired rather than pointing to unrelated controls.
# Custom adapters are disabled on every plan and require real customer-defined
# adapter implementations. Market Environment connector writes mutate a single
# platform-global record, so a tenant plan must not authorize that platform
# operation; reopen only after a genuinely workspace-scoped configuration path exists.
BATCH1_RETIRED_FEATURE_MAPPING_DISPOSITIONS: dict[str, str] = {
    "feature.evidence.acquisition.custom_adapters": (
        "RETIRE_UNTIL_CUSTOM_ACQUISITION_ADAPTERS_ARE_IMPLEMENTED"
    ),
    "feature.iec.custom_adapters": (
        "RETIRE_UNTIL_IEC_CUSTOM_ADAPTERS_ARE_IMPLEMENTED"
    ),
    "feature.market_environment.connectors.manage": (
        "RETIRE_UNTIL_WORKSPACE_SCOPED_CONNECTOR_MANAGEMENT_EXISTS"
    ),
}


# IEC capacity adapters are tied to durable lifecycle-aware records. A database
# mapping must independently be marked `validated` before reserve/projection use.
IEC_CAPACITY_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "quota.iec.active_grants": (
        "operation", "iec_authorization_grants.effective_read_only_grant_count"
    ),
    "quota.iec.institutions": (
        "operation", "iec_institutional_profiles.registered_institution_count"
    ),
    "quota.iec.internal_systems": (
        "operation", "iec_institutional_system_connections.registered_system_count"
    ),
    "quota.iec.provider_sources": (
        "operation", "iec_source_nodes.registered_provider_source_node_count"
    ),
}


# Exact page/domain/subdomain map keys used by Entitlements V2 page gates.
# These map a commercial feature to the canonical V2 navigation resource; they
# do not replace actor authorization or the route's own operational guards.
PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    # Dashboard is a workspace domain. Its route-level page gate covers the
    # dashboard root and all nested dashboard surfaces without replacing the
    # Authorization V2 domain/read permission.
    "feature.dashboard.access": ("domain", "dashboard"),
    "feature.claim_operations.access": ("domain", "claim_operations"),
    "feature.claim_operations.page.claim_builder.access": ("subdomain", "claim_operations:claim_builder"),
    "feature.claim_operations.page.claim_library.access": ("subdomain", "claim_operations:claim_library"),
    "feature.claim_operations.page.evidence_review.access": ("subdomain", "claim_operations:evidence_review"),
    "feature.claim_operations.page.overview.access": ("subdomain", "claim_operations:overview"),
    "feature.claim_operations.page.schema_registry.access": ("subdomain", "claim_operations:schema_registry"),
    "feature.claim_operations.page.templates.access": ("subdomain", "claim_operations:templates"),
    "feature.evidence.acquisition.access": ("subdomain", "evidence_acquisition:overview"),
    "feature.evidence.acquisition.adapter_registry.read": ("subdomain", "evidence_acquisition:adapter_registry"),
    "feature.evidence.acquisition.diagnostics.read": ("subdomain", "evidence_acquisition:diagnostics"),
    "feature.evidence.acquisition.institutional_connectivity.access": ("subdomain", "evidence_acquisition:institutional_connectivity"),
    "feature.evidence.acquisition.provider_connections.access": ("subdomain", "evidence_acquisition:provider_connections"),
    "feature.evidence.acquisition.sources.read": ("subdomain", "evidence_acquisition:sources"),
    "feature.evidence.registry.core": ("domain", "evidence_registry"),
    "feature.evidence.registry.page.account_records.access": ("subdomain", "evidence_registry:account_records"),
    "feature.evidence.registry.page.audit_integrity.access": ("subdomain", "evidence_registry:audit_integrity"),
    "feature.evidence.registry.page.document_records.access": ("subdomain", "evidence_registry:document_records"),
    "feature.evidence.registry.page.evidence_explorer.access": ("subdomain", "evidence_registry:evidence_explorer"),
    "feature.evidence.registry.page.evidence_package.access": ("subdomain", "evidence_registry:evidence_package"),
    "feature.evidence.registry.page.system_records.access": ("subdomain", "evidence_registry:system_records"),
    "feature.evidence.registry.page.trading_records.access": ("subdomain", "evidence_registry:trading_records"),
    "feature.iis.access": ("subdomain", "investigation_centre:case_portfolio"),
    "feature.iis.page.activity_scope.access": ("subdomain", "investigation_centre:activity_scope"),
    "feature.iis.page.case_portfolio.access": ("subdomain", "investigation_centre:case_portfolio"),
    "feature.iis.page.evidence_coordination.access": ("subdomain", "investigation_centre:evidence_coordination"),
    "feature.iis.page.findings_conclusion.access": ("subdomain", "investigation_centre:findings_conclusion"),
    "feature.iis.page.governance_access.access": ("subdomain", "investigation_centre:governance_access"),
    "feature.iis.page.investigative_analysis.access": ("subdomain", "investigation_centre:investigative_analysis"),
    "feature.iis.page.overview.access": ("subdomain", "investigation_centre:overview"),
    "feature.iis.page.recommendation.access": ("subdomain", "investigation_centre:recommendation"),
    "feature.iis.page.temporal_reconstruction.access": ("subdomain", "investigation_centre:temporal_reconstruction"),
    "feature.market_environment.access": ("subdomain", "market_environment:overview"),
    "feature.market_environment.page.acquisition.access": ("subdomain", "market_environment:acquisition"),
    "feature.market_environment.page.analytics.access": ("subdomain", "market_environment:analytics"),
    "feature.market_environment.page.audit_events.access": ("subdomain", "market_environment:audit_events"),
    "feature.market_environment.page.claim_context.access": ("subdomain", "market_environment:claim_context"),
    "feature.market_environment.page.connectors.access": ("subdomain", "market_environment:connectors"),
    "feature.market_environment.page.datasets.access": ("subdomain", "market_environment:datasets"),
    "feature.market_environment.page.dimension_states.access": ("subdomain", "market_environment:dimension_states"),
    "feature.market_environment.page.observation.access": ("subdomain", "market_environment:observation"),
    "feature.market_environment.page.overview.access": ("subdomain", "market_environment:overview"),
    "feature.market_environment.page.releases.access": ("subdomain", "market_environment:releases"),
    "feature.market_environment.page.series.access": ("subdomain", "market_environment:series"),
    "feature.market_environment.page.sources.access": ("subdomain", "market_environment:sources"),
    "feature.trust_intelligence.core": ("subdomain", "trust_intelligence:overview"),
    # Fine-grained Trust Intelligence page gates. These targets are the
    # canonical catalogue subdomains, not route slugs or client-supplied IDs.
    "feature.trust_intelligence.page.overview.access": (
        "subdomain", "trust_intelligence:overview"
    ),
    "feature.trust_intelligence.page.composition_readiness.access": (
        "subdomain", "trust_intelligence:composition_readiness"
    ),
    "feature.trust_intelligence.page.cross_pillar_state.access": (
        "subdomain", "trust_intelligence:cross_pillar_state"
    ),
    "feature.trust_intelligence.page.decision_context.access": (
        "subdomain", "trust_intelligence:decision_context"
    ),
    "feature.trust_intelligence.page.institutional_trust_state.access": (
        "subdomain", "trust_intelligence:institutional_trust_state"
    ),
    "feature.trust_intelligence.page.material_change.access": (
        "subdomain", "trust_intelligence:material_change"
    ),
    "feature.trust_intelligence.page.revalidation.access": (
        "subdomain", "trust_intelligence:revalidation"
    ),
    "feature.trust_intelligence.page.stability_trend.access": (
        "subdomain", "trust_intelligence:stability_trend"
    ),
}

# Acquisition engine gates use engine resources, not self-referential operation
# rows. The adapter guard additionally requires a validated adapter mapping.
ACQUISITION_ENGINE_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.evidence.acquisition.engine.desktop_trading": ("engine", "desktop_trading"),
    "feature.evidence.acquisition.engine.gateway": ("engine", "gateway"),
    "feature.evidence.acquisition.engine.financial": ("engine", "financial"),
    "feature.evidence.acquisition.engine.reporting": ("engine", "reporting"),
    "feature.evidence.acquisition.engine.iec": ("engine", "iec"),
}

# IEC control-plane operations with explicit workspace-scoped route gates.
IEC_CONTROL_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.iec.institution.register": ("operation", "iec.institutional_profile.create"),
    "feature.iec.source_topology.manage": ("operation", "iec.source_node.attach"),
    "feature.iec.relationships.manage": ("operation", "iec.source_relationship.manage"),
    "feature.iec.authorization_grants.manage": ("operation", "iec.authorization_grant.manage"),
    "feature.iec.internal_systems.register": ("operation", "iec.institutional_system.register"),
    "feature.iec.audit.read": ("operation", "iec.audit.events.read"),
}


# Acquisition operations with explicit mounted HTTP route contracts.
ACQUISITION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.evidence.acquisition.file_import": (
        "operation", "imports.upload"
    ),
}
# Manual Provider Reporting acquisition uses a dedicated upload connector.
ACQUISITION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS["feature.evidence.acquisition.manual"] = (
    "operation", "provider_reporting.synchronize.manual_upload"
)


# Trust Intelligence page/API gates use one overview subdomain and separate
# operation targets. The API page-decision endpoint is a projection; actor
# intelligence.read remains mandatory on the protected routes.
TRUST_INTELLIGENCE_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.trust_intelligence.core": ("subdomain", "trust_intelligence:overview"),
    "feature.trust_intelligence.advanced": ("operation", "feature.trust_intelligence.advanced"),
    "feature.trust_intelligence.market_context": ("operation", "feature.trust_intelligence.market_context"),
    "feature.trust_intelligence.custom_analysis": ("operation", "feature.trust_intelligence.custom_analysis"),
}


# Exact backend operation targets for currently implemented V2 services.
# Each target is paired with a route/service guard; this registry is consulted
# by the generic optional-entitlement dependencies as well as explicit gates.
CLAIM_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    key: ("operation", key)
    for key in (
        "feature.claims.create",
        "feature.claims.edit",
        "feature.claims.lock",
        "feature.claims.materialize",
        "feature.claims.publish",
        "feature.claims.review.team",
        "feature.claims.review.workflow",
        "feature.claims.verification.submit",
        *(f"feature.claims.pillar.{slug}" for slug in (
            "compliance", "due_diligence", "financial", "governance",
            "identity", "infrastructure", "integrity", "reputation",
            "risk", "trading", "transparency", "trust_intelligence",
        )),
    )
}
# Advanced schema entitlement is specifically the immutable clone/version
# operation, not ordinary draft creation or schema reading.
CLAIM_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS["feature.claims.schema.advanced"] = (
    "operation", "claim_schemas.version.clone"
)

INVESTIGATION_CENTER_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.iis.access": ("subdomain", "investigation_centre:case_portfolio"),
    "feature.iis.case.advanced_analysis": ("operation", "feature.iis.case.advanced_analysis"),
    "feature.iis.case.create": ("operation", "feature.iis.case.create"),
    "feature.iis.case.review": ("operation", "feature.iis.case.review"),
    "feature.iis.institutional_governance": ("operation", "feature.iis.institutional_governance"),
}

MARKET_ENVIRONMENT_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    key: ("operation", key)
    for key in (
        "feature.market_environment.live_data.read",
        "feature.market_environment.sample_data.read",
        "feature.market_environment.analytics.core",
        "feature.market_environment.analytics.advanced",
        "feature.market_environment.claim_context.read",
    )
}

# Source-backed operation guards already present on Provider Connections and
# Evidence Registry routes/services.
PROVIDER_CONNECTIONS_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.evidence.acquisition.provider_connections.manage": (
        "operation", "feature.evidence.acquisition.provider_connections.manage"
    ),
}
EVIDENCE_REGISTRY_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "feature.evidence.registry.lineage.advanced": (
        "operation", "feature.evidence.registry.lineage.advanced"
    ),
    "feature.evidence.registry.export.audit": (
        "operation", "claim_schemas.evidence_bundle.download"
    ),
}

# All active quota definitions with exact, source-backed adapters. These
# resources are the authoritative mapping crosswalk for quota projections and
# UI usage disclosure; they do not themselves grant a quota.
QUOTA_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    "quota.accounts": ("operation", "broker_accounts.active_canonical_trading_accounts"),
    "quota.api_requests.monthly": ("operation", "api_client.external_api.accepted_request"),
    "quota.claims.monthly": ("operation", "ucs_claim_snapshots.successful_materialization"),
    "quota.external_requests.monthly": ("operation", "provider_dispatch.external_request"),
    "quota.iean.external_requests.monthly": ("operation", "iean_evidence_requests.first_provider_accepted_dispatch"),
    "quota.iec.active_grants": ("operation", "iec_authorization_grants.effective_read_only_grant_count"),
    "quota.iec.institutions": ("operation", "iec_institutional_profiles.registered_institution_count"),
    "quota.iec.internal_systems": ("operation", "iec_institutional_system_connections.registered_system_count"),
    "quota.iec.provider_sources": ("operation", "iec_source_nodes.registered_provider_source_node_count"),
    "quota.investigations.active": ("operation", "ttl_investigation_cases_v2.active_case_count"),
    "quota.provider_connections": ("provider", "provider_connections"),
    "quota.records.monthly": ("operation", "v2_evidence_registry.newly_inserted_canonical_record"),
    "quota.seats": ("operation", "workspace_memberships.active_membership_count"),
    "quota.storage.bytes": ("operation", "ttl_artifact_integrity_records_v2.retained_workspace_bytes"),
    "quota.workspaces": ("operation", "ttl_entitlements_v22_count_account_workspaces"),
}


# Canonical lookup consumed by the shared optional-entitlement dependencies.
# It intentionally includes only source-backed, exact code-side contracts.
KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS: dict[str, tuple[str, str]] = {
    **ADMINISTRATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    **ADMINISTRATION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    **PTL_ENTITLEMENT_RESOURCE_MAPPINGS,
    **PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS,
    **ACQUISITION_ENGINE_ENTITLEMENT_RESOURCE_MAPPINGS,
    **IEC_CONTROL_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    **ACQUISITION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    **TRUST_INTELLIGENCE_ENTITLEMENT_RESOURCE_MAPPINGS,
    **CLAIM_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    **INVESTIGATION_CENTER_ENTITLEMENT_RESOURCE_MAPPINGS,
    **MARKET_ENVIRONMENT_ENTITLEMENT_RESOURCE_MAPPINGS,
    **PROVIDER_CONNECTIONS_ENTITLEMENT_RESOURCE_MAPPINGS,
    **EVIDENCE_REGISTRY_ENTITLEMENT_RESOURCE_MAPPINGS,
    **BATCH1_FEATURE_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    **BATCH1_FEATURE_SUBDOMAIN_ENTITLEMENT_RESOURCE_MAPPINGS,
    **QUOTA_ENTITLEMENT_RESOURCE_MAPPINGS,
}


_EXACT_VALIDATED_MAPPING_SQL = text(
    """
    SELECT count(*)
    FROM public.ttl_entitlement_definitions_v2 d
    JOIN public.ttl_entitlement_resource_mappings_v2 rm
      ON rm.entitlement_id = d.entitlement_id
    WHERE d.entitlement_key = :entitlement_key
      AND rm.resource_type = :resource_type
      AND rm.resource_key = :resource_key
      AND rm.mapping_status = 'validated'
    """
)


def require_validated_resource_mapping(
    db: Session,
    *,
    entitlement_key: str,
    resource_type: str,
    resource_key: str,
) -> None:
    """Fail closed unless exactly the declared target mapping is validated.

    A different validated mapping for the same entitlement is not sufficient.
    The catalogue's unique key should prevent duplicates, but count == 1 also
    makes unexpected catalogue drift explicit.
    """
    normalized = {
        "entitlement_key": str(entitlement_key or "").strip().lower(),
        "resource_type": str(resource_type or "").strip().lower(),
        "resource_key": str(resource_key or "").strip().lower(),
    }
    if not all(normalized.values()):
        raise ValueError("entitlement_key, resource_type and resource_key are required")

    count = db.execute(_EXACT_VALIDATED_MAPPING_SQL, normalized).scalar()
    if int(count or 0) != 1:
        raise EntitlementIntegrityError(
            "resource_mapping_not_exactly_validated:"
            f"{normalized['entitlement_key']}:{normalized['resource_type']}:{normalized['resource_key']}"
        )


__all__ = [
    "ADMINISTRATION_ENTITLEMENT_RESOURCE_MAPPINGS",
    "ADMINISTRATION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS",
    "PTL_ENTITLEMENT_RESOURCE_MAPPINGS",
    "IEAN_ENTITLEMENT_RESOURCE_MAPPINGS",
    "PROVIDER_DISPATCH_ENTITLEMENT_RESOURCE_MAPPINGS",
    "API_REQUEST_ENTITLEMENT_RESOURCE_MAPPINGS",
    "STORAGE_BYTES_ENTITLEMENT_RESOURCE_MAPPINGS",
    "IEC_CAPACITY_ENTITLEMENT_RESOURCE_MAPPINGS",
    "BATCH1_FEATURE_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS",
    "BATCH1_FEATURE_SUBDOMAIN_ENTITLEMENT_RESOURCE_MAPPINGS",
    "BATCH1_RETIRED_FEATURE_MAPPING_DISPOSITIONS",
    "PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS",
    "ACQUISITION_ENGINE_ENTITLEMENT_RESOURCE_MAPPINGS",
    "IEC_CONTROL_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS",
    "ACQUISITION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS",
    "TRUST_INTELLIGENCE_ENTITLEMENT_RESOURCE_MAPPINGS",
    "CLAIM_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS",
    "INVESTIGATION_CENTER_ENTITLEMENT_RESOURCE_MAPPINGS",
    "MARKET_ENVIRONMENT_ENTITLEMENT_RESOURCE_MAPPINGS",
    "PROVIDER_CONNECTIONS_ENTITLEMENT_RESOURCE_MAPPINGS",
    "EVIDENCE_REGISTRY_ENTITLEMENT_RESOURCE_MAPPINGS",
    "QUOTA_ENTITLEMENT_RESOURCE_MAPPINGS",
    "KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS",
    "require_validated_resource_mapping",
]
