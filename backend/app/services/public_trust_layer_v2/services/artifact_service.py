from __future__ import annotations

from app.services.public_trust_layer_v2.commercial_entitlements import (
    PTL_REPORTS_PUBLISH_KEY,
    ptl_features_required,
)

from .artifact_errors import (
    PTLArtifactConflict,
    PTLArtifactNotFound,
    PTLArtifactSourceUnavailable,
    PTLArtifactValidationError,
)

import ctypes
import gc
import hashlib
import io
import logging
import json
import os
import re
import zipfile
from time import perf_counter
from datetime import date, datetime, timezone
from functools import wraps
from pathlib import Path
from threading import Lock
from typing import Any, Mapping
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rls_context import attach_verified_workspace_rls_context
from app.models.audit_event import AuditEvent
from app.models.public_trust_layer_v2 import (
    PTLArtifactV2,
    PTLPublicationSnapshotV2,
    PTLPublicationV2,
    PTLPublicationDisclosureSnapshotV2,
    PTLPublicationApprovalV2,
    PTLSubjectRelationshipV2,
    PTLSubjectV2,
)
from app.schemas.ptl_artifacts_v2 import PTLArtifactCreate
from app.services.claim_operations_v2 import ClaimOperationsService
from app.services.public_trust_layer_v2.services.public_claims_service import (
    PTLClaimSourceUnavailable,
    _locate_public_verification_records,
    _project_public_claim,
    _snapshot_public_claim_projections,
    get_public_claim_cei_detail,
)
from app.services.public_trust_layer_v2.services.investigation_disclosure_handoff_service import (
    PTLIISHandoffIntegrityNotEstablished,
    PTLIISHandoffNotFound,
    PTLIISHandoffSourceUnavailable,
    get_ptl_iis_disclosure_handoff,
)
from app.services.reporting_v2.contracts.report_blocks import (
    BulletListBlock,
    CalloutBlock,
    ParagraphBlock,
    TableBlock,
    SemanticCodeValue,
)
from app.services.reporting_v2.contracts.report_document import ReportDocument
from app.services.reporting_v2.layouts import LAYOUTS
from app.services.reporting_v2.contracts.report_metadata import ReportMetadata, ReportAudience, ReportClassification
from app.services.reporting_v2.contracts.report_sections import ReportSection
from app.services.public_trust_layer_v2.services.claim_analytical_report_modules import (
    build_claim_analytical_sections,
)
from app.services.reporting_v2.contracts.source_lineage import SourceLineage, SourceReference, MethodReference
from app.services.reporting_v2.renderers.pdf_renderer import PDFRenderer, PDFRendererRuntimeError
from app.services.reporting_v2.renderers.reportlab_allocator_renderer import ReportLabPTLPDFRenderer
from app.services.reporting_v2.presentation import format_semantic_label, format_timestamp
from app.services.reporting_v2.renderers.service import ReportRenderService
from app.services.reporting_v2.storage.artifact_storage import LocalArtifactStorage
from app.services.workspace_settings_v2.public_trust_preferences import require_workspace_public_trust_preference
from app.services.artifact_integrity_v2.public_verification import (
    _public_verification_enabled,
    ensure_public_artifact_verification,
)
from app.services.artifact_integrity_v2.verification import ArtifactIntegrityVerificationError, verify_registered_artifact
from app.services.artifact_integrity_v2.ptl_integration import (
    PTLArtifactIntegrityError,
    build_ptl_registration_request,
    is_shared_ptl_pointer,
    read_ptl_artifact_bytes,
    register_and_store_ptl_artifact,
    resolve_ptl_runtime_for_registration,
)
from app.services.public_trust_layer_v2.services.evidence_transparency_service import (
    PTLEvidenceNotFound,
    PTLEvidenceSourceUnavailable,
    get_public_claim_evidence_transparency,
)
from app.services.public_trust_layer_v2.services.trust_intelligence_disclosure_service import (
    PTLTrustIntelligenceNotFound,
    PTLTrustIntelligenceSourceUnavailable,
    get_public_claim_trust_intelligence_disclosure,
)
from app.services.public_trust_layer_v2.domain.snapshot import canonical_snapshot_sha256
from app.services.public_trust_layer_v2.services.historical_profile_intelligence_service import (
    PTLHistoricalIntelligenceNotFound,
    PTLHistoricalIntelligenceSourceUnavailable,
    get_public_claim_historical_profile_intelligence,
)


_logger = logging.getLogger(__name__)



def _classify_ptl_artifact_integrity_error(exc: IntegrityError) -> PTLArtifactConflict | None:
    """Map only known PTL reference/version uniqueness collisions to HTTP 409."""
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    diagnostics = getattr(original, "diag", None)
    constraint_name = getattr(diagnostics, "constraint_name", None)

    if sqlstate == "23505" and constraint_name == "pk_ttl_ptl_artifacts_v2":
        return PTLArtifactConflict(
            "The artifact version was created concurrently. Refresh the artifact register and retry with the latest version."
        )
    if sqlstate == "23505" and constraint_name == "uq_ttl_ptl_artifact_integrity_record_v2":
        return PTLArtifactConflict(
            "This immutable AIV2 registration is already linked to a PTL artifact record."
        )
    return None



def _use_native_ptl_pdf_renderer(artifact_type: str) -> bool:
    """Use the browser-free native renderer for PTL PDFs on memory-constrained Render."""
    return (
        str(artifact_type).strip().upper() in {
            "VERIFICATION_CERTIFICATE",
            "ALLOCATOR_DUE_DILIGENCE_REPORT",
            "INSTITUTIONAL_CLAIM_REPORT",
            "INVESTIGATION_REPORT_PROJECTION",
        }
        and os.getenv("RENDER", "").strip().lower() == "true"
    )


def _use_native_allocator_pdf_renderer(artifact_type: str) -> bool:
    """Preserve the allocator-only selector contract for existing callers."""
    return (
        str(artifact_type).strip().upper() == "ALLOCATOR_DUE_DILIGENCE_REPORT"
        and os.getenv("RENDER", "").strip().lower() == "true"
    )


_PTL_PDF_ARTIFACT_TYPES = frozenset({
    "VERIFICATION_CERTIFICATE",
    "ALLOCATOR_DUE_DILIGENCE_REPORT",
    "INSTITUTIONAL_CLAIM_REPORT",
    "INVESTIGATION_REPORT_PROJECTION",
})
_PTL_PDF_ARTIFACT_GENERATION_LOCK = Lock()


def _serialize_pdf_artifact_generation(function):
    """Keep memory-intensive Chromium renders single-flight in this API process.

    Render's current service allocation is memory-constrained. Concurrent report
    builds would otherwise assemble several large claim projections before each
    reaches Chromium, multiplying the peak resident set. The lock is acquired
    before source assembly and released on every return/error path.
    """
    @wraps(function)
    def wrapped(*args, **kwargs):
        payload = kwargs.get("payload")
        if payload is None and len(args) > 4:
            payload = args[4]
        artifact_type = str(getattr(payload, "artifact_type", "") or "").strip().upper()
        if artifact_type not in _PTL_PDF_ARTIFACT_TYPES:
            return function(*args, **kwargs)

        if not _PTL_PDF_ARTIFACT_GENERATION_LOCK.acquire(blocking=False):
            raise PTLArtifactSourceUnavailable(
                "Another internal PDF artifact is currently being generated. "
                "Retry after that preview completes."
            )
        try:
            return function(*args, **kwargs)
        finally:
            _PTL_PDF_ARTIFACT_GENERATION_LOCK.release()

    return wrapped


def _process_rss_kib() -> int | None:
    """Read this Linux process's current resident set without an added dependency."""
    try:
        with open("/proc/self/status", "r", encoding="ascii") as status_file:
            for line in status_file:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def _trim_released_process_heap() -> bool:
    """Return free glibc heap pages to the OS when supported by the runtime."""
    try:
        libc = ctypes.CDLL("libc.so.6")
        malloc_trim = libc.malloc_trim
        malloc_trim.argtypes = [ctypes.c_size_t]
        malloc_trim.restype = ctypes.c_int
        return bool(malloc_trim(0))
    except (AttributeError, OSError):
        return False


def _release_artifact_source_read_state(
    db: Session,
    *,
    workspace_id: int,
    artifact_type: str,
) -> None:
    """Detach source ORM entities and collect/trim memory before launching Chromium.

    The report document, its canonical lineage, and the document snapshot are
    already plain Python values at this point. No ORM object from the source
    assembly is needed for the subsequent PDF render, AIV2 registration or
    artifact-row insert. This drops the request session's identity-map references
    without committing, rolling back, changing RLS context, or closing its
    transaction.
    """
    started = perf_counter()
    rss_before_kib = _process_rss_kib()
    identity_map_size_before = len(db.identity_map)
    db.expunge_all()
    collected_objects = gc.collect()
    heap_trimmed = _trim_released_process_heap()
    rss_after_kib = _process_rss_kib()
    _log_ptl_performance(
        "artifact.source_read_state_release_before_pdf",
        started,
        workspace_id=workspace_id,
        artifact_type=artifact_type,
        identity_map_size_before=identity_map_size_before,
        identity_map_size_after=len(db.identity_map),
        collected_objects=collected_objects,
        heap_trimmed=heap_trimmed,
        rss_before_kib=rss_before_kib,
        rss_after_kib=rss_after_kib,
    )


_ALLOWED_TYPES = {
    "VERIFICATION_CERTIFICATE",
    "ALLOCATOR_DUE_DILIGENCE_REPORT",
    "INSTITUTIONAL_CLAIM_REPORT",
    "EVIDENCE_BUNDLE",
    "INVESTIGATION_REPORT_PROJECTION",
}
_MAX_BUNDLE_BYTES = 40 * 1024 * 1024


# PTL_PERFORMANCE_INSTRUMENTATION_1_0_0
def _log_ptl_performance(stage: str, started_at: float, **fields: Any) -> None:
    """Emit content-free stage timing for bounded PTL performance diagnosis."""
    try:
        event = {
            "stage": str(stage),
            "elapsed_ms": round((perf_counter() - started_at) * 1000.0, 3),
            **fields,
        }
        print("[PTL PERF]", event, flush=True)
    except Exception:
        # Observability must never change artifact-generation behavior.
        pass


_logger = logging.getLogger(__name__)


def _trusted_frontend_origin() -> str:
    """Return the deployment-configured HTTPS frontend origin for QR locators."""
    frontend_base_url = str(getattr(settings, "FRONTEND_BASE_URL", "") or "").strip()
    try:
        parsed_base = urlsplit(frontend_base_url)
        _ = parsed_base.port
    except ValueError as exc:
        raise PTLArtifactSourceUnavailable("The configured public verification frontend URL is invalid.") from exc

    if (
        parsed_base.scheme.lower() != "https"
        or not parsed_base.netloc
        or not parsed_base.hostname
        or parsed_base.username is not None
        or parsed_base.password is not None
        or parsed_base.path not in {"", "/"}
        or parsed_base.query
        or parsed_base.fragment
    ):
        raise PTLArtifactSourceUnavailable("The configured public verification frontend URL must be a trusted HTTPS origin.")
    return frontend_base_url.rstrip("/")


def _canonical_claim_verification_url(
    certificate_id: str,
    *,
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int,
) -> str:
    """Build an authenticated, exact-artifact internal-preview claim locator."""
    verification_ref = str(certificate_id or "").strip()
    if not re.fullmatch(r"TVS2-[0-9a-fA-F]{32}", verification_ref):
        raise PTLArtifactSourceUnavailable("A canonical TVS certificate reference is required for document verification.")
    if isinstance(workspace_id, bool) or int(workspace_id) <= 0:
        raise PTLArtifactSourceUnavailable("A positive workspace identity is required for internal verification.")
    if isinstance(artifact_version, bool) or int(artifact_version) <= 0:
        raise PTLArtifactSourceUnavailable("A positive artifact version is required for internal verification.")
    if not isinstance(artifact_id, UUID):
        raise PTLArtifactSourceUnavailable("A canonical PTL artifact identity is required for internal verification.")
    return (
        f"{_trusted_frontend_origin()}/verify/internal/artifact/"
        f"{int(workspace_id)}/{artifact_id}/{int(artifact_version)}"
        f"?certificate_id={quote(verification_ref, safe='')}"
    )


def _canonical_artifact_verification_url(
    *,
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int,
) -> str:
    """Build an authenticated, exact-artifact internal-preview integrity locator."""
    if isinstance(workspace_id, bool) or int(workspace_id) <= 0:
        raise PTLArtifactSourceUnavailable("A positive workspace identity is required for internal verification.")
    if isinstance(artifact_version, bool) or int(artifact_version) <= 0:
        raise PTLArtifactSourceUnavailable("A positive artifact version is required for internal verification.")
    if not isinstance(artifact_id, UUID):
        raise PTLArtifactSourceUnavailable("A canonical PTL artifact identity is required for internal verification.")
    return (
        f"{_trusted_frontend_origin()}/verify/internal/artifact/"
        f"{int(workspace_id)}/{artifact_id}/{int(artifact_version)}"
    )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _value(value: Any) -> Any:
    return getattr(value, "value", value)


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(_value(value))


def _parse_aware_report_timestamp(value: Any) -> datetime | None:
    """Parse only timestamps whose source explicitly supplies a timezone."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None and value.utcoffset() is not None else None
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


def _format_report_timestamp(value: Any, missing: str = "Not supplied") -> str:
    """Humanise source dates/times without assigning an absent timezone."""
    if value in (None, ""):
        return missing
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            return "Timezone not provided by source"
        return format_timestamp(value)
    if isinstance(value, date):
        return value.strftime("%d %B %Y")
    if isinstance(value, str):
        raw = value.strip()
        parsed = _parse_aware_report_timestamp(raw)
        if parsed is not None:
            return format_timestamp(parsed)
        try:
            parsed_date = date.fromisoformat(raw)
        except ValueError:
            parsed_date = None
        if parsed_date is not None:
            return parsed_date.strftime("%d %B %Y")
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", raw):
            return "Timezone not provided by source"
        return raw
    return str(value)


def _human_report_value(value: Any, fallback: str = "Not supplied", *, depth: int = 0) -> str:
    """Render structured source values as readable labels, never Python/JSON literals."""
    if value is None or value == "":
        return fallback
    if depth > 3:
        return "Structured source detail retained in the provenance record"
    if isinstance(value, (datetime, date)):
        return _format_report_timestamp(value, fallback)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, Mapping):
        parts = []
        for key, item in list(value.items())[:24]:
            if item in (None, "", [], {}):
                continue
            parts.append(f"{format_semantic_label(str(key))}: {_human_report_value(item, fallback, depth=depth + 1)}")
        return "; ".join(parts)[:900] if parts else fallback
    if isinstance(value, (list, tuple, set)):
        parts = [
            _human_report_value(item, fallback, depth=depth + 1)
            for item in list(value)[:24]
            if item not in (None, "", [], {})
        ]
        return "; ".join(part for part in parts if part)[:900] if parts else fallback
    if isinstance(value, str):
        raw = value.strip()
        if raw.startswith(("{", "[")):
            try:
                decoded = json.loads(raw)
            except (TypeError, ValueError):
                decoded = None
            if isinstance(decoded, (Mapping, list)):
                return _human_report_value(decoded, fallback, depth=depth + 1)
        parsed = _parse_aware_report_timestamp(raw)
        if parsed is not None:
            return format_timestamp(parsed)
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", raw):
            return "Timezone not provided by source"
        try:
            parsed_date = date.fromisoformat(raw)
        except ValueError:
            parsed_date = None
        if parsed_date is not None:
            return parsed_date.strftime("%d %B %Y")
        if re.fullmatch(r"[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*", raw):
            return format_semantic_label(raw)
        return raw
    return str(value)


def _observed_period_duration(period: Mapping[str, Any]) -> str:
    start = _parse_aware_report_timestamp(period.get("period_start"))
    end = _parse_aware_report_timestamp(period.get("period_end"))
    if start is None or end is None or end < start:
        return "Not supplied by source"
    seconds = int((end - start).total_seconds())
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    components = []
    if days:
        components.append(f"{days} day" + ("" if days == 1 else "s"))
    if hours:
        components.append(f"{hours} hour" + ("" if hours == 1 else "s"))
    if minutes and not days:
        components.append(f"{minutes} minute" + ("" if minutes == 1 else "s"))
    return " ".join(components) if components else "Less than one minute"


def _canonical_json(value: Any) -> bytes:
    return json.dumps(_json_safe(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _claim_scoped_source_ref(source_ref: str, context: Mapping[str, Any]) -> str:
    """Make a lineage reference unique within an allocator report snapshot."""
    claim_id = int(context["claim_id"])
    version_number = int(context["version_number"])
    claim_number = str(context.get("claim_number") or claim_id).strip()
    return (
        f"{str(source_ref).strip()} · claim {claim_number} "
        f"(ID {claim_id}) version {version_number}"
    )


def _ensure_unique_allocator_source_refs(
    sources: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, tuple[str, ...]]:
    """Disambiguate allocator-only source labels without dropping lineage rows.

    Source identity remains fully represented by the source-domain, object type,
    version, snapshot, hash, scope and relationship fields. This helper changes
    only the human-readable source_ref label when two rows reuse the same label.
    """
    totals: dict[str, int] = {}
    for source in sources:
        source_ref = str(source.get("source_ref") or "").strip()
        totals[source_ref] = totals.get(source_ref, 0) + 1

    used: set[str] = set()
    identical_identity_occurrences: dict[tuple[str, str], int] = {}
    collision_count = 0
    collision_domains: set[str] = set()
    normalized: list[dict[str, Any]] = []

    for raw_source in sources:
        source = dict(raw_source)
        original_ref = str(source.get("source_ref") or "").strip()
        if len(original_ref) < 2:
            raise PTLArtifactValidationError("Allocator source lineage contains a blank source_ref.")
        candidate = original_ref

        if totals.get(original_ref, 0) > 1:
            collision_count += 1
            domain = str(source.get("source_domain") or "UNKNOWN").strip()
            object_type = str(source.get("object_type") or "UNKNOWN").strip()
            collision_domains.add(domain)

            identity = {
                key: source.get(key)
                for key in (
                    "source_domain",
                    "object_type",
                    "source_version",
                    "source_snapshot_ref",
                    "content_sha256",
                    "scope",
                    "relationship",
                )
            }
            identity_digest = hashlib.sha256(_canonical_json(identity)).hexdigest()[:12]
            occurrence_key = (original_ref, identity_digest)
            occurrence = identical_identity_occurrences.get(occurrence_key, 0) + 1
            identical_identity_occurrences[occurrence_key] = occurrence

            suffix = f" · {domain}/{object_type} · {identity_digest}"
            if occurrence > 1:
                suffix += f" · occurrence {occurrence}"

            max_prefix = max(2, 300 - len(suffix))
            candidate = f"{original_ref[:max_prefix].rstrip()}{suffix}"

        ordinal = 1
        base_candidate = candidate
        while not candidate or candidate in used:
            ordinal += 1
            ordinal_suffix = f" · ref {ordinal}"
            max_prefix = max(2, 300 - len(ordinal_suffix))
            candidate = f"{base_candidate[:max_prefix].rstrip()}{ordinal_suffix}"

        source["source_ref"] = candidate
        used.add(candidate)
        normalized.append(source)

    return normalized, collision_count, tuple(sorted(collision_domains))


def _table_display_value(value: Any) -> Any:
    """Return readable scalar content; never serialize nested values as JSON."""
    if isinstance(value, (Mapping, list, tuple, set)):
        return _human_report_value(value)
    if isinstance(value, (datetime, date)):
        return _format_report_timestamp(value)
    return _json_safe(value)


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _semantic_table_value(value: Any) -> Any:
    """Mark only simple enum/code tokens for display-time humanization in tables."""
    if isinstance(value, str) and len(value) <= 96 and re.fullmatch(r"[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*", value):
        return SemanticCodeValue(code=value)
    return value


def _semantic_text(value: Any, fallback: str = "Not supplied") -> str:
    if value in (None, ""):
        return fallback
    return _human_report_value(_value(value), fallback)


def _storage() -> LocalArtifactStorage:
    configured = os.getenv("TTL_PTL_ARTIFACT_ROOT")
    root = Path(configured).expanduser() if configured else Path(__file__).resolve().parents[4] / "storage" / "ptl_artifacts"
    return LocalArtifactStorage(root)


def _enum(value: Any) -> str:
    return str(_value(value) or "").strip().upper()


def _delete_uncommitted_legacy_artifact(storage_key: str | None) -> None:
    """Remove only PTL-local uncommitted files; shared preserved originals are immutable."""
    if not storage_key or is_shared_ptl_pointer(str(storage_key)):
        return
    _storage().delete(storage_key)


def _integrity_link_values(registration: Any | None) -> dict[str, Any]:
    if registration is None:
        return {
            "integrity_artifact_id": None,
            "integrity_artifact_version": None,
            "integrity_manifest_sha256": None,
            "integrity_signing_key_id": None,
        }
    return {
        "integrity_artifact_id": registration.artifact_id,
        "integrity_artifact_version": int(registration.artifact_version),
        "integrity_manifest_sha256": str(registration.manifest_sha256).lower(),
        "integrity_signing_key_id": str(registration.signing_key_id),
    }


def _record_audit(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    artifact_id: UUID,
    artifact_version: int,
    event_type: str,
    integrity_link: Mapping[str, Any] | None = None,
) -> None:
    new_state = {
        "domain": "public_trust_layer",
        "artifact_status": "GENERATED_INTERNAL_PREVIEW",
        "publication_authorized": False,
        "external_access_enabled": False,
        "artifact_version": artifact_version,
    }
    if integrity_link is not None:
        new_state.update({
            "integrity_artifact_id": str(integrity_link["integrity_artifact_id"]),
            "integrity_artifact_version": int(integrity_link["integrity_artifact_version"]),
            "integrity_manifest_sha256": str(integrity_link["integrity_manifest_sha256"]).lower(),
            "integrity_signing_key_id": str(integrity_link["integrity_signing_key_id"]),
        })
    db.add(AuditEvent(
        event_type=event_type,
        entity_type="PTL_ARTIFACT",
        entity_id=f"{artifact_id}:v{artifact_version}",
        actor_id=str(actor_user_id),
        workspace_id=str(workspace_id),
        provenance_scope="WORKSPACE",
        old_state=None,
        new_state=json.dumps(new_state, sort_keys=True),
        metadata_json=json.dumps({"audit_schema_version": 1, "artifact_type": event_type}, sort_keys=True),
    ))


def _clean_source_claim(*, db: Session, ucs: ClaimOperationsService, workspace_id: int, claim_id: int, version_number: int) -> dict[str, Any]:
    """Resolve one exact LOCKED/PUBLIC UCS version and its canonical TVS result."""
    source_started = perf_counter()
    claim_load_started = perf_counter()
    result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        load_snapshot=False,
    )
    _log_ptl_performance(
        "claim_operations.load_claim_state",
        claim_load_started,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    if not result.found or result.claim is None:
        raise PTLArtifactNotFound("The selected canonical public claim version is not available.")
    claim = result.claim
    identity = claim.specification.identity
    lifecycle = _enum(claim.lifecycle.lifecycle)
    visibility = _enum(claim.lifecycle.visibility)
    if (
        int(identity.workspace_id) != workspace_id
        or int(identity.claim_id or 0) != claim_id
        or int(identity.version_number) != version_number
        or lifecycle != "LOCKED"
        or visibility != "PUBLIC"
    ):
        raise PTLArtifactNotFound("The selected canonical public claim version is not available.")

    # Use the current bounded public-claim projection contract. The older
    # verification-only snapshot helper does not include the canonical identity,
    # lifecycle and observed-scope fields required by _project_public_claim.
    try:
        snapshot_started = perf_counter()
        snapshot_projection = _snapshot_public_claim_projections(
            db,
            workspace_id=workspace_id,
            claim_versions=((claim_id, version_number),),
        ).get((claim_id, version_number))
        _log_ptl_performance(
            "claim_source.snapshot_projection",
            snapshot_started,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        if not snapshot_projection:
            raise PTLArtifactSourceUnavailable(
                "The exact canonical public claim projection is unavailable."
            )

        canonical_snapshot_ref = str(
            snapshot_projection.get("composite_snapshot_id") or ""
        ).strip()
        if not canonical_snapshot_ref:
            raise PTLArtifactSourceUnavailable(
                "The exact canonical UCS snapshot is unavailable."
            )

        certificate_id = str(snapshot_projection.get("certificate_id") or "").strip()
        locator_started = perf_counter()
        verification_locators, ambiguous_locator_ids = _locate_public_verification_records(
            db,
            certificate_ids=(certificate_id,) if certificate_id else (),
        )
        _log_ptl_performance(
            "claim_source.verification_locator",
            locator_started,
            workspace_id=workspace_id,
            claim_id=claim_id,
            locator_count=len(verification_locators),
            ambiguous_count=len(ambiguous_locator_ids),
        )

        library_claim = {
            "id": claim_id,
            "claim_number": identity.claim_number,
            "version_number": version_number,
            "name": claim.specification.name,
            "claim_type": _enum(claim.specification.claim_type),
            "pillar_number": getattr(claim.specification, "pillar_number", None),
            "purpose": claim.specification.purpose,
            "institutional_question": claim.specification.institutional_question,
            "claim_hash": getattr(claim.lineage, "claim_hash", None),
            "lifecycle": lifecycle,
            "visibility": visibility,
        }
        projected = _project_public_claim(
            library_claim=library_claim,
            snapshot_projection=snapshot_projection,
            workspace_id=workspace_id,
            verification_locators=verification_locators,
            ambiguous_locator_ids=ambiguous_locator_ids,
        )
    except PTLClaimSourceUnavailable as exc:
        raise PTLArtifactSourceUnavailable(str(exc)) from exc

    scope = claim.specification.scope
    scope_summary = {
        "period_start": getattr(scope, "period_start", None),
        "period_end": getattr(scope, "period_end", None),
        "asset_classes": list(getattr(scope, "asset_classes", ()) or ()),
        "symbols": list(getattr(scope, "symbols", ()) or ()),
        "strategies": list(getattr(scope, "strategies", ()) or ()),
        "currencies": list(getattr(scope, "currencies", ()) or ()),
        "jurisdictions": list(getattr(scope, "jurisdictions", ()) or ()),
        "aggregation_level": getattr(scope, "aggregation_level", None),
        "resolution_status": _enum(getattr(scope, "resolution_status", None)),
        "scope_notes": getattr(scope, "scope_notes", None),
        "account_reference_count": len(getattr(scope, "account_ids", ()) or ()),
        "entity_reference_count": len(getattr(scope, "entity_ids", ()) or ()),
    }
    method = claim.specification.verification_method
    method_summary = {
        "engine": getattr(method, "engine", None),
        "version": getattr(method, "version", None),
        "rules": list(getattr(method, "rules", ()) or ()),
        "required_reconciliations": list(getattr(method, "required_reconciliations", ()) or ()),
        "representation_reality_test": getattr(method, "representation_reality_test", None),
        "notes": getattr(method, "notes", None),
    }
    result = {
        "public_claim": projected,
        "scope": scope_summary,
        "method": method_summary,
        "canonical_snapshot_ref": canonical_snapshot_ref,
        "canonical_snapshot_generated_at": _json_safe(snapshot_projection.get("snapshot_generated_at")),
        "claim_hash": getattr(claim.lineage, "claim_hash", None),
        "claim_number": identity.claim_number,
        "claim_id": claim_id,
        "version_number": version_number,
        "claim_type": _enum(claim.specification.claim_type),
        "pillar_number": getattr(claim.specification, "pillar_number", None),
        "claim_name": str(claim.specification.name),
    }
    _log_ptl_performance(
        "claim_source.total",
        source_started,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    return result


def _scope_text(scope: Mapping[str, Any]) -> list[str]:
    rows = []
    semantic_scope_fields = {"asset_classes", "strategies", "aggregation_level", "resolution_status"}
    for label, key in (
        ("Reporting period start", "period_start"),
        ("Reporting period end", "period_end"),
        ("Asset classes", "asset_classes"),
        ("Symbols", "symbols"),
        ("Strategies", "strategies"),
        ("Currencies", "currencies"),
        ("Jurisdictions", "jurisdictions"),
        ("Aggregation level", "aggregation_level"),
        ("Scope resolution", "resolution_status"),
    ):
        value = scope.get(key)
        if isinstance(value, (list, tuple)):
            values = [format_semantic_label(item) if key in semantic_scope_fields else str(item) for item in value]
            rendered = ", ".join(values) if values else "Not supplied"
        elif key in semantic_scope_fields:
            rendered = _semantic_text(value)
        elif key in {"period_start", "period_end"}:
            rendered = _format_report_timestamp(value)
        else:
            rendered = _human_report_value(value)
        rows.append(f"{label}: {rendered}")
    rows.append(f"Account references: {scope.get('account_reference_count', 0)} (identifiers withheld from this artifact)")
    rows.append(f"Entity references: {scope.get('entity_reference_count', 0)} (identifiers withheld from this artifact)")
    return rows


def _claim_sections(
    context: Mapping[str, Any],
    *,
    include_evidence: bool,
    include_ti: bool = False,
    include_history: bool = False,
    include_analytics: bool = False,
    prefix: str = "",
) -> list[ReportSection]:
    """Build the common claim record, exact-version context and optional analytical modules."""
    claim = _mapping(context.get("public_claim"))
    definition = _mapping(claim.get("claim"))
    lifecycle = _mapping(claim.get("claim_lifecycle"))
    scope = _mapping(context.get("scope"))
    verification = _mapping(claim.get("verification"))
    basis = _mapping(claim.get("evidence_basis"))
    certificate_id = verification.get("certificate_id")
    verification_lines = [
        f"Claim lifecycle: {_semantic_text(lifecycle.get('status'), 'Not established')}",
        f"Canonical TVS result: {_semantic_text(verification.get('state'), 'Not available')}",
        f"Canonical TVS band: {_semantic_text(verification.get('band'), 'Not available')}",
        f"Canonical TVS result version: {_semantic_text(verification.get('version'))}",
        f"TVS certificate reference: {certificate_id if verification.get('available') is True and certificate_id else 'No addressable canonical certificate record'}",
        f"TVS authority: {_semantic_text(verification.get('authority'), 'TVS')}",
        "PTL artifact lifecycle: Generated Internal Preview; no publication, external grant or revocation event is created by report generation.",
    ]
    sections: list[ReportSection] = [
        ReportSection(section_id=f"{prefix}claim_identity", title="Claim identity and representation", blocks=(
            CalloutBlock(
                block_id=f"{prefix}claim-identity-panel",
                title=(
                    f"{definition.get('claim_number') or context.get('claim_number') or context.get('claim_id') or 'Claim'}"
                    f" · Version {definition.get('version') or context.get('version_number') or 'Not supplied'}"
                ),
                text=(
                    f"{format_semantic_label(definition.get('claim_type') or context.get('claim_type') or 'NOT_SUPPLIED')}"
                    f" · Pillar {context.get('pillar_number') if context.get('pillar_number') is not None else 'Not supplied'}"
                    f" · {_semantic_text(lifecycle.get('status'), 'Lifecycle not established')}"
                    f" · {_semantic_text(lifecycle.get('visibility'), 'Visibility not established')}"
                ),
                tone="information",
            ),
            ParagraphBlock(block_id=f"{prefix}claim-name", text=str(definition.get("name") or context.get("claim_name") or "Canonical claim")),
            ParagraphBlock(block_id=f"{prefix}claim-purpose", text=str(definition.get("purpose") or "No purpose statement was supplied.")),
            TableBlock(block_id=f"{prefix}claim-meta", title="Canonical claim reference", columns=("Field", "Value"), rows=(
                ("Claim number", definition.get("claim_number") or context.get("claim_number") or "Not supplied"),
                ("Claim type", _semantic_table_value(definition.get("claim_type") or context.get("claim_type") or "Not supplied")),
                ("Canonical pillar number", context.get("pillar_number") if context.get("pillar_number") is not None else "Not supplied"),
                ("Claim version", definition.get("version") or context.get("version_number") or "Not supplied"),
                ("Immutable claim hash", context.get("claim_hash") or "Not supplied"),
                ("Lifecycle", _semantic_table_value(lifecycle.get("status") or "Not established")),
                ("Visibility", _semantic_table_value(lifecycle.get("visibility") or "Not established")),
            )),
        )),
        ReportSection(section_id=f"{prefix}claim_scope", title="Declared claim scope and period", blocks=(
            BulletListBlock(block_id=f"{prefix}scope-list", items=tuple(_scope_text(scope))),
            CalloutBlock(block_id=f"{prefix}scope-observed", title="Observed evidence scope", text="Observed evidence scope is a separate canonical projection. It is not a replacement for the full declared claim scope.", tone="information"),
        )),
        ReportSection(section_id=f"{prefix}verification", title="Canonical verification context", blocks=(
            BulletListBlock(block_id=f"{prefix}verification-list", items=tuple(verification_lines)),
            CalloutBlock(block_id=f"{prefix}claim-specific", title="Claim-specific certificate semantics", text="This certificate/report concerns only the identified claim version and stated scope. It is not a general endorsement of the institution, its operations, compliance status or investment merit.", tone="warning"),
        )),
        ReportSection(section_id=f"{prefix}methodology", title="Method and limitations", blocks=(
            TableBlock(block_id=f"{prefix}method-table", title="Declared verification method", columns=("Field", "Value"), rows=(
                ("Engine", _semantic_table_value(_mapping(context.get("method")).get("engine") or "Not supplied")),
                ("Method version", _semantic_table_value(_mapping(context.get("method")).get("version") or "Not supplied")),
                ("Rules", ", ".join(format_semantic_label(item) for item in (_mapping(context.get("method")).get("rules") or [])) or "Not supplied"),
                ("Required reconciliations", ", ".join(format_semantic_label(item) for item in (_mapping(context.get("method")).get("required_reconciliations") or [])) or "Not supplied"),
            )),
            BulletListBlock(block_id=f"{prefix}method-limitations", items=tuple(
                [_semantic_text(item, str(item)) for item in (verification.get("limitations") or [])[:20]]
                or ["No additional canonical TVS limitations were supplied in the selected projection."]
            )),
        )),
    ]

    if include_evidence:
        sections.append(ReportSection(section_id=f"{prefix}evidence", title="Evidence basis and limitations", blocks=(
            TableBlock(block_id=f"{prefix}evidence-table", columns=("Evidence dimension", "Canonical projection"), rows=(
                ("Evidence count", basis.get("evidence_count") if basis.get("evidence_count") is not None else "Not supplied"),
                ("Evidence type count", basis.get("evidence_type_count") if basis.get("evidence_type_count") is not None else "Not supplied"),
                ("Source count", basis.get("source_count") if basis.get("source_count") is not None else "Not supplied"),
                ("Coverage ratio", basis.get("coverage_ratio") if basis.get("coverage_ratio") is not None else "Not supplied"),
                ("Condition status", _semantic_table_value(basis.get("condition_status", "NOT_CLASSIFIED_BY_PTL"))),
            ), note="Evidence counts and coverage are source projections. PTL does not reclassify evidence condition or infer completeness from missing values."),
        )))

        transparency = _mapping(context.get("evidence_transparency"))
        if transparency:
            source_context = _mapping(transparency.get("source_context"))
            coverage = _mapping(transparency.get("coverage"))
            observed_scope = _mapping(transparency.get("observed_evidence_scope"))
            freshness = _mapping(transparency.get("freshness"))
            disclosure = _mapping(transparency.get("disclosure"))
            evidence_rows = (
                ("Evidence reference candidates", source_context.get("evidence_reference_candidates", "Not supplied")),
                ("References scanned", source_context.get("references_scanned", "Not supplied")),
                ("Canonical registry records matched", source_context.get("canonical_registry_records_matched", "Not supplied")),
                ("Records projected", source_context.get("records_projected", "Not supplied")),
                ("Unscanned references", source_context.get("unscanned_reference_candidates", "Not supplied")),
                ("Response-limit omissions", source_context.get("unprojected_records_due_to_response_limit", "Not supplied")),
                ("Archived records withheld", source_context.get("archived_records_withheld", "Not supplied")),
                ("Other lifecycle records withheld", source_context.get("other_lifecycle_records_withheld", "Not supplied")),
                ("Resolution state", _semantic_table_value(source_context.get("resolution_state") or "NOT_ESTABLISHED")),
                ("Coverage state", _semantic_table_value(coverage.get("status") or coverage.get("availability") or "NOT_ASSESSED_BY_CANONICAL_UPSTREAM")),
                ("Freshness state", _semantic_table_value(freshness.get("status") or "NOT_ASSESSED_BY_CANONICAL_UPSTREAM")),
                ("Disclosure level", _semantic_table_value(disclosure.get("level") or "NOT_ESTABLISHED")),
                ("External disclosure approval", _semantic_table_value(disclosure.get("status") or "NOT_ESTABLISHED")),
            )
            limitations = transparency.get("limitations") if isinstance(transparency.get("limitations"), list) else []
            observed_period = _mapping(observed_scope.get("period"))
            timezone_state = str(observed_period.get("timezone_state") or "").upper()
            observed_timezone = (
                "Normalized to UTC"
                if "NORMALIZED_TO_UTC" in timezone_state
                else _human_report_value(timezone_state, "Not supplied by source")
            )
            observed_period_rows = (
                ("Start", _format_report_timestamp(observed_period.get("period_start"), "Time not provided by source")),
                ("End", _format_report_timestamp(observed_period.get("period_end"), "Time not provided by source")),
                ("Observed duration", _observed_period_duration(observed_period)),
                ("Timezone", observed_timezone),
                ("Source basis", _human_report_value(observed_period.get("basis"), "Not supplied by source")),
                ("Separate from declared claim period", "Yes" if observed_period.get("not_claim_declared_scope") is True else "Not established by source"),
            )
            sections.append(ReportSection(section_id=f"{prefix}evidence_transparency", title="Evidence transparency and provenance boundaries", blocks=(
                TableBlock(block_id=f"{prefix}evidence-transparency-table", title="Bounded source reconciliation", columns=("Dimension", "Canonical projection"), rows=evidence_rows,
                    note="The reference scan and response projection are bounded. Counts do not establish completeness, evidence sufficiency, authenticity or claim truth."),
                TableBlock(
                    block_id=f"{prefix}observed-evidence-window",
                    title="Observed evidence window",
                    columns=("Dimension", "Source observation"),
                    rows=observed_period_rows,
                    note="Source: Canonical UCS observed-evidence projection. This window is distinct from the declared claim reporting period; PTL does not infer missing timestamps or evidence coverage.",
                ),
                BulletListBlock(block_id=f"{prefix}evidence-transparency-limitations",
                    items=tuple(_semantic_text(item, str(item)) for item in limitations[:16]) or (
                        "Raw evidence payloads and source-native identifiers are not included.",
                        "Coverage and freshness are reported only when supplied by the canonical upstream projection.",
                    )),
                CalloutBlock(block_id=f"{prefix}evidence-transparency-boundary", title="Disclosure boundary",
                    text="This transparency section is an internal report projection. It does not expose raw evidence, grant source inspection, publish the PTL Profile or authorize external access.",
                    tone="warning"),
            )))

    if include_ti:
        ti = _mapping(context.get("trust_intelligence"))
        assessment = _mapping(ti.get("assessment"))
        coverage = _mapping(ti.get("coverage"))
        score_disclosure = _mapping(ti.get("score_and_band_disclosure"))
        ti_state = assessment.get("state") or "NOT_ESTABLISHED"
        ti_rows = (
            ("Assessment scope", f"Exact selected claim {context.get('claim_id')} · version {context.get('version_number')}"),
            ("Canonical TI state", _semantic_table_value(ti_state)),
            ("Canonical TI state reference", _human_report_value(assessment.get("state_id"))),
            ("Confidence classification", _semantic_table_value(assessment.get("confidence") or "NOT_ESTABLISHED")),
            ("Readiness", _semantic_table_value(assessment.get("readiness") or "NOT_ESTABLISHED")),
            ("Stability", _semantic_table_value(assessment.get("stability") or "NOT_ESTABLISHED")),
            ("Trend", _semantic_table_value(assessment.get("trend") or "NOT_ESTABLISHED")),
            ("Required pillar count", coverage.get("required_pillar_count", "Not supplied")),
            ("Represented pillar count", coverage.get("represented_pillar_count", "Not supplied")),
            ("Stale pillar count", coverage.get("stale_pillar_count", "Not supplied")),
            ("Missing pillar count", coverage.get("missing_pillar_count", "Not supplied")),
            ("Methodology version", assessment.get("methodology_version") or "Not supplied"),
            ("Snapshot contract", assessment.get("snapshot_contract_version") or "Not supplied"),
            ("Score and band disclosure", _semantic_table_value(score_disclosure.get("status") or "WITHHELD_PENDING_EXPLICIT_DISCLOSURE_APPROVAL")),
        )
        ti_limitations = ti.get("limitations") if isinstance(ti.get("limitations"), list) else []
        if ti.get("limitations_notice"):
            ti_limitations = [*ti_limitations, ti.get("limitations_notice")]
        sections.append(ReportSection(section_id=f"{prefix}trust_intelligence", title="Trust Intelligence context and disclosure boundary", blocks=(
            TableBlock(block_id=f"{prefix}ti-context-table", title="Canonical Trust Intelligence state", columns=("Dimension", "Canonical projection"), rows=ti_rows,
                note="This is the Trust Intelligence assessment attached to the exact selected claim version. Trust Intelligence owns its assessment and methodology. PTL does not synthesize or recalculate TI. Pillar representation is not substantive evidence sufficiency; this claim state is not inherited by another claim or profile version."),
            BulletListBlock(block_id=f"{prefix}ti-limitations", items=tuple(_semantic_text(item, str(item)) for item in ti_limitations[:16]) or (
                "No additional canonical Trust Intelligence limitations were supplied.",
            )),
            CalloutBlock(block_id=f"{prefix}ti-owner", title="Score, band and signals withheld",
                text="Trust Intelligence score, band, confidence dimensions and detailed signals are not reproduced in this report unless separately authorized by explicit disclosure governance approval.",
                tone="warning"),
        )))

    if include_history:
        history = _mapping(context.get("historical"))
        snapshot = _mapping(history.get("canonical_snapshot"))
        selected_claim_hash = str(context.get("claim_hash") or "").strip().lower()
        history_claim_hash = str(snapshot.get("source_claim_hash") or "").strip().lower()
        history_current_hash_match = (
            str(snapshot.get("provenance_status") or "").strip().upper() == "CURRENT_HASH_MATCH"
            and re.fullmatch(r"[0-9a-f]{64}", selected_claim_hash) is not None
            and re.fullmatch(r"[0-9a-f]{64}", history_claim_hash) is not None
            and history_claim_hash == selected_claim_hash
        )
        history_status = (
            "CURRENT_HASH_MATCH" if history_current_hash_match
            else str(snapshot.get("provenance_status") or history.get("availability") or "NOT_ESTABLISHED").strip().upper()
        )
        if not history_current_hash_match:
            sections.append(ReportSection(
                section_id=f"{prefix}history",
                title="Historical intelligence and temporal context",
                blocks=(
                    TableBlock(
                        block_id=f"{prefix}history-availability",
                        title="Exact-version historical source availability",
                        columns=("Dimension", "Source state"),
                        rows=(
                            ("Selected claim version", f"{context.get('claim_id')} · version {context.get('version_number')}"),
                            ("Historical source state", _semantic_table_value(history_status)),
                            ("Snapshot revision", _human_report_value(snapshot.get("snapshot_revision_id"))),
                            ("Composite snapshot reference", _human_report_value(snapshot.get("composite_snapshot_id"))),
                            ("Source claim hash", _human_report_value(snapshot.get("source_claim_hash"))),
                        ),
                        note="Historical chronology and track details are withheld because a current source-hash match to this exact claim version was not established. No legacy or differently-versioned projection is substituted.",
                    ),
                    CalloutBlock(
                        block_id=f"{prefix}history-withheld",
                        title="Historical detail not eligible for this claim version",
                        text=_human_report_value(
                            history.get("notice") or history.get("limitations_notice"),
                            "No current hash-matched historical snapshot is available for this exact claim version. This is a source-availability limitation, not a conclusion about historical stability or absence of events.",
                        ),
                        tone="warning",
                    ),
                ),
            ))
        else:
            time_axis = _mapping(history.get("time_axis"))
            tracks = _mapping(history.get("tracks"))
            register = _mapping(history.get("register"))
            register_items = register.get("items") if isinstance(register.get("items"), list) else []
            history_rows = []
            for item in register_items[:60]:
                item = _mapping(item)
                raw_time = item.get("effective_at") or item.get("observed_at") or item.get("timestamp")
                history_rows.append((
                    _semantic_table_value(item.get("record_type") or "NOT_CLASSIFIED"),
                    str(item.get("title") or "Historical source observation")[:180],
                    _format_report_timestamp(raw_time, "Time not provided by source"),
                    _human_report_value(item.get("source_domain") or item.get("source_type")),
                    _semantic_table_value(item.get("status") or item.get("availability") or "NOT_CLASSIFIED"),
                ))
            history_rows = tuple(history_rows or ((
                "NOT_SUPPLIED", "No historical records were projected", "Time not provided by source",
                "Source not attributed", "NOT_ESTABLISHED",
            ),))
            track_rows = tuple(
                (
                    format_semantic_label(name),
                    _semantic_table_value(_mapping(value).get("status") or "NOT_ESTABLISHED"),
                    _mapping(value).get("record_count", _mapping(value).get("point_count", "Not supplied")),
                    _human_report_value(_mapping(value).get("source") or _mapping(value).get("source_domain")),
                )
                for name, value in tracks.items()
            ) or (("Historical tracks", "NOT_ESTABLISHED", "Not supplied", "Source not attributed"),)
            history_notices = list(history.get("notices")) if isinstance(history.get("notices"), list) else []
            if history.get("interpretation_guardrails"):
                for key, value in _mapping(history.get("interpretation_guardrails")).items():
                    history_notices.append(f"{format_semantic_label(key)}: {_human_report_value(value)}")
            sections.append(ReportSection(
                section_id=f"{prefix}history",
                title="Historical intelligence and temporal context",
                blocks=(
                    TableBlock(
                        block_id=f"{prefix}history-provenance",
                        title="Exact-version historical source",
                        columns=("Field", "Value"),
                        rows=(
                            ("Selected claim version", f"{context.get('claim_id')} · version {context.get('version_number')}"),
                            ("Snapshot revision", _human_report_value(snapshot.get("snapshot_revision_id"))),
                            ("Composite snapshot", _human_report_value(snapshot.get("composite_snapshot_id"))),
                            ("Provenance status", _semantic_table_value(history_status)),
                            ("Current snapshot", "Yes" if snapshot.get("is_current") is True else "Not established"),
                            ("Source claim hash", _human_report_value(snapshot.get("source_claim_hash"))),
                            ("Time-axis basis", _human_report_value(time_axis.get("basis"))),
                            ("Chronology precision", _semantic_table_value(time_axis.get("chronology_precision") or "NOT_ESTABLISHED")),
                        ),
                    ),
                    TableBlock(
                        block_id=f"{prefix}history-tracks",
                        title="Historical track availability",
                        columns=("Track", "State", "Record / point count", "Source attribution"),
                        rows=track_rows,
                        note="Only tracks included in the exact, current hash-matched snapshot are shown. PTL does not interpolate, infer episodes or establish causation.",
                    ),
                    TableBlock(
                        block_id=f"{prefix}history-register",
                        title="Bounded chronology register",
                        columns=("Record type", "Observation", "Time", "Source", "State"),
                        rows=history_rows,
                        note="A missing source timestamp is shown as ‘Time not provided by source’. Capture chronology is not treated as evidence-event chronology.",
                    ),
                    BulletListBlock(
                        block_id=f"{prefix}history-limitations",
                        items=tuple(_human_report_value(item) for item in history_notices[:16]) or (
                            "Chronology and co-movement do not establish causation.",
                            "Missing retained history is not interpreted as historical stability.",
                            "Source attribution and event time are reported only when the canonical source supplies them.",
                        ),
                    ),
                ),
            ))

    if include_analytics:
        sections.extend(build_claim_analytical_sections(context, prefix=prefix))

    return sections



def _load_enrichment(db: Session, *, ucs: ClaimOperationsService, workspace_id: int, context: dict[str, Any]) -> None:
    """Load optional report projections with isolated reads and one bounded disconnect retry."""
    from sqlalchemy.exc import OperationalError

    claim_id = int(context["claim_id"])
    version = int(context["version_number"])
    projections = (
        (
            "claim_evidence_intelligence_detail",
            lambda: get_public_claim_cei_detail(
                db, workspace_id=workspace_id, claim_id=claim_id, version_number=version
            ),
            (PTLClaimSourceUnavailable,),
        ),
        (
            "evidence_transparency",
            lambda: get_public_claim_evidence_transparency(
                db=db, workspace_id=workspace_id, claim_id=claim_id, version_number=version
            ),
            (PTLEvidenceNotFound, PTLEvidenceSourceUnavailable),
        ),
        (
            "trust_intelligence",
            lambda: get_public_claim_trust_intelligence_disclosure(
                db=db, ucs=ucs, workspace_id=workspace_id, claim_id=claim_id, version_number=version
            ),
            (PTLTrustIntelligenceNotFound, PTLTrustIntelligenceSourceUnavailable),
        ),
        (
            "historical",
            lambda: get_public_claim_historical_profile_intelligence(
                db=db, workspace_id=workspace_id, claim_id=claim_id, version_number=version,
                page=1, page_size=20,
            ),
            (PTLHistoricalIntelligenceNotFound, PTLHistoricalIntelligenceSourceUnavailable),
        ),
    )

    for key, fn, unavailable_exceptions in projections:
        attempt = 0
        while True:
            projection_started = perf_counter()
            try:
                if key == "trust_intelligence":
                    # The canonical UCS TI reader owns its native read-release and
                    # bounded persistence retry lifecycle; do not wrap it in a savepoint.
                    projection = fn()
                else:
                    # The failed savepoint must exit before the root transaction is
                    # rolled back and its disconnected connection is invalidated.
                    with db.begin_nested():
                        projection = fn()
            except unavailable_exceptions as exc:
                _log_ptl_performance(
                    "allocator.enrichment_unavailable",
                    projection_started,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version,
                    projection=key,
                    error_type=type(exc).__name__,
                )
                context[key] = {
                    "status": "SOURCE_UNAVAILABLE",
                    "limitations": [
                        f"The {key.replace('_', ' ')} projection was unavailable when this artifact was generated."
                    ],
                    "failure_category": type(exc).__name__,
                }
                break
            except OperationalError as exc:
                disconnected = bool(getattr(exc, "connection_invalidated", False))
                if key != "trust_intelligence" and attempt == 0 and disconnected:
                    _logger.warning(
                        "PTL allocator report read connection lost; retrying once after session reset; projection=%s connection_invalidated=%s",
                        key,
                        disconnected,
                    )
                    try:
                        db.rollback()
                    finally:
                        db.invalidate()
                    attempt += 1
                    continue
                _logger.error(
                    "PTL allocator report enrichment failed; projection=%s error_type=%s connection_invalidated=%s retry_count=%s",
                    key,
                    type(exc).__name__,
                    disconnected,
                    attempt,
                )
                raise
            except Exception as exc:
                # Database/SQLAlchemy and unexpected application errors are not
                # optional-source absence. Preserve the original failure and traceback.
                _logger.error(
                    "PTL allocator report enrichment failed; projection=%s error_type=%s",
                    key,
                    type(exc).__name__,
                )
                raise
            else:
                context[key] = projection
                _log_ptl_performance(
                    "allocator.enrichment_projection",
                    projection_started,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version,
                    projection=key,
                    attempt=attempt + 1,
                )
                break



def _profile_claim_mapping_context(
    db: Session,
    *,
    ucs: ClaimOperationsService,
    workspace_id: int,
    subject: PTLSubjectV2,
) -> dict[str, Any]:
    """Read the validated, profile-owned claim-to-pillar projection without rebuilding it."""
    subject_type = str(subject.subject_type or "").strip().upper()
    try:
        if subject_type == "INSTITUTION":
            from app.api.routes.institutional_profile_intelligence_v2 import (
                get_institutional_subject_claims,
            )
            projection = get_institutional_subject_claims(
                workspace_id=workspace_id,
                subject_id=UUID(str(subject.subject_id)),
                db=db,
                ucs=ucs,
            )
            source = "INSTITUTION_PROFILE_CANONICAL_SOURCE_CONNECTION_CLAIM_MAPPING"
        elif subject_type == "ACCOUNT":
            from app.api.routes.ptl_account_intelligence_v2 import (
                get_account_subject_claims,
            )
            projection = get_account_subject_claims(
                workspace_id=workspace_id,
                subject_id=UUID(str(subject.subject_id)),
                db=db,
                ucs=ucs,
            )
            source = "ACCOUNT_PROFILE_CANONICAL_ACCOUNT_SCOPE_CLAIM_MAPPING"
        else:
            return {
                "availability": "PROFILE_CLAIM_MAPPING_NOT_IMPLEMENTED_FOR_SUBJECT_TYPE",
                "subject_type": subject_type,
                "source": "NOT_AVAILABLE",
                "pillars": [],
                "mapped_claims": [],
                "notice": (
                    "The dedicated Fund or Strategy profile mapping implementation is not yet available "
                    "in this reporting source adapter. No claim-to-subject relationship is inferred."
                ),
            }
    except Exception as exc:
        # The validated profile query raises HTTPException for known source
        # unavailability. Database/ORM failures must not be downgraded to empty data.
        from fastapi import HTTPException
        if not isinstance(exc, HTTPException):
            raise
        return {
            "availability": "SOURCE_UNAVAILABLE",
            "subject_type": subject_type,
            "source": source if "source" in locals() else f"{subject_type}_PROFILE",
            "pillars": [],
            "mapped_claims": [],
            "failure_category": str((exc.detail or {}).get("code") if isinstance(exc.detail, Mapping) else exc.status_code),
            "notice": "The canonical profile claim mapping could not be loaded at report-generation time. No mapping is inferred.",
        }

    mapped: dict[tuple[int, int], list[dict[str, Any]]] = {}

    def walk(value: Any, *, inherited_pillar: int | None = None, inherited_attribution: str | None = None, depth: int = 0) -> None:
        if depth > 8:
            return
        if isinstance(value, Mapping):
            pillar = inherited_pillar
            try:
                if value.get("pillar_number") is not None:
                    pillar = int(value.get("pillar_number"))
            except (TypeError, ValueError):
                pass
            attribution = inherited_attribution
            for key in ("account_scope_attribution", "attribution", "mapping_type"):
                if value.get(key):
                    attribution = str(value.get(key)).strip().upper()
                    break
            claim_id = value.get("claim_id")
            version_number = value.get("version_number")
            if claim_id is not None and version_number is not None:
                try:
                    pair = (int(claim_id), int(version_number))
                except (TypeError, ValueError):
                    pair = None
                if pair and pair[0] > 0 and pair[1] > 0:
                    mapped.setdefault(pair, []).append({
                        "claim_id": pair[0],
                        "version_number": pair[1],
                        "pillar_number": pillar,
                        "pillar_key": str(value.get("pillar_key") or "").strip() or None,
                        "claim_type": str(value.get("claim_type") or "").strip().upper() or None,
                        "claim_number": value.get("claim_number"),
                        "name": str(value.get("name") or value.get("title") or "").strip()[:240] or None,
                        "attribution": attribution or "EXPLICIT_PROFILE_MAPPING",
                        "mapping_basis": value.get("mapping_basis"),
                        "mapping_evidence_types": value.get("mapping_evidence_types") or value.get("matched_required_evidence_types") or [],
                        "mapping_assertion_terms": value.get("mapping_assertion_terms") or value.get("matched_assertion_terms") or [],
                    })
            for key, child in value.items():
                child_attribution = attribution
                normalized_key = str(key).strip().lower()
                if normalized_key in {"direct_claims", "direct_mapped_claims"}:
                    child_attribution = "DIRECT_ACCOUNT_SCOPE"
                elif normalized_key in {"contextual_claims", "contextual_mapped_claims"}:
                    child_attribution = "CONTEXTUAL_ACCOUNT_SCOPE"
                walk(child, inherited_pillar=pillar, inherited_attribution=child_attribution, depth=depth + 1)
        elif isinstance(value, (list, tuple)):
            for child in value[:500]:
                walk(child, inherited_pillar=inherited_pillar, inherited_attribution=inherited_attribution, depth=depth + 1)

    pillars = projection.get("pillars") if isinstance(projection, Mapping) else []
    walk(pillars)
    pillar_rows = []
    for item in pillars if isinstance(pillars, list) else []:
        if not isinstance(item, Mapping):
            continue
        try:
            pillar_number = int(item.get("pillar_number"))
        except (TypeError, ValueError):
            continue
        if not 1 <= pillar_number <= 12:
            continue
        pillar_rows.append({
            "pillar_number": pillar_number,
            "pillar_key": str(item.get("pillar_key") or "").strip() or None,
            "claim_type": str(item.get("claim_type") or "").strip().upper() or None,
            "title": str(item.get("title") or "").strip()[:240] or None,
            "role": str(item.get("role") or "").strip().upper() or None,
            "assessment_status": str(item.get("assessment_status") or "").strip().upper() or None,
        })
    mapped_rows = [
        row
        for pair in sorted(mapped)
        for row in mapped[pair]
    ]
    return {
        "availability": str(projection.get("availability") or "NOT_ESTABLISHED").strip().upper(),
        "subject_type": subject_type,
        "source": source,
        "total_mapped_claim_versions": projection.get("total_mapped_claim_versions")
            if subject_type == "INSTITUTION"
            else projection.get("total_direct_mapped_claim_versions"),
        "total_contextual_claim_versions": projection.get("total_contextual_claim_versions"),
        "claim_scan": _json_safe(projection.get("claim_scan") or {}),
        "mapping_notice": str(projection.get("mapping_notice") or "").strip() or None,
        "pillars": sorted(pillar_rows, key=lambda row: row["pillar_number"]),
        "mapped_claims": mapped_rows,
        "trust_intelligence_role": projection.get("trust_intelligence_role"),
        "trust_intelligence_synthesizes_pillars": projection.get("trust_intelligence_synthesizes_pillars") or [],
        "generated_at": projection.get("generated_at"),
        "notice": (
            "Claim mappings are taken from the canonical subject-scoped profile service. "
            "A mapped claim version is not, by itself, an assessment or evidence-sufficiency finding."
        ),
    }


def _profile_publication_context(
    db: Session,
    *,
    workspace_id: int,
    subject: PTLSubjectV2,
) -> dict[str, Any]:
    """Verify current PTL profile publication independently of report publication."""
    subject_version = int(subject.version)
    now = datetime.now(timezone.utc)
    publications = (
        db.query(PTLPublicationV2)
        .filter(
            PTLPublicationV2.workspace_id == workspace_id,
            PTLPublicationV2.subject_id == subject.subject_id,
            PTLPublicationV2.lifecycle_state == "PUBLISHED",
        )
        .order_by(PTLPublicationV2.published_at.desc(), PTLPublicationV2.publication_version.desc())
        .limit(20)
        .all()
    )
    if not publications:
        return {
            "availability": "NOT_PUBLISHED",
            "publication_status": "NO_PUBLISHED_PROFILE_VERSION",
            "subject_type": str(subject.subject_type),
            "subject_version": subject_version,
            "profile_publication_is_separate_from_report": True,
            "external_access": "NOT_ESTABLISHED_BY_REPORT_GENERATION",
            "notice": "No PUBLISHED PTL Profile publication record was found for this exact subject in this workspace.",
        }

    current_candidates = [
        row for row in publications
        if row.valid_from is None or row.valid_from <= now
        if row.valid_to is None or row.valid_to > now
    ]
    if not current_candidates:
        latest = publications[0]
        future = latest.valid_from is not None and latest.valid_from > now
        return {
            "availability": "PUBLICATION_NOT_CURRENT",
            "publication_status": (
                "PUBLISHED_PROFILE_NOT_YET_VALID"
                if future else "PUBLISHED_PROFILE_VALIDITY_EXPIRED"
            ),
            "publication_id": str(latest.publication_id),
            "publication_version": int(latest.publication_version),
            "source_profile_version": None if latest.source_profile_version is None else int(latest.source_profile_version),
            "current_profile_version": subject_version,
            "valid_from": latest.valid_from.isoformat() if latest.valid_from else None,
            "valid_to": latest.valid_to.isoformat() if latest.valid_to else None,
            "subject_type": str(subject.subject_type),
            "profile_publication_is_separate_from_report": True,
            "notice": (
                "A PUBLISHED profile version exists, but its validity window has not started. "
                "Its disclosure is not reused."
                if future else
                "A historical PUBLISHED profile version exists, but its validity window has expired. "
                "Its disclosure is not reused."
            ),
        }
    current = next(
        (row for row in current_candidates if row.source_profile_version is not None and int(row.source_profile_version) == subject_version),
        current_candidates[0],
    )
    source_current = (
        str(subject.profile_status or "").upper() == "ACTIVE"
        and current.source_profile_version is not None
        and int(current.source_profile_version) == subject_version
    )
    if not source_current:
        return {
            "availability": "SOURCE_PROFILE_DRIFT",
            "publication_status": "PUBLISHED_SOURCE_VERSION_NOT_CURRENT",
            "publication_id": str(current.publication_id),
            "publication_version": int(current.publication_version),
            "source_profile_version": None if current.source_profile_version is None else int(current.source_profile_version),
            "current_profile_version": subject_version,
            "subject_type": str(subject.subject_type),
            "profile_publication_is_separate_from_report": True,
            "notice": "A historical profile publication exists, but it does not bind the current PTL subject version. Its disclosure is not reused.",
        }

    source_snapshot = (
        db.query(PTLPublicationSnapshotV2)
        .filter(
            PTLPublicationSnapshotV2.workspace_id == workspace_id,
            PTLPublicationSnapshotV2.publication_id == current.publication_id,
            PTLPublicationSnapshotV2.publication_version == current.publication_version,
            PTLPublicationSnapshotV2.snapshot_kind == "DRAFT_PREVIEW",
        )
        .order_by(PTLPublicationSnapshotV2.created_at.desc())
        .first()
    )
    if (
        source_snapshot is None
        or canonical_snapshot_sha256(source_snapshot.snapshot_payload) != str(source_snapshot.snapshot_sha256 or "").lower()
    ):
        return {
            "availability": "SOURCE_SNAPSHOT_UNAVAILABLE_OR_INVALID",
            "publication_status": "PUBLISHED_PROFILE_SOURCE_SNAPSHOT_NOT_VERIFIED",
            "publication_id": str(current.publication_id),
            "publication_version": int(current.publication_version),
            "source_profile_version": None if current.source_profile_version is None else int(current.source_profile_version),
            "subject_type": str(subject.subject_type),
            "profile_publication_is_separate_from_report": True,
            "notice": "The exact source profile snapshot is unavailable or its canonical SHA-256 does not verify. Profile disclosure details are withheld.",
        }

    disclosure = (
        db.query(PTLPublicationDisclosureSnapshotV2)
        .filter(
            PTLPublicationDisclosureSnapshotV2.workspace_id == workspace_id,
            PTLPublicationDisclosureSnapshotV2.publication_id == current.publication_id,
            PTLPublicationDisclosureSnapshotV2.publication_version == current.publication_version,
            PTLPublicationDisclosureSnapshotV2.source_snapshot_id == source_snapshot.snapshot_id,
            PTLPublicationDisclosureSnapshotV2.source_snapshot_sha256 == source_snapshot.snapshot_sha256,
            PTLPublicationDisclosureSnapshotV2.audience_class == "ALLOCATOR",
            PTLPublicationDisclosureSnapshotV2.purpose_code == "ALLOCATOR_DUE_DILIGENCE",
        )
        .order_by(PTLPublicationDisclosureSnapshotV2.created_at.desc())
        .first()
    )
    if disclosure is None:
        return {
            "availability": "ALLOCATOR_DISCLOSURE_NOT_ESTABLISHED",
            "publication_status": "PROFILE_PUBLISHED_BUT_NO_ALLOCATOR_DISCLOSURE_SNAPSHOT",
            "publication_id": str(current.publication_id),
            "publication_version": int(current.publication_version),
            "source_profile_version": None if current.source_profile_version is None else int(current.source_profile_version),
            "subject_type": str(subject.subject_type),
            "profile_publication_is_separate_from_report": True,
            "notice": "The profile publication exists, but no immutable ALLOCATOR / ALLOCATOR_DUE_DILIGENCE disclosure snapshot is bound to this exact profile version.",
        }

    disclosure_hash = canonical_snapshot_sha256(disclosure.disclosure_payload)
    if disclosure_hash != str(disclosure.disclosure_sha256 or "").lower():
        return {
            "availability": "DISCLOSURE_SNAPSHOT_INTEGRITY_FAILURE",
            "publication_status": "PROFILE_DISCLOSURE_SNAPSHOT_HASH_MISMATCH",
            "publication_id": str(current.publication_id),
            "publication_version": int(current.publication_version),
            "subject_type": str(subject.subject_type),
            "profile_publication_is_separate_from_report": True,
            "notice": "The exact profile disclosure snapshot hash did not verify. The disclosed profile content is withheld.",
        }

    approvals = (
        db.query(PTLPublicationApprovalV2)
        .filter(
            PTLPublicationApprovalV2.workspace_id == workspace_id,
            PTLPublicationApprovalV2.publication_id == current.publication_id,
            PTLPublicationApprovalV2.publication_version == current.publication_version,
            PTLPublicationApprovalV2.disclosure_snapshot_id == disclosure.snapshot_id,
            PTLPublicationApprovalV2.disclosure_sha256 == disclosure.disclosure_sha256,
        )
        .order_by(PTLPublicationApprovalV2.created_at, PTLPublicationApprovalV2.approval_stage)
        .all()
    )
    approved_by_stage: dict[str, Any] = {}
    for approval in approvals:
        stage = str(approval.approval_stage or "").strip().upper()
        if stage in {"INSTITUTIONAL_ATTESTATION", "TTL_PUBLICATION_APPROVAL"}:
            approved_by_stage[stage] = approval
    stages_complete = (
        set(approved_by_stage) == {"INSTITUTIONAL_ATTESTATION", "TTL_PUBLICATION_APPROVAL"}
        and all(str(item.decision or "").upper() == "APPROVED" for item in approved_by_stage.values())
    )
    actors_distinct = (
        stages_complete
        and len({int(item.actor_user_id) for item in approved_by_stage.values()}) == 2
    )
    from app.models.public_trust_layer_v2 import PTLPublicationGovernanceEventV2
    from app.services.public_trust_layer_v2.services.publication_governance_service import _verify_event_chain

    governance_events = (
        db.query(PTLPublicationGovernanceEventV2)
        .filter(
            PTLPublicationGovernanceEventV2.workspace_id == workspace_id,
            PTLPublicationGovernanceEventV2.publication_id == current.publication_id,
        )
        .order_by(PTLPublicationGovernanceEventV2.event_sequence)
        .all()
    )
    event_chain_valid = bool(governance_events) and _verify_event_chain(governance_events)
    if not stages_complete or not actors_distinct or not event_chain_valid:
        return {
            "availability": "PROFILE_APPROVAL_OR_GOVERNANCE_NOT_VERIFIED",
            "publication_status": "PUBLISHED_PROFILE_APPROVAL_OR_EVENT_CHAIN_UNVERIFIED",
            "publication_id": str(current.publication_id),
            "publication_version": int(current.publication_version),
            "source_profile_version": None if current.source_profile_version is None else int(current.source_profile_version),
            "disclosure_snapshot_id": str(disclosure.snapshot_id),
            "disclosure_sha256": str(disclosure.disclosure_sha256),
            "approval_stage_status": {
                stage: str(item.decision or "").upper()
                for stage, item in approved_by_stage.items()
            },
            "independent_approvers": bool(actors_distinct),
            "governance_event_chain_valid": bool(event_chain_valid),
            "subject_type": str(subject.subject_type),
            "profile_publication_is_separate_from_report": True,
            "notice": "The profile disclosure was not included because exact-version independent approvals and the append-only governance event chain were not both verified.",
        }

    disclosure_payload = _mapping(disclosure.disclosure_payload)
    disclosed_subject = _mapping(disclosure_payload.get("subject"))
    return {
        "availability": "AVAILABLE",
        "publication_status": "PUBLISHED_APPROVED_CURRENT",
        "subject_type": str(subject.subject_type),
        "subject_id": str(subject.subject_id),
        "subject_version": subject_version,
        "publication_id": str(current.publication_id),
        "publication_version": int(current.publication_version),
        "source_profile_version": None if current.source_profile_version is None else int(current.source_profile_version),
        "published_at": current.published_at.isoformat() if current.published_at else None,
        "valid_from": current.valid_from.isoformat() if current.valid_from else None,
        "valid_to": current.valid_to.isoformat() if current.valid_to else None,
        "source_snapshot_id": str(source_snapshot.snapshot_id),
        "source_snapshot_sha256": str(source_snapshot.snapshot_sha256),
        "disclosure_snapshot_id": str(disclosure.snapshot_id),
        "disclosure_sha256": str(disclosure.disclosure_sha256),
        "audience_class": disclosure.audience_class,
        "purpose_code": disclosure.purpose_code,
        "permitted_fields": list(disclosure.permitted_fields or []),
        "redacted_fields": list(disclosure.redacted_fields or []),
        "disclosed_identity": {
            key: disclosed_subject.get(key)
            for key in ("subject_type", "display_name", "legal_name", "jurisdiction", "website_url", "description")
            if disclosed_subject.get(key) is not None
        },
        "approval_stage_status": {stage: "APPROVED" for stage in sorted(approved_by_stage)},
        "independent_approvers": True,
        "governance_event_chain_valid": True,
        "profile_publication_is_separate_from_report": True,
        "external_file_access": "NOT_GRANTED_BY_REPORT",
        "notice": "This section reuses only the exact current, hash-verified, independently approved allocator disclosure snapshot for the PTL Profile. It does not publish the Profile or grant profile/report file access.",
    }


def _explicit_subject_relationships(
    db: Session,
    *,
    workspace_id: int,
    subject: PTLSubjectV2,
) -> list[dict[str, Any]]:
    """Return every persisted relationship touching this subject without inferring approval."""
    rows = (
        db.query(PTLSubjectRelationshipV2)
        .filter(
            PTLSubjectRelationshipV2.workspace_id == workspace_id,
            (PTLSubjectRelationshipV2.source_subject_id == subject.subject_id)
            | (PTLSubjectRelationshipV2.target_subject_id == subject.subject_id),
        )
        .order_by(PTLSubjectRelationshipV2.effective_from, PTLSubjectRelationshipV2.relationship_id)
        .limit(200)
        .all()
    )
    today = datetime.now(timezone.utc).date()
    related_ids = {
        row.target_subject_id if row.source_subject_id == subject.subject_id else row.source_subject_id
        for row in rows
    }
    related_subjects = {
        item.subject_id: item
        for item in db.query(PTLSubjectV2).filter(
            PTLSubjectV2.workspace_id == workspace_id,
            PTLSubjectV2.subject_id.in_(tuple(related_ids)) if related_ids else PTLSubjectV2.subject_id == subject.subject_id,
        ).all()
    } if related_ids else {}
    result = []
    for row in rows:
        related_id = row.target_subject_id if row.source_subject_id == subject.subject_id else row.source_subject_id
        linked = related_subjects.get(related_id)
        if row.effective_to is not None or row.ended_at is not None:
            effective_state = "ENDED"
        elif row.effective_from is not None and row.effective_from > today:
            effective_state = "FUTURE_EFFECTIVE"
        elif row.effective_from is not None:
            effective_state = "EFFECTIVE_DATED"
        else:
            effective_state = "EFFECTIVE_DATE_NOT_SUPPLIED"
        result.append({
            "relationship_id": str(row.relationship_id),
            "relationship_type": str(row.relationship_type),
            "direction": "OUTGOING" if row.source_subject_id == subject.subject_id else "INCOMING",
            "related_subject_id": str(related_id),
            "related_subject_type": str(linked.subject_type) if linked else "NOT_RESOLVED",
            "related_subject_name": str(linked.display_name) if linked else "NOT_RESOLVED",
            "related_subject_version": int(linked.version) if linked and linked.version is not None else None,
            "related_subject_status": str(linked.profile_status) if linked and linked.profile_status else "NOT_RESOLVED",
            "relationship_effective_state": effective_state,
            "effective_from": row.effective_from.isoformat() if row.effective_from else None,
            "effective_to": row.effective_to.isoformat() if row.effective_to else None,
            "ended_at": row.ended_at.isoformat() if row.ended_at else None,
            "authority": "PTL_SUBJECT_RELATIONSHIP_V2",
        })
    return result


def _profile_mapping_crosswalk(
    selected_claims: list[dict[str, Any]],
    mapping_context: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Bind selected claims to profile mapping only on exact claim ID and version."""
    mapped = mapping_context.get("mapped_claims") if isinstance(mapping_context.get("mapped_claims"), list) else []
    result = []
    for claim in selected_claims:
        claim_id = int(claim.get("claim_id") or 0)
        version = int(claim.get("version_number") or 0)
        exact = [
            item for item in mapped
            if isinstance(item, Mapping)
            and int(item.get("claim_id") or 0) == claim_id
            and int(item.get("version_number") or 0) == version
        ]
        same_claim_other_version = [
            item for item in mapped
            if isinstance(item, Mapping)
            and int(item.get("claim_id") or 0) == claim_id
            and int(item.get("version_number") or 0) != version
        ]
        if exact:
            status = "EXACT_VERSION_MAPPED"
        elif same_claim_other_version:
            status = "CLAIM_MAPPED_AT_DIFFERENT_VERSION"
        elif mapping_context.get("availability") in {"SOURCE_UNAVAILABLE", "PROFILE_CLAIM_MAPPING_NOT_IMPLEMENTED_FOR_SUBJECT_TYPE"}:
            status = str(mapping_context.get("availability"))
        else:
            status = "NOT_MAPPED_TO_THIS_PROFILE"
        result.append({
            "claim_id": claim_id,
            "claim_number": claim.get("claim_number"),
            "claim_type": claim.get("claim_type"),
            "version_number": version,
            "mapping_status": status,
            "mapped_pillars": sorted({
                int(item["pillar_number"])
                for item in exact if item.get("pillar_number") is not None
            }),
            "mapping_attributions": sorted({
                str(item.get("attribution") or "EXPLICIT_PROFILE_MAPPING")
                for item in exact
            }),
        })
    return result


def _load_subject_claim_analytics(
    db: Session,
    *,
    ucs: ClaimOperationsService,
    workspace_id: int,
    subject: PTLSubjectV2,
    mapping_context: Mapping[str, Any],
    claim: dict[str, Any],
) -> dict[str, Any]:
    """Read analytics for one exact mapped claim and require its source hash to match."""
    claim_id = int(claim.get("claim_id") or 0)
    version_number = int(claim.get("version_number") or 0)
    claim_hash = str(claim.get("claim_hash") or "").strip().lower()
    claim_identity = {
        "claim_id": claim_id or None,
        "claim_number": claim.get("claim_number"),
        "claim_type": claim.get("claim_type"),
        "version_number": version_number or None,
        "claim_hash": claim_hash or None,
    }
    if claim_id <= 0 or version_number <= 0 or re.fullmatch(r"[0-9a-f]{64}", claim_hash) is None:
        return {
            "availability": "UNRESOLVED_MAPPING",
            "claim": claim_identity,
            "notice": "The exact canonical claim identity or immutable SHA-256 is unavailable. Profile analytics are withheld.",
        }
    mapped = [
        item for item in (mapping_context.get("mapped_claims") or [])
        if isinstance(item, Mapping)
        and int(item.get("claim_id") or 0) == claim_id
        and int(item.get("version_number") or 0) == version_number
    ]
    if not mapped:
        return {
            "availability": "NOT_MAPPED_TO_THIS_PROFILE",
            "claim": claim_identity,
            "notice": "The exact selected claim version is not explicitly mapped by this subject's canonical profile service. Profile-scoped analytics are not requested or inferred.",
        }
    subject_type = str(subject.subject_type or "").strip().upper()
    try:
        if subject_type == "INSTITUTION":
            from app.api.routes.institutional_profile_intelligence_v2 import (
                get_institutional_subject_claim_version_analytics,
            )
            projection = get_institutional_subject_claim_version_analytics(
                workspace_id=workspace_id,
                subject_id=UUID(str(subject.subject_id)),
                claim_id=claim_id,
                version_number=version_number,
                db=db,
                ucs=ucs,
            )
        elif subject_type == "ACCOUNT":
            from app.api.routes.ptl_account_intelligence_v2 import (
                get_account_claim_version_analytics,
            )
            direct = [
                item for item in mapped
                if str(item.get("attribution") or "").upper().startswith("DIRECT")
                and int(item.get("pillar_number") or 0) > 0
            ]
            direct_pillars = sorted({int(item["pillar_number"]) for item in direct})
            if len(direct_pillars) != 1:
                return {
                    "availability": "UNRESOLVED_MAPPING",
                    "claim": claim_identity,
                    "notice": (
                        "Account analytics require one unambiguous direct exact-version pillar mapping. "
                        "The profile mapping returned zero or multiple direct pillars, so no analytics "
                        "projection is selected by array order."
                    ),
                    "mapping": [{
                        "pillar_number": item.get("pillar_number"),
                        "pillar_key": item.get("pillar_key"),
                        "attribution": item.get("attribution"),
                        "mapping_basis": item.get("mapping_basis"),
                    } for item in mapped],
                }
            projection = get_account_claim_version_analytics(
                workspace_id=workspace_id,
                subject_id=UUID(str(subject.subject_id)),
                pillar_number=direct_pillars[0],
                claim_id=claim_id,
                version_number=version_number,
                db=db,
                ucs=ucs,
            )
        else:
            return {
                "availability": "PROFILE_ANALYTICS_NOT_IMPLEMENTED_FOR_SUBJECT_TYPE",
                "claim": claim_identity,
                "notice": "The Fund or Strategy profile analytics adapter is not yet implemented. No other subject analytics are substituted.",
            }
    except Exception as exc:
        from fastapi import HTTPException
        if not isinstance(exc, HTTPException):
            raise
        return {
            "availability": "PROFILE_ANALYTICS_UNAVAILABLE",
            "claim": claim_identity,
            "notice": "The canonical profile-linked exact-version analytics projection is unavailable. No analytic value is inferred.",
            "failure_category": str((exc.detail or {}).get("code") if isinstance(exc.detail, Mapping) else exc.status_code),
        }
    provenance = _mapping(projection.get("provenance"))
    provenance_hash = str(provenance.get("source_claim_hash") or "").strip().lower()
    provenance_status = str(provenance.get("provenance_status") or "").strip().upper()
    snapshot_ref = str(provenance.get("composite_snapshot_id") or "").strip()
    availability = str(projection.get("availability") or "NOT_ESTABLISHED").strip().upper()
    exact_source_match = (
        availability == "AVAILABLE"
        and provenance_status == "CURRENT_HASH_MATCH"
        and re.fullmatch(r"[0-9a-f]{64}", provenance_hash) is not None
        and provenance_hash == claim_hash
        and bool(snapshot_ref)
    )
    if availability == "AVAILABLE" and not exact_source_match:
        return {
            "availability": "UNRESOLVED_MAPPING",
            "claim": claim_identity,
            "provenance": _json_safe(provenance),
            "notice": (
                "The profile analytics source did not provide an unambiguous current-hash match to this exact "
                "canonical claim version. The record is excluded from claim-specific analytics; no claim is "
                "inferred from array order, a display label or a neighbouring source record."
            ),
            "mapping": [{
                "pillar_number": item.get("pillar_number"),
                "pillar_key": item.get("pillar_key"),
                "attribution": item.get("attribution"),
                "mapping_basis": item.get("mapping_basis"),
            } for item in mapped],
        }
    return {
        "availability": availability,
        "claim": claim_identity,
        "analytics": _json_safe(projection.get("analytics")) if exact_source_match else None,
        "provenance": _json_safe(provenance),
        "notice": str(projection.get("notice") or "Source-owned profile analytics; PTL does not recalculate these values."),
        "mapping": [{
            "pillar_number": item.get("pillar_number"),
            "pillar_key": item.get("pillar_key"),
            "attribution": item.get("attribution"),
            "mapping_basis": item.get("mapping_basis"),
        } for item in mapped],
    }


def _allocator_profile_sections(
    *,
    mapping_context: Mapping[str, Any],
    publication_context: Mapping[str, Any],
    relationships: list[dict[str, Any]],
    selected_claim_crosswalk: list[dict[str, Any]],
    profile_analytics: list[dict[str, Any]],
) -> list[ReportSection]:
    """Render exact, source-owned profile context without changing profile state."""

    def display(value: Any, fallback: str = "Not supplied", limit: int = 900) -> str:
        rendered = _human_report_value(value, fallback)
        if str(value or "").strip().upper() == "DRAFT":
            rendered = "Draft — not approved"
        return rendered[:limit] or fallback

    sections: list[ReportSection] = []

    # Profile publication is a separate product lifecycle. Only the exact,
    # current, hash-verified, independently approved allocator disclosure is shown.
    publication = _mapping(publication_context)
    publication_availability = str(publication.get("availability") or "NOT_ESTABLISHED").upper()
    publication_rows: list[tuple[Any, ...]] = [
        ("Profile publication availability", publication_availability),
        ("Publication status", display(publication.get("publication_status"))),
        ("Subject version", display(publication.get("subject_version"))),
        ("Published profile version", display(publication.get("publication_version"))),
        ("Source profile version", display(publication.get("source_profile_version"))),
        ("Published at", display(publication.get("published_at"))),
        ("Disclosure audience", display(publication.get("audience_class"))),
        ("Disclosure purpose", display(publication.get("purpose_code"))),
        ("Source profile snapshot", display(publication.get("source_snapshot_id"))),
        ("Source snapshot SHA-256", display(publication.get("source_snapshot_sha256"))),
        ("Allocator disclosure snapshot", display(publication.get("disclosure_snapshot_id"))),
        ("Disclosure SHA-256", display(publication.get("disclosure_sha256"))),
        ("Independent approvers", display(publication.get("independent_approvers"))),
        ("Governance event chain", display(publication.get("governance_event_chain_valid"))),
        ("External file access", display(publication.get("external_file_access"), "Not granted by report generation")),
    ]
    if publication_availability == "AVAILABLE":
        disclosed_identity = _mapping(publication.get("disclosed_identity"))
        for key in ("subject_type", "display_name", "legal_name", "jurisdiction", "website_url", "description"):
            if disclosed_identity.get(key) is not None:
                publication_rows.append((f"Approved disclosed {key.replace('_', ' ')}", display(disclosed_identity[key])))
        # Permitted and redacted fields are rendered as separate readable lists below.
    else:
        publication_rows.append((
            "Approved disclosed identity",
            "Withheld: no exact current, hash-verified and independently approved allocator disclosure was established.",
        ))
    approval_stage_status = _mapping(publication.get("approval_stage_status"))
    approval_stage_rows = tuple(
        (format_semantic_label(stage), display(status))
        for stage, status in sorted(approval_stage_status.items())
    ) or (("Approval stages", "Not supplied by source"),)
    permitted_fields = publication.get("permitted_fields") if isinstance(publication.get("permitted_fields"), list) else []
    redacted_fields = publication.get("redacted_fields") if isinstance(publication.get("redacted_fields"), list) else []
    permitted_field_items = tuple(display(item) for item in permitted_fields[:80]) or ("No permitted fields supplied",)
    redacted_field_items = tuple(display(item) for item in redacted_fields[:80]) or ("No redacted fields supplied",)
    publication_notice = display(
        publication.get("notice"),
        "Profile publication context was not established.",
    )
    sections.append(ReportSection(
        section_id="profile_publication_context",
        title="PTL Profile publication and allocator disclosure",
        blocks=(
            TableBlock(
                block_id="profile-publication-status",
                title="Independent PTL Profile publication status",
                columns=("Publication dimension", "Verified value"),
                rows=tuple(publication_rows),
                note=(
                    "PTL Profile publication and PTL Report publication are separate lifecycles. "
                    "This report does not publish, amend, approve or grant access to the underlying Profile."
                ),
            ),
            TableBlock(
                block_id="profile-publication-approval-stages",
                title="Independent approval-stage record",
                columns=("Approval stage", "Decision"),
                rows=approval_stage_rows,
                note="Approval stage decisions are reproduced from the exact publication and disclosure snapshot; the report does not create or alter approvals.",
            ),
            BulletListBlock(
                block_id="profile-publication-permitted-fields",
                items=tuple(f"Permitted: {item}" for item in permitted_field_items),
            ),
            BulletListBlock(
                block_id="profile-publication-redacted-fields",
                items=tuple(f"Redacted: {item}" for item in redacted_field_items),
            ),
            CalloutBlock(
                block_id="profile-publication-boundary",
                title="Profile disclosure boundary",
                text=publication_notice,
                tone="information" if publication_availability == "AVAILABLE" else "warning",
            ),
        ),
    ))

    relationship_rows = tuple(
        (
            display(item.get("relationship_type")), display(item.get("direction")),
            display(item.get("related_subject_type")), display(item.get("related_subject_name")),
            display(item.get("related_subject_version")), display(item.get("related_subject_status")),
            display(item.get("relationship_effective_state")), display(item.get("effective_from")),
            display(item.get("effective_to")), display(item.get("authority")),
        )
        for item in relationships[:200]
    ) or ((
        "No persisted subject relationship records returned", "Not supplied",
        "Not established", "Not established", "Not supplied", "Not supplied",
        "Not established", "Not supplied", "Not supplied", "PTL_SUBJECT_RELATIONSHIP_V2",
    ),)
    sections.append(ReportSection(
        section_id="subject_relationship_matrix",
        title="Persisted subject relationship records",
        blocks=(
            TableBlock(
                block_id="subject-relationship-register",
                title="Persisted subject relationship records",
                columns=(
                    "Relationship", "Direction", "Related subject type", "Related subject",
                    "Profile version", "Related profile status", "Effective-date state",
                    "Effective from", "Effective to", "Authority",
                ),
                rows=relationship_rows,
                note=(
                    "This register reports persisted relationship records and their effective dates. "
                    "The related subject's profile status is separate: Draft means Draft — not approved. "
                    "An effective-from date does not establish approval or active lifecycle status. "
                    "Claim selection, shared names or profile co-existence do not establish a relationship."
                ),
            ),
            CalloutBlock(
                block_id="subject-relationship-boundary",
                title="No inferred relationships",
                text=(
                    "Only records persisted in PTL_SUBJECT_RELATIONSHIP_V2 are displayed. "
                    "PTL does not infer legal, ownership, operational or other relationships from selected claims. "
                    "Date effectiveness is not approval."
                ),
                tone="warning" if not relationships else "information",
            ),
        ),
    ))

    mapping = _mapping(mapping_context)
    mapping_availability = str(mapping.get("availability") or "NOT_ESTABLISHED").upper()
    pillar_items = mapping.get("pillars") if isinstance(mapping.get("pillars"), list) else []
    pillar_rows = tuple(
        (
            display(item.get("pillar_number")),
            display(item.get("pillar_key")),
            display(item.get("claim_type")),
            display(item.get("title")),
            display(item.get("role")),
            display(item.get("assessment_status")),
        )
        for item in pillar_items[:12]
        if isinstance(item, Mapping)
    ) or ((
        "Not supplied", "Not supplied", "Not supplied", "No canonical pillar rows returned",
        "NOT_ESTABLISHED", mapping_availability,
    ),)
    mapping_summary_rows = (
        ("Canonical profile mapping availability", mapping_availability),
        ("Mapping source", display(mapping.get("source"))),
        ("Total mapped claim versions", display(mapping.get("total_mapped_claim_versions"))),
        ("Contextual claim versions", display(mapping.get("total_contextual_claim_versions"))),
        ("Claim scan", display(mapping.get("claim_scan"))),
        ("Trust Intelligence role", display(mapping.get("trust_intelligence_role"))),
        ("Pillars synthesized by Trust Intelligence", display(mapping.get("trust_intelligence_synthesizes_pillars"))),
        ("Profile-wide TI assessment", "Not established by the profile mapping projection alone"),
    )
    crosswalk_rows = tuple(
        (
            display(item.get("claim_number") or item.get("claim_id")),
            display(item.get("claim_type")),
            display(item.get("version_number")),
            display(item.get("mapping_status")),
            display(item.get("mapped_pillars"), "None"),
            display(item.get("mapping_attributions"), "None"),
        )
        for item in selected_claim_crosswalk
    ) or ((
        "No selected claim versions", "Not supplied", "Not supplied", "NOT_APPLICABLE", "None", "None",
    ),)
    sections.append(ReportSection(
        section_id="profile_pillar_mapping",
        title="Pillar Taxonomy and Exact-Version Mapping Register",
        blocks=(
            TableBlock(
                block_id="profile-mapping-summary",
                title="Profile-owned mapping source",
                columns=("Mapping dimension", "Canonical projection"),
                rows=mapping_summary_rows,
                note=display(mapping.get("notice"), "Mapping is sourced from the canonical subject profile service."),
            ),
            TableBlock(
                block_id="profile-pillar-register",
                title="Canonical twelve-pillar profile register",
                columns=("Pillar", "Key", "Claim type", "Pillar title", "Role", "Assessment status"),
                rows=pillar_rows,
                note=(
                    "Pillar entries are reproduced from the existing Institution or Account profile projection. "
                    "A mapped claim version is not a pillar assessment or evidence-sufficiency finding; PTL does not recalculate profile pillars."
                ),
            ),
            TableBlock(
                block_id="profile-selected-claim-crosswalk",
                title="Exact selected claim-version crosswalk",
                columns=("Claim", "Claim type", "Version", "Mapping status", "Mapped pillars", "Attribution"),
                rows=crosswalk_rows,
                note=(
                    "A match requires the exact canonical claim_id and version_number. "
                    "A different version, contextual attribution or absence of a mapping is disclosed explicitly."
                ),
            ),
            CalloutBlock(
                block_id="profile-mapping-boundary",
                title="Profile mapping is not an evidence-sufficiency finding",
                text=(
                    "The crosswalk reports the profile service's explicit mapping only. "
                    "A mapped claim version does not prove that the profile pillar is assessed, verified, "
                    "complete or evidence-sufficient. CROSS_PILLAR_SYNTHESIS is a mapping role, not a profile-wide Trust Intelligence assessment. "
                    "A profile-wide TI result must be independently bound to the exact published profile version before it can be shown. "
                    "Claim-level TI remains bound to its own exact selected claim version; no TI state is inherited across claims."
                ),
                tone="information" if mapping_availability == "AVAILABLE" else "warning",
            ),
        ),
    ))

    # Source-owned profile analytics are displayed only when their own snapshot
    # reconciles to the canonical claim ID, version, type and immutable hash.
    analytics_status_rows: list[tuple[Any, ...]] = []
    analytics_output_rows: list[tuple[Any, ...]] = []
    analytics_graph_rows: list[tuple[Any, ...]] = []
    analytics_evidence_class_rows: list[tuple[Any, ...]] = []
    analytics_coverage_rows: list[tuple[Any, ...]] = []
    analytics_account_context_rows: list[tuple[Any, ...]] = []
    analytics_account_detail_rows: list[tuple[Any, ...]] = []
    analytics_notices: list[str] = []
    for item in profile_analytics[:100]:
        result = _mapping(item)
        claim = _mapping(result.get("claim"))
        provenance = _mapping(result.get("provenance"))
        claim_id, claim_version, claim_type = claim.get("claim_id"), claim.get("version_number"), claim.get("claim_type")
        canonical_hash = str(claim.get("claim_hash") or "").strip().lower()
        source_hash = str(provenance.get("source_claim_hash") or "").strip().lower()
        identity_resolved = (
            isinstance(claim_id, int) and claim_id > 0
            and isinstance(claim_version, int) and claim_version > 0
            and bool(str(claim_type or "").strip())
            and re.fullmatch(r"[0-9a-f]{64}", canonical_hash) is not None
        )
        source_is_exact = (
            identity_resolved
            and provenance.get("provenance_status") == "CURRENT_HASH_MATCH"
            and re.fullmatch(r"[0-9a-f]{64}", source_hash) is not None
            and source_hash == canonical_hash
            and bool(str(provenance.get("composite_snapshot_id") or "").strip())
        )
        availability = str(result.get("availability") or "NOT_ESTABLISHED").strip().upper()
        if availability == "AVAILABLE" and not source_is_exact:
            availability = "UNRESOLVED_MAPPING"
        claim_label = (
            f"{display(claim.get('claim_number') or claim_id)} · v{display(claim_version)}"
            if identity_resolved
            else "Unresolved mapping — exact claim attribution unavailable"
        )
        analytics = _mapping(result.get("analytics")) if source_is_exact and availability == "AVAILABLE" else {}
        das, tps = _mapping(analytics.get("das")), _mapping(analytics.get("tps"))
        analytics_status_rows.append((
            claim_label, display(claim_type), display(availability),
            display(analytics.get("analytics_version")),
            display(das.get("availability"), "Not reported"), display(das.get("output_count")),
            display(tps.get("availability"), "Not reported"),
            display(provenance.get("provenance_status")),
            display(provenance.get("composite_snapshot_id")),
        ))
        outputs = _mapping(das.get("outputs"))
        output_states = _mapping(das.get("output_states"))
        output_metadata = _mapping(das.get("output_metadata"))
        for key, value in list(outputs.items())[:80]:
            meta = _mapping(output_metadata.get(key))
            output_label = str(meta.get("title") or meta.get("label") or format_semantic_label(key))[:180]
            state_label = display(output_states.get(key), "Not classified")
            semantic_key = f"{key} {output_label}".lower()

            if "graph" in semantic_key and isinstance(value, Mapping):
                nodes = value.get("nodes") if isinstance(value.get("nodes"), (list, tuple)) else value.get("vertices")
                edges = value.get("edges") if isinstance(value.get("edges"), (list, tuple)) else value.get("relationships")
                nodes = nodes if isinstance(nodes, (list, tuple)) else ()
                edges = edges if isinstance(edges, (list, tuple)) else ()
                if edges:
                    for edge in edges[:100]:
                        edge_map = _mapping(edge)
                        analytics_graph_rows.append((
                            claim_label, output_label,
                            display(edge_map.get("source")),
                            display(edge_map.get("target")),
                            display(edge_map.get("relationship") or edge_map.get("type")),
                            display(edge_map.get("label")),
                            display(edge_map.get("explicit"), "Not supplied"),
                        ))
                else:
                    analytics_graph_rows.append((
                        claim_label, output_label,
                        f"{len(nodes)} nodes" if nodes else "Node count not supplied",
                        "Edge count not supplied",
                        "Relationship detail not supplied",
                        state_label,
                        "Graph detail not supplied",
                    ))
                continue

            if "evidence_class_profile" in semantic_key or "evidence class profile" in semantic_key:
                class_items = value.get("items") if isinstance(value, Mapping) else value
                class_items = class_items if isinstance(class_items, (list, tuple)) else ()
                for class_item in class_items[:100]:
                    class_map = _mapping(class_item)
                    analytics_evidence_class_rows.append((
                        claim_label, output_label,
                        display(class_map.get("label") or class_map.get("evidence_class") or class_map.get("class")),
                        display(class_map.get("value", class_map.get("count"))),
                        display(class_map.get("observed"), "Not supplied"),
                        state_label,
                    ))
                continue

            if "coverage" in semantic_key and isinstance(value, (Mapping, list, tuple)):
                coverage_items = value.get("observations") if isinstance(value, Mapping) else value
                coverage_items = coverage_items if isinstance(coverage_items, (list, tuple)) else ()
                if coverage_items:
                    for coverage_item in coverage_items[:100]:
                        coverage_map = _mapping(coverage_item)
                        analytics_coverage_rows.append((
                            claim_label, output_label,
                            display(
                                coverage_map.get("label")
                                or coverage_map.get("dimension")
                                or coverage_map.get("evidence_class")
                                or coverage_map.get("metric")
                            ),
                            display(coverage_map.get("coverage", coverage_map.get("value"))),
                            display(coverage_map.get("required"), "Not supplied"),
                            display(coverage_map.get("observed_count", coverage_map.get("observed")), "Not supplied"),
                            display(coverage_map.get("covered"), "Not supplied"),
                        ))
                elif isinstance(value, Mapping):
                    for metric, metric_value in value.items():
                        if isinstance(metric_value, (Mapping, list, tuple)):
                            continue
                        analytics_coverage_rows.append((
                            claim_label, output_label, format_semantic_label(str(metric)),
                            display(metric_value), "Not supplied", "Not supplied", "Not supplied",
                        ))
                continue

            if "account_context" in semantic_key or "account context" in semantic_key:
                context_map = _mapping(value)
                for context_key, context_value in context_map.items():
                    context_label = format_semantic_label(str(context_key))
                    if context_key == "providers" and isinstance(context_value, (list, tuple)):
                        for provider in context_value[:100]:
                            provider_map = _mapping(provider)
                            analytics_account_detail_rows.append((
                                claim_label, output_label, "Provider",
                                display(provider_map.get("provider") or provider_map.get("name")),
                                display(provider_map.get("evidence_count")),
                            ))
                    elif context_key == "evidence_types" and isinstance(context_value, (list, tuple)):
                        for evidence_type in context_value[:100]:
                            evidence_map = _mapping(evidence_type)
                            analytics_account_detail_rows.append((
                                claim_label, output_label, "Evidence type",
                                display(evidence_map.get("evidence_type") or evidence_map.get("type")),
                                display(evidence_map.get("count")),
                            ))
                    elif isinstance(context_value, (str, int, float, bool)) or context_value is None:
                        analytics_account_context_rows.append((
                            claim_label, output_label, context_label, display(context_value),
                        ))
                    elif isinstance(context_value, (list, tuple)):
                        analytics_account_context_rows.append((
                            claim_label, output_label, context_label, display(context_value),
                        ))
                continue

            analytics_output_rows.append((
                claim_label, "DAS", output_label, state_label,
                display(value, "Not supplied", 700), display(meta.get("unit")),
            ))

        # Condense many unavailable domain outputs into one row per source state.
        unavailable_by_state: dict[str, list[str]] = {}
        for key, state in output_states.items():
            if key not in outputs:
                unavailable_by_state.setdefault(str(state or "NOT_REPORTED"), []).append(
                    format_semantic_label(str(key))
                )
        for state, names in sorted(unavailable_by_state.items()):
            analytics_output_rows.append((
                claim_label, "DAS", "Unavailable outputs", display(state),
                f"{len(names)} output(s) not supplied: {', '.join(names[:24])}",
                "Not supplied",
            ))
        metrics = tps.get("metrics") if isinstance(tps.get("metrics"), list) else []
        for metric in metrics[:40]:
            metric_map = _mapping(metric)
            metric_name = (
                metric_map.get("metric_name") or metric_map.get("name")
                or metric_map.get("metric_code") or metric_map.get("metric_id")
                or "Source-reported TPS metric"
            )
            metric_value = metric_map.get("value", metric_map.get("metric_value", metric_map.get("observed_value")))
            analytics_output_rows.append((
                claim_label, "TPS", str(metric_name)[:180],
                display(metric_map.get("state") or metric_map.get("status") or metric_map.get("availability"), "Not classified"),
                display(metric_value, "Not supplied", 700), display(metric_map.get("unit")),
            ))
        performance = _mapping(tps.get("performance"))
        for key, value in list(performance.items())[:40]:
            if value is None or isinstance(value, (Mapping, list, tuple)) or str(key).lower() in {"available", "owner"}:
                continue
            analytics_output_rows.append((
                claim_label, "TPS", format_semantic_label(str(key))[:180],
                display(performance.get("availability"), "Source reported"),
                display(value, "Not supplied", 700), display(performance.get("unit")),
            ))
        if result.get("notice"):
            analytics_notices.append(f"{claim_label}: {display(result.get('notice'), limit=700)}")
        if availability == "UNRESOLVED_MAPPING":
            analytics_notices.append("A profile analytics record was excluded because its exact claim identity and current source hash could not be reconciled.")
        for group_name in ("warnings", "limitations"):
            values = analytics.get(group_name)
            if isinstance(values, list):
                analytics_notices.extend(f"{claim_label}: {display(value, limit=500)}" for value in values[:8])


    analytics_blocks: list[Any] = [
        TableBlock(
            block_id="profile-analytics-status",
            title="Institution and Account profile analytics availability",
            columns=(
                "Claim version", "Claim type", "Availability", "Analytics version",
                "DAS state", "DAS outputs", "TPS state", "Provenance state", "Source snapshot",
            ),
            rows=tuple(analytics_status_rows) or ((
                "No selected claim versions", "Not supplied", "Not requested", "Not supplied",
                "Not requested", "Not supplied", "Not requested", "Not supplied", "Not supplied",
            ),),
            note="Only analytics returned by the existing subject-scoped exact-version profile route are shown. Unmapped claims and unsupported Fund/Strategy adapters remain unavailable.",
        ),
    ]
    if analytics_output_rows:
        analytics_blocks.append(TableBlock(
            block_id="profile-analytics-values",
            title="Source-reported DAS and TPS metrics",
            columns=("Claim version", "Owner", "Output / metric", "Source state", "Source value", "Unit"),
            rows=tuple(analytics_output_rows[:300]),
            note="DAS and TPS own these values. PTL does not recalculate, convert missing values to zero, or promote source-reported metrics to verified facts.",
        ))
    if analytics_graph_rows:
        analytics_blocks.append(TableBlock(
            block_id="profile-analytics-graph-schedule",
            title="Source-reported relationship graph summary",
            columns=("Claim version", "Graph", "Source", "Target", "Relationship", "Label", "Explicit"),
            rows=tuple(analytics_graph_rows[:300]),
            note="Graph entries are source-reported relationships only. A graph edge does not establish a real-world or legally authoritative relationship.",
        ))
    if analytics_evidence_class_rows:
        analytics_blocks.append(TableBlock(
            block_id="profile-analytics-evidence-class-schedule",
            title="Evidence-class profile",
            columns=("Claim version", "Profile", "Evidence class", "Source count", "Observed", "Source state"),
            rows=tuple(analytics_evidence_class_rows[:300]),
            note="Counts and observed flags are source-owned. An unobserved class is not treated as proof that a source record does not exist elsewhere.",
        ))
    if analytics_coverage_rows:
        analytics_blocks.append(TableBlock(
            block_id="profile-analytics-coverage-schedule",
            title="Coverage and requirement schedule",
            columns=("Claim version", "Profile", "Dimension / evidence class", "Coverage / value", "Required", "Observed count", "Covered"),
            rows=tuple(analytics_coverage_rows[:300]),
            note="Coverage values are reported as supplied by DAS. They are not recalculated by PTL and do not independently establish whole-claim sufficiency.",
        ))
    if analytics_account_context_rows:
        analytics_blocks.append(TableBlock(
            block_id="profile-analytics-account-context",
            title="Account scope and context",
            columns=("Claim version", "Context", "Dimension", "Source value"),
            rows=tuple(analytics_account_context_rows[:300]),
            note="Only scalar context fields from the exact-version source projection are shown; detailed identifiers remain subject to source disclosure rules.",
        ))
    if analytics_account_detail_rows:
        analytics_blocks.append(TableBlock(
            block_id="profile-analytics-account-details",
            title="Account context source schedules",
            columns=("Claim version", "Context", "Record type", "Source item", "Source count"),
            rows=tuple(analytics_account_detail_rows[:300]),
            note="Provider and evidence-type populations are source-reported context, not an attestation of an account identity relationship.",
        ))
    unique_analytics_notices = tuple(dict.fromkeys(analytics_notices))
    if unique_analytics_notices:
        analytics_blocks.append(BulletListBlock(
            block_id="profile-analytics-limitations",
            items=unique_analytics_notices[:80],
        ))
    analytics_blocks.append(CalloutBlock(
        block_id="profile-analytics-boundary",
        title="Source ownership and exact-version boundary",
        text=(
            "Profile-linked analytics are requested only after the canonical profile mapping service "
            "confirms the exact claim_id and version_number. The source projection must reconcile to "
            "the current claim hash; PTL does not calculate DAS, TPS or Trust Intelligence scores."
        ),
        tone="information",
    ))
    sections.append(ReportSection(
        section_id="profile_linked_claim_analytics",
        title="Exact-version profile-linked analytical outputs",
        blocks=tuple(analytics_blocks),
    ))

    return sections

def _report_document(*, artifact_id: UUID, artifact_version: int, artifact_type: str, title: str, audience: str, classification: str, subject: str | None, sections: list[ReportSection], source_lineage: dict[str, Any], footer: str, layout_id: str = "institutional_standard") -> ReportDocument:
    report_id = f"ptl-{artifact_id.hex}"
    safe_version = str(artifact_version)
    sources = tuple(SourceReference.model_validate(item) for item in source_lineage.get("sources", []))
    methods = tuple(MethodReference.model_validate(item) for item in source_lineage.get("methods", []))
    lineage = SourceLineage(
        snapshot_ref=str(source_lineage["snapshot_ref"]),
        snapshot_sha256=str(source_lineage["snapshot_sha256"]),
        captured_at=datetime.now(timezone.utc),
        sources=sources,
        methods=methods,
        scope_statement=source_lineage.get("scope_statement"),
        limitations=tuple(source_lineage.get("limitations") or ()),
    )
    metadata = ReportMetadata(
        report_id=report_id,
        report_type=artifact_type,
        domain="PUBLIC_TRUST_LAYER",
        title=title,
        version=safe_version,
        issuer="Trading Truth Layer",
        subject=subject,
        generated_by="PTL artifact service",
        classification=ReportClassification(classification),
        intended_audience=ReportAudience(audience),
        purpose="Internal Artifact Preview",
        confidentiality_label="INTERNAL PREVIEW — NOT PUBLISHED",
        tags=("PTL", "INTERNAL_PREVIEW", artifact_type),
    )
    return ReportDocument(
        metadata=metadata,
        source_lineage=lineage,
        layout_id=layout_id,
        layout_version=LAYOUTS[layout_id].layout_version,
        sections=tuple(sections),
        include_cover=True,
        include_contents=True,
        footer_note=footer,
    )


def _publication_readiness(row: PTLArtifactV2) -> dict[str, Any]:
    """Describe source-specific report-publication readiness without granting access."""
    artifact_type = str(row.artifact_type or "").strip().upper()
    metadata = _mapping(row.artifact_metadata_json)
    binding = metadata.get("public_report_verification_v2")
    if not isinstance(binding, Mapping):
        binding = {}

    report_id = str(binding.get("report_id") or "").strip()
    locator_valid = bool(
        str(binding.get("status") or "").strip().upper() == "PENDING_PUBLICATION"
        and str(binding.get("qr_role") or "").strip().upper() == "PUBLIC_REPORT_VERIFICATION_LOCATOR_V2"
        and re.fullmatch(r"RPT2-[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", report_id)
        and str(binding.get("verification_path") or "") == f"/verify/report/{report_id}"
    )
    aiv2_hash = str(getattr(row, "integrity_manifest_sha256", "") or "").strip().lower()
    aiv2_linked = bool(
        getattr(row, "integrity_artifact_id", None)
        and getattr(row, "integrity_artifact_version", None)
        and int(getattr(row, "integrity_artifact_version", 0) or 0) == int(row.artifact_version)
        and re.fullmatch(r"[0-9a-f]{64}", aiv2_hash)
    )

    blockers: list[str] = []
    handoff_id: str | None = None
    if artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":
        adapter_supported = True
        if not locator_valid:
            blockers.append("Generate a new immutable version with a valid RPT2 publication locator.")
        if not aiv2_linked:
            blockers.append("The exact artifact version is not linked to an AIV2 registration.")
        candidate = locator_valid and aiv2_linked
    elif artifact_type == "INVESTIGATION_REPORT_PROJECTION":
        adapter_supported = True
        handoff_id = str(metadata.get("handoff_id") or "").strip() or None
        if not locator_valid:
            blockers.append("Generate a new immutable IIS projection with a valid RPT2 publication locator.")
        if not aiv2_linked:
            blockers.append("The exact IIS projection is not linked to an AIV2 registration.")
        if not handoff_id or not handoff_id.startswith("IIS-RPT-DIST-"):
            blockers.append("An accepted IIS-to-PTL report handoff is required.")
        candidate = locator_valid and aiv2_linked and bool(handoff_id and handoff_id.startswith("IIS-RPT-DIST-"))
    elif artifact_type in {"VERIFICATION_CERTIFICATE", "INSTITUTIONAL_CLAIM_REPORT"}:
        adapter_supported = False
        candidate = False
        blockers.extend([
            "A claim-specific report-publication source adapter is not yet implemented.",
            "The exact claim version requires a report-level RPT2 identity before it can enter this review workflow.",
        ])
        if not aiv2_linked:
            blockers.append("The exact artifact version is not linked to an AIV2 registration.")
    elif artifact_type == "EVIDENCE_BUNDLE":
        adapter_supported = False
        candidate = False
        blockers.extend([
            "Evidence Bundles are private packages, not public report-summary records.",
            "A package-specific manifest, AIV2 registration and recipient file-access grant are required.",
        ])
        if not aiv2_linked:
            blockers.append("The exact package version is not linked to an AIV2 registration.")
    else:
        adapter_supported = False
        candidate = False
        blockers.append("This artifact type is not supported by PTL report publication.")

    return {
        "source_adapter_supported": adapter_supported,
        "rpt2_locator_status": "PENDING_PUBLICATION" if locator_valid else ("INVALID" if binding else "MISSING"),
        "aiv2_link_present": aiv2_linked,
        "candidate_for_review": bool(candidate),
        "handoff_id": handoff_id,
        "public_summary_only": True,
        "pdf_file_access_authorized": False,
        "blockers": blockers,
    }


def _serialize(row: PTLArtifactV2, *, include_lineage: bool = True) -> dict[str, Any]:
    result = {
        "artifact_id": str(row.artifact_id),
        "artifact_version": int(row.artifact_version),
        "artifact_type": row.artifact_type,
        "title": row.title,
        "classification": row.classification,
        "intended_audience": row.intended_audience,
        "purpose_code": row.purpose_code,
        "artifact_status": row.artifact_status,
        "file_name": row.file_name,
        "media_type": row.media_type,
        "content_sha256": row.content_sha256,
        "byte_length": int(row.byte_length),
        "render_input_sha256": row.render_input_sha256,
        "renderer": _json_safe(row.renderer_json or {}),
        "publication_authorized": False,
        "external_access_enabled": False,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "download_available": True,
        "version_relationship": _json_safe(_mapping(row.artifact_metadata_json).get("version_relationship") or {"kind": "INITIAL_VERSION", "predecessor_version": None}),
    }
    if getattr(row, "integrity_artifact_id", None) is not None:
        result["integrity"] = {
            "artifact_id": str(row.integrity_artifact_id),
            "artifact_version": int(row.integrity_artifact_version),
            "manifest_sha256": str(row.integrity_manifest_sha256).strip().lower(),
            "signing_key_id": str(row.integrity_signing_key_id),
        }
    else:
        result["integrity"] = None
    result["publication_readiness"] = _publication_readiness(row)
    if include_lineage:
        lineage = _mapping(row.source_lineage_json)
        result["source_summary"] = {
            "source_count": len(lineage.get("sources") or []),
            "method_count": len(lineage.get("methods") or []),
            "source_domains": sorted({str(item.get("source_domain")) for item in (lineage.get("sources") or []) if isinstance(item, Mapping) and item.get("source_domain")}),
            "limitations": list(lineage.get("limitations") or [])[:20],
        }
        result["scope"] = _json_safe(row.scope_json or {})

    return result


# PTL_ARTIFACT_COMMIT_BOUNDARY_FIX_1_0_0
def _commit_artifact_response(
    db: Session,
    row: PTLArtifactV2,
    *,
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int,
    artifact_type: str,
    commit_state: dict[str, bool],
    request_started: float | None = None,
    before_commit: Any | None = None,
    after_commit: Any | None = None,
    on_commit_failure: Any | None = None,
) -> dict[str, Any]:
    # Prepare the API payload before commit and mark the uncertain commit boundary.
    log_context = {
        "workspace_id": int(workspace_id),
        "artifact_id": str(artifact_id),
        "artifact_version": int(artifact_version),
        "artifact_type": str(artifact_type),
    }

    prepare_started = perf_counter()
    _logger.info(
        "PTL_ARTIFACT_STAGE",
        extra={**log_context, "ptl_stage": "database_flush_started"},
    )
    db.flush()
    db.refresh(row)
    response_payload = _serialize(row)
    _log_ptl_performance("artifact.db_flush_refresh_response_prepare", prepare_started, **log_context)

    _logger.info(
        "PTL_ARTIFACT_STAGE",
        extra={**log_context, "ptl_stage": "response_prepared"},
    )

    # A failed commit can have an uncertain outcome. Preserve stored bytes from here onward.
    commit_state["attempted"] = True
    commit_started = perf_counter()
    _logger.info(
        "PTL_ARTIFACT_STAGE",
        extra={**log_context, "ptl_stage": "database_commit_started"},
    )
    prepared_commit_value = None
    try:
        if before_commit is not None:
            prepared_commit_value = before_commit()
        db.commit()
    except Exception:
        if on_commit_failure is not None:
            try:
                on_commit_failure()
            except Exception:
                _logger.exception("PTL_AUTOMATIC_ARTIFACT_PROOF_PREPARED_TRANSACTION_ROLLBACK_FAILED")
        raise
    _logger.info(
        "PTL_ARTIFACT_STAGE",
        extra={**log_context, "ptl_stage": "database_commit_succeeded"},
    )
    _log_ptl_performance("artifact.db_commit", commit_started, **log_context)
    if after_commit is not None:
        try:
            response_payload["public_artifact_proof"] = after_commit(prepared_commit_value)
        except Exception as exc:
            # The Production PTL row and AIV2 registration are already committed.
            # Do not report generation as failed or attempt destructive rollback;
            # the persisted opaque reference permits an authorized idempotent retry.
            _logger.exception(
                "PTL_AUTOMATIC_ARTIFACT_PROOF_ENROLLMENT_PENDING",
                extra={**log_context, "ptl_stage": "automatic_proof_enrollment_failed", "error_type": type(exc).__name__},
            )
            response_payload["public_artifact_proof"] = {
                "status": "PENDING",
                "verification_path": None,
                "retry_required": True,
            }
    if request_started is not None:
        _log_ptl_performance("artifact.service_total", request_started, **log_context)
    return response_payload


def _cleanup_artifact_only_before_commit(
    storage_key: str | None,
    *,
    commit_attempted: bool,
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int,
    artifact_type: str,
) -> None:
    # Delete a PTL-local object only when the DB commit has not been attempted.
    if not storage_key:
        return

    log_context = {
        "workspace_id": int(workspace_id),
        "artifact_id": str(artifact_id),
        "artifact_version": int(artifact_version),
        "artifact_type": str(artifact_type),
    }

    if commit_attempted:
        _logger.warning(
            "PTL_ARTIFACT_STORAGE_CLEANUP_SKIPPED",
            extra={**log_context, "ptl_stage": "cleanup_skipped_commit_outcome_uncertain"},
        )
        return

    try:
        _delete_uncommitted_legacy_artifact(storage_key)
        _logger.info(
            "PTL_ARTIFACT_STORAGE_CLEANED",
            extra={**log_context, "ptl_stage": "precommit_storage_cleanup_succeeded"},
        )
    except Exception:
        _logger.exception(
            "PTL_ARTIFACT_STORAGE_CLEANUP_FAILED",
            extra={**log_context, "ptl_stage": "precommit_storage_cleanup_failed"},
        )


@ptl_features_required('feature.public_trust.page.institutional_reports_certificates_evidence_packages.access')
def list_artifacts(db: Session, *, workspace_id: int, page: int = 1, page_size: int = 25, artifact_type: str | None = None) -> dict[str, Any]:
    if page < 1 or page_size < 1 or page_size > 100:
        raise PTLArtifactValidationError("Page must be positive and page size must be between 1 and 100.")
    query = db.query(PTLArtifactV2).filter(PTLArtifactV2.workspace_id == workspace_id)
    if artifact_type:
        normalized = str(artifact_type).strip().upper()
        if normalized not in _ALLOWED_TYPES:
            raise PTLArtifactValidationError("Unsupported PTL artifact type.")
        query = query.filter(PTLArtifactV2.artifact_type == normalized)
    # Revalidate restricted IIS sources before exposing even artifact-register
    # metadata. Expired/revoked/changed handoffs are omitted, not merely blocked
    # at download time. PTL artifact volume is expected to remain bounded; this
    # scan avoids leaking stale restricted titles/counts through pagination.
    all_rows = query.order_by(
        PTLArtifactV2.created_at.desc(),
        PTLArtifactV2.artifact_id,
        PTLArtifactV2.artifact_version.desc(),
    ).all()
    visible_rows: list[PTLArtifactV2] = []
    for row in all_rows:
        try:
            _revalidate_restricted_sources(db, workspace_id=workspace_id, row=row)
        except PTLArtifactNotFound:
            continue
        visible_rows.append(row)
    total = len(visible_rows)
    start = (page - 1) * page_size
    rows = visible_rows[start : start + page_size]
    return {"items": [_serialize(row) for row in rows], "page": page, "page_size": page_size, "total": total, "has_more": start + page_size < total, "publication_performed": False}


def _revalidate_restricted_sources(db: Session, *, workspace_id: int, row: PTLArtifactV2) -> None:
    """Recheck IIS grant and disclosure integrity at every access to dependent artifacts."""
    metadata = _mapping(row.artifact_metadata_json)
    if row.artifact_type == "INVESTIGATION_REPORT_PROJECTION":
        handoff_id = str(metadata.get("handoff_id") or "")
        if not handoff_id:
            raise PTLArtifactNotFound("The restricted investigation artifact is no longer available.")
        try:
            current = get_ptl_iis_disclosure_handoff(db, workspace_id=workspace_id, handoff_id=handoff_id)
        except (PTLIISHandoffNotFound, PTLIISHandoffIntegrityNotEstablished, PTLIISHandoffSourceUnavailable) as exc:
            raise PTLArtifactNotFound("The underlying IIS disclosure grant or integrity state is no longer valid.") from exc
        report = _mapping(current.get("report"))
        expected_integrity = _mapping(metadata.get("integrity"))
        if (
            current.get("publication_authorized") is not False
            or current.get("public_url_created") is not False
            or int(report.get("version_number") or 0) != int(metadata.get("source_report_version") or 0)
            or str(report.get("disclosure_layer") or "") != str(metadata.get("disclosure_layer") or "")
            or dict(_mapping(current.get("integrity"))) != dict(expected_integrity)
        ):
            raise PTLArtifactNotFound("The underlying IIS disclosure projection changed; this artifact is withheld pending regeneration.")
    elif row.artifact_type == "EVIDENCE_BUNDLE":
        refs = metadata.get("included_artifact_refs") or []
        for ref in refs:
            item = _mapping(ref)
            try:
                child_id = UUID(str(item.get("artifact_id")))
                child_version = int(item.get("artifact_version"))
            except (TypeError, ValueError):
                raise PTLArtifactNotFound("The evidence bundle source manifest is invalid.")
            child = db.query(PTLArtifactV2).filter(
                PTLArtifactV2.workspace_id == workspace_id,
                PTLArtifactV2.artifact_id == child_id,
                PTLArtifactV2.artifact_version == child_version,
            ).first()
            if child is None:
                raise PTLArtifactNotFound("An underlying artifact is no longer available.")
            _revalidate_restricted_sources(db, workspace_id=workspace_id, row=child)


@ptl_features_required('feature.public_trust.page.institutional_reports_certificates_evidence_packages.access')
def get_artifact(db: Session, *, workspace_id: int, artifact_id: UUID, artifact_version: int | None = None) -> dict[str, Any]:
    query = db.query(PTLArtifactV2).filter(PTLArtifactV2.workspace_id == workspace_id, PTLArtifactV2.artifact_id == artifact_id)
    if artifact_version is not None:
        query = query.filter(PTLArtifactV2.artifact_version == artifact_version)
    row = query.order_by(PTLArtifactV2.artifact_version.desc()).first()
    if row is None:
        raise PTLArtifactNotFound("PTL artifact not found.")
    _revalidate_restricted_sources(db, workspace_id=workspace_id, row=row)
    return _serialize(row)


@ptl_features_required('feature.public_trust.page.institutional_reports_certificates_evidence_packages.access')
def load_artifact_bytes(db: Session, *, workspace_id: int, artifact_id: UUID, artifact_version: int | None = None, actor_user_id: int | None = None) -> tuple[dict[str, Any], bytes]:
    query = db.query(PTLArtifactV2).filter(PTLArtifactV2.workspace_id == workspace_id, PTLArtifactV2.artifact_id == artifact_id)
    if artifact_version is not None:
        query = query.filter(PTLArtifactV2.artifact_version == artifact_version)
    row = query.order_by(PTLArtifactV2.artifact_version.desc()).first()
    if row is None:
        raise PTLArtifactNotFound("PTL artifact not found.")
    _revalidate_restricted_sources(db, workspace_id=workspace_id, row=row)
    try:
        content = read_ptl_artifact_bytes(
            row.storage_key,
            workspace_id=workspace_id,
            session=db,
            legacy_storage=_storage(),
        )
    except (FileNotFoundError, PTLArtifactIntegrityError) as exc:
        raise PTLArtifactSourceUnavailable(
            "The private PTL artifact file is unavailable through its authorized storage path."
        ) from exc
    if _sha256(content) != str(row.content_sha256).lower() or len(content) != int(row.byte_length):
        raise PTLArtifactSourceUnavailable("The stored PTL artifact failed its SHA-256 or byte-length integrity check.")
    if row.artifact_type in {"VERIFICATION_CERTIFICATE", "INSTITUTIONAL_CLAIM_REPORT", "ALLOCATOR_DUE_DILIGENCE_REPORT"}:
        metadata = _mapping(row.artifact_metadata_json)
        reference = metadata.get("public_artifact_proof_reference_id")
        if reference:
            try:
                runtime = resolve_ptl_runtime_for_registration(db, workspace_id)
                if runtime is None or runtime.integrity_session is None:
                    raise PTLArtifactSourceUnavailable("The request has no bound AIV2 runtime for proof retry.")
                attach_verified_workspace_rls_context(db, runtime.integrity_session, workspace_id=workspace_id)
                ensure_public_artifact_verification(
                    db,
                    integrity_session=runtime.integrity_session,
                    workspace_id=workspace_id,
                    ptl_artifact_id=row.artifact_id,
                    ptl_artifact_version=int(row.artifact_version),
                    actor_user_id=int(actor_user_id or row.created_by_user_id),
                    verification_id=str(reference),
                )
            except Exception as exc:
                # Public proof authorization is deliberately separate from the
                # user's private artifact-download entitlement. Keep the already
                # hash-validated private PDF downloadable; log the proof retry
                # failure and leave the QR proof unavailable until reconciled.
                _logger.warning(
                    "PTL_AUTOMATIC_ARTIFACT_PROOF_RETRY_PENDING",
                    extra={
                        "workspace_id": int(workspace_id),
                        "artifact_id": str(artifact_id),
                        "artifact_version": int(row.artifact_version),
                        "error_type": type(exc).__name__,
                    },
                    exc_info=True,
                )
    if actor_user_id is not None:
        _record_audit(db, workspace_id=workspace_id, actor_user_id=actor_user_id, artifact_id=artifact_id, artifact_version=int(row.artifact_version), event_type="PTL_ARTIFACT_DOWNLOADED")
        db.commit()
    return _serialize(row), content



def load_recipient_artifact_bytes(
    db: Session,
    *,
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int,
    integrity_session: Session,
    shared_store: Any | None = None,
) -> tuple[dict[str, Any], bytes]:
    """Read one exact allocator-scoped private artifact for a redeemed recipient grant.

    This path intentionally does not use the authenticated-member download
    entitlement. The caller must first redeem a valid recipient-specific
    one-time capability in the same DB transaction and must commit only after
    these bytes pass all scope, source and digest checks.
    """
    require_workspace_public_trust_preference(db, workspace_id=workspace_id, preference="registered_recipient_file_distribution")
    row = (
        db.query(PTLArtifactV2)
        .filter(
            PTLArtifactV2.workspace_id == int(workspace_id),
            PTLArtifactV2.artifact_id == artifact_id,
            PTLArtifactV2.artifact_version == int(artifact_version),
        )
        .first()
    )
    if row is None:
        raise PTLArtifactNotFound("PTL artifact not found.")
    if row.artifact_type not in {"ALLOCATOR_DUE_DILIGENCE_REPORT", "EVIDENCE_BUNDLE"}:
        raise PTLArtifactNotFound("This artifact type is not eligible for recipient file access.")
    if (
        row.intended_audience != "ALLOCATOR"
        or row.purpose_code != "ALLOCATOR_DUE_DILIGENCE"
        or row.classification not in {"CONFIDENTIAL", "RESTRICTED"}
        or row.artifact_status != "GENERATED_INTERNAL_PREVIEW"
        or row.publication_authorized is not False
        or row.external_access_enabled is not False
    ):
        raise PTLArtifactNotFound("This exact artifact version is not approved for allocator recipient file access.")

    # AIV2 signature/trust verification is independent of the private object
    # hash check below. Recipient downloads require both to succeed.
    if (
        row.integrity_artifact_id is None
        or row.integrity_artifact_version is None
        or not re.fullmatch(r"[0-9a-f]{64}", str(row.integrity_manifest_sha256 or "").lower())
    ):
        raise PTLArtifactSourceUnavailable("The exact PTL artifact version has no complete AIV2 registration link.")
    try:
        integrity = verify_registered_artifact(
            integrity_session,
            workspace_id=int(workspace_id),
            artifact_id=str(row.integrity_artifact_id),
            artifact_version=int(row.integrity_artifact_version),
            expected_manifest_sha256=str(row.integrity_manifest_sha256).lower(),
            expected_fields={
                "artifact_version": int(row.integrity_artifact_version),
                "producer_domain": "PUBLIC_TRUST_LAYER",
                "producer_kind": str(row.artifact_type or "").upper(),
                "producer_artifact_ref": str(row.artifact_id),
                "producer_version": "PTL_ARTIFACT_SERVICE/1.0.0",
                "artifact_role": "PTL_INTERNAL_ARTIFACT",
                "classification": str(row.classification or "").upper(),
                "file_name": str(row.file_name or ""),
                "media_type": str(row.media_type or "").lower(),
                "byte_length": int(row.byte_length),
                "content_sha256": str(row.content_sha256 or "").lower(),
            },
        )
    except ArtifactIntegrityVerificationError as exc:
        raise PTLArtifactSourceUnavailable(
            "The exact PTL artifact version failed AIV2 signature or manifest verification."
        ) from exc
    if (
        integrity.get("verification_status") != "VERIFIED"
        or integrity.get("signature_valid") is not True
        or integrity.get("signing_key_trusted_at_issuance") is not True
        or str(integrity.get("manifest_sha256") or "").lower() != str(row.integrity_manifest_sha256).lower()
        or str(integrity.get("content_sha256") or "").lower() != str(row.content_sha256).lower()
        or int(integrity.get("byte_length") or -1) != int(row.byte_length)
    ):
        raise PTLArtifactSourceUnavailable("The PTL artifact does not reconcile to a trusted AIV2 signature.")
    if row.artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":
        if row.media_type != "application/pdf" or not str(row.file_name or "").lower().endswith(".pdf"):
            raise PTLArtifactNotFound("The requested due-diligence artifact is not a PDF.")
    elif row.media_type != "application/zip" or not str(row.file_name or "").lower().endswith(".zip"):
        raise PTLArtifactNotFound("The requested Evidence Bundle is not a ZIP package.")
    else:
        bundle_metadata = _mapping(row.artifact_metadata_json)
        if bundle_metadata.get("recipient_access_ready") is not True:
            raise PTLArtifactNotFound("This Evidence Bundle was not generated as an allocator recipient-ready package.")

    # Revalidate the underlying evidence/source relationships on every request.
    _revalidate_restricted_sources(db, workspace_id=workspace_id, row=row)
    try:
        if is_shared_ptl_pointer(str(row.storage_key or "")):
            if shared_store is None:
                raise PTLArtifactSourceUnavailable(
                    "The configured shared immutable storage provider is unavailable for this recipient download."
                )
            from app.services.artifact_integrity_v2.storage_adapter import ContentAddressedArtifactStorage
            reader = ContentAddressedArtifactStorage(int(workspace_id), shared_store)
            content = reader.get(str(row.storage_key))
        else:
            # Historical PTL objects use the existing private local storage adapter.
            content = _storage().get(str(row.storage_key))
    except PTLArtifactSourceUnavailable:
        raise
    except Exception as exc:
        raise PTLArtifactSourceUnavailable(
            "The private PTL artifact file is unavailable through its authorized storage path."
        ) from exc

    if not isinstance(content, bytes) or not content:
        raise PTLArtifactSourceUnavailable("The stored PTL artifact is empty or unavailable.")
    if _sha256(content) != str(row.content_sha256).lower() or len(content) != int(row.byte_length):
        raise PTLArtifactSourceUnavailable(
            "The stored PTL artifact failed its SHA-256 or byte-length integrity check."
        )
    if row.artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT" and not content.startswith(b"%PDF-"):
        raise PTLArtifactSourceUnavailable("The stored due-diligence report is not a valid PDF payload.")
    if row.artifact_type == "EVIDENCE_BUNDLE" and not content.startswith(b"PK"):
        raise PTLArtifactSourceUnavailable("The stored Evidence Bundle is not a valid ZIP payload.")
    return _serialize(row), content


def _build_claim_report(*, db: Session, ucs: ClaimOperationsService, workspace_id: int, claim_ref: Any, artifact_type: str, artifact_id: UUID, artifact_version: int, title_override: str | None = None) -> tuple[ReportDocument, dict[str, Any], dict[str, Any], str]:
    """Compose the exact selected claim report; certificates remain verification-focused."""
    context = _clean_source_claim(
        db=db, ucs=ucs, workspace_id=workspace_id,
        claim_id=int(claim_ref.claim_id), version_number=int(claim_ref.version_number),
    )
    claim = _mapping(context["public_claim"])
    verification = _mapping(claim.get("verification"))
    if artifact_type == "VERIFICATION_CERTIFICATE" and (
        not verification.get("available") or not verification.get("certificate_id")
    ):
        raise PTLArtifactSourceUnavailable(
            "A claim-specific verification certificate requires an addressable canonical TVS verification record."
        )

    expanded = artifact_type == "INSTITUTIONAL_CLAIM_REPORT"
    if expanded:
        _load_enrichment(db, ucs=ucs, workspace_id=workspace_id, context=context)

    title = title_override or (
        f"Verification Certificate — {context['claim_name']}"
        if artifact_type == "VERIFICATION_CERTIFICATE"
        else f"Institutional Claim Report — {context['claim_name']}"
    )
    limitations = list(verification.get("limitations") or [])[:20]
    sources = [{
        "source_ref": f"Canonical claim {context.get('claim_number') or context['claim_id']} · version {context['version_number']}",
        "source_domain": "CLAIM_OPERATIONS_UCS",
        "object_type": "LOCKED_PUBLIC_CLAIM_VERSION",
        "source_version": str(context["version_number"]),
        "source_snapshot_ref": str(context["canonical_snapshot_ref"]),
        "content_sha256": context.get("claim_hash"),
        "scope": f"{context['scope'].get('period_start') or 'start not supplied'} to {context['scope'].get('period_end') or 'end not supplied'}",
        "relationship": "DEFINES_CLAIM_SCOPE",
        "captured_at": datetime.now(timezone.utc),
    }]
    if verification.get("available") is True and verification.get("certificate_id"):
        sources.append({
            "source_ref": f"TVS certificate {verification['certificate_id']}",
            "source_domain": "TVS",
            "object_type": "CANONICAL_VERIFICATION_RESULT",
            "source_version": str(verification.get("version") or "Not supplied"),
            "source_snapshot_ref": None,
            "content_sha256": None,
            "scope": "Exact locked claim version and stated period",
            "relationship": "VERIFIES_CLAIM_VERSION",
            "captured_at": datetime.now(timezone.utc),
        })

    methods = []
    method = _mapping(context.get("method"))
    if method.get("engine") and method.get("version"):
        methods.append({
            "method_ref": f"{method['engine']}:{method['version']}",
            "method_name": str(method["engine"]),
            "method_version": str(method["version"]),
            "description": "Canonical method metadata supplied by the exact Claim Operations claim version.",
        })

    if expanded:
        cei = _mapping(context.get("claim_evidence_intelligence_detail"))
        cei_snapshot = _mapping(cei.get("snapshot"))
        cei_source_hash = str(cei_snapshot.get("source_claim_hash") or "").strip().lower()
        canonical_claim_hash = str(context.get("claim_hash") or "").strip().lower()
        if (
            cei.get("availability") == "AVAILABLE"
            and cei_snapshot.get("provenance_status") == "CURRENT_HASH_MATCH"
            and re.fullmatch(r"[0-9a-f]{64}", cei_source_hash)
            and cei_source_hash == canonical_claim_hash
        ):
            sources.append({
                "source_ref": f"CEI revision {cei_snapshot.get('snapshot_revision_id') or 'not supplied'}",
                "source_domain": "CLAIM_OPERATIONS_CEI",
                "object_type": "CURRENT_HASH_MATCHED_CEI_PROJECTION",
                "source_version": str(cei_snapshot.get("schema_version") or "1.8.0"),
                "source_snapshot_ref": str(cei_snapshot.get("composite_snapshot_id") or context["canonical_snapshot_ref"]),
                "content_sha256": cei_source_hash,
                "scope": f"Exact claim {context['claim_id']} version {context['version_number']}",
                "relationship": "SUPPLIES_CLAIM_SPECIFIC_ANALYSIS",
                "captured_at": datetime.now(timezone.utc),
            })
        ti = _mapping(context.get("trust_intelligence"))
        ti_assessment = _mapping(ti.get("assessment"))
        if ti_assessment.get("state_id"):
            sources.append({
                "source_ref": f"TI state {ti_assessment['state_id']}",
                "source_domain": "TRUST_INTELLIGENCE",
                "object_type": "CANONICAL_TI_STATE_PROJECTION",
                "source_version": str(ti_assessment.get("methodology_version") or "Not supplied"),
                "source_snapshot_ref": str(ti_assessment["state_id"]),
                "content_sha256": None,
                "scope": f"Exact claim {context['claim_id']} version {context['version_number']}",
                "relationship": "SUPPLIES_TI_STATE_CONTEXT",
                "captured_at": datetime.now(timezone.utc),
            })

    render_snapshot = {
        "artifact_type": artifact_type,
        "claim": context,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    snapshot_hash = _sha256(_canonical_json(render_snapshot))
    lineage = {
        "snapshot_ref": f"PTL_RENDER_INPUT:{artifact_id}:v{artifact_version}",
        "snapshot_sha256": snapshot_hash,
        "scope_statement": (
            "This report is bound to the selected locked/public UCS claim version. "
            "The declared claim scope and observed evidence scope remain distinct. "
            "The report is not a PTL Profile publication."
        ),
        "sources": _json_safe(sources),
        "methods": _json_safe(methods),
        "limitations": limitations + [
            "PTL artifact generation is not a PTL Profile publication, report publication or external disclosure authorization."
        ],
        "internal_source_refs": {
            "workspace_id": workspace_id,
            "claim_id": context["claim_id"],
            "version_number": context["version_number"],
            "ucs_snapshot_ref": context["canonical_snapshot_ref"],
            **({"verification_certificate_id": str(verification["certificate_id"])}
               if verification.get("available") is True and verification.get("certificate_id") else {}),
        },
    }

    if expanded:
        sections = _claim_sections(
            context,
            include_evidence=True,
            include_ti=True,
            include_history=True,
            include_analytics=True,
        )
        layout_id = "technical_report"
    else:
        sections = _claim_sections(context, include_evidence=True)
        layout_id = "executive_brief"

    document = _report_document(
        artifact_id=artifact_id,
        artifact_version=artifact_version,
        artifact_type=artifact_type,
        title=title,
        audience="ALLOCATOR",
        classification="CONFIDENTIAL",
        subject=context["claim_name"],
        sections=sections,
        source_lineage=lineage,
        footer="INTERNAL PREVIEW — NOT PUBLISHED — NO EXTERNAL ACCESS",
        layout_id=layout_id,
    )
    scope_json = {
        "claim_number": context.get("claim_number"),
        "claim_type": context.get("claim_type"),
        "canonical_pillar_number": context.get("pillar_number"),
        "claim_version": context.get("version_number"),
        "period_start": context["scope"].get("period_start"),
        "period_end": context["scope"].get("period_end"),
        "subject_linkage": "NOT_INFERRED_BY_PTL",
    }
    metadata = {
        "report_product_class": "PTL_REPORT",
        "profile_publication_is_separate": True,
        "claim_reference": {
            "claim_id": context["claim_id"],
            "claim_number": context.get("claim_number"),
            "version_number": context["version_number"],
            "claim_hash": context.get("claim_hash"),
        },
        "public_record_id": claim.get("public_record_id"),
        "certificate_id": verification.get("certificate_id"),
        "canonical_snapshot_ref": context["canonical_snapshot_ref"],
        "verification_state": verification.get("state"),
        "verification_band": verification.get("band"),
        "cei_availability": _mapping(context.get("claim_evidence_intelligence_detail")).get("availability", "NOT_REQUESTED"),
        "issued_for": "INTERNAL_REVIEW_PREVIEW_ONLY",
    }
    return document, lineage, scope_json, title



def _build_allocator_report(*, db: Session, ucs: ClaimOperationsService, workspace_id: int, payload: PTLArtifactCreate, artifact_id: UUID, artifact_version: int) -> tuple[ReportDocument, dict[str, Any], dict[str, Any], str]:
    allocator_build_started = perf_counter()
    subject_started = perf_counter()
    subject = db.query(PTLSubjectV2).filter(
        PTLSubjectV2.workspace_id == workspace_id,
        PTLSubjectV2.subject_id == payload.subject_id,
    ).first()
    _log_ptl_performance("allocator.subject_lookup", subject_started, workspace_id=workspace_id)
    if subject is None or subject.profile_status != "ACTIVE":
        raise PTLArtifactNotFound("An active PTL institution, fund or strategy subject is required for an allocator report.")
    subject_data = {
        "subject_id": subject.subject_id,
        "subject_type": subject.subject_type,
        "subject_code": subject.subject_code,
        "display_name": subject.display_name,
        "legal_name": subject.legal_name,
        "jurisdiction": subject.jurisdiction,
        "version": subject.version,
        "profile_status": subject.profile_status,
        "description": subject.description,
    }

    # Use existing profile-owned services. These reads do not amend profile
    # records, materialize claims, or transition either publication lifecycle.
    mapping_context = _profile_claim_mapping_context(
        db, ucs=ucs, workspace_id=workspace_id, subject=subject,
    )
    publication_context = _profile_publication_context(
        db, workspace_id=workspace_id, subject=subject,
    )
    subject_relationships = _explicit_subject_relationships(
        db, workspace_id=workspace_id, subject=subject,
    )

    contexts = []
    for item in payload.claims:
        claim_started = perf_counter()
        context = _clean_source_claim(
            db=db,
            ucs=ucs,
            workspace_id=workspace_id,
            claim_id=item.claim_id,
            version_number=item.version_number,
        )
        contexts.append(context)
        _log_ptl_performance(
            "allocator.selected_claim_source",
            claim_started,
            workspace_id=workspace_id,
            claim_id=int(item.claim_id),
            version_number=int(item.version_number),
        )

    for context in contexts:
        enrichment_started = perf_counter()
        _load_enrichment(db, ucs=ucs, workspace_id=workspace_id, context=context)
        _log_ptl_performance(
            "allocator.claim_enrichment_total",
            enrichment_started,
            workspace_id=workspace_id,
            claim_id=int(context["claim_id"]),
            version_number=int(context["version_number"]),
        )

    selected_claims = []
    for context in contexts:
        public_claim = _mapping(context.get("public_claim"))
        definition = _mapping(public_claim.get("claim"))
        selected_claims.append({
            "claim_id": int(context["claim_id"]),
            "claim_number": context.get("claim_number") or definition.get("claim_number"),
            "claim_type": definition.get("claim_type") or context.get("claim_type"),
            "name": definition.get("name") or context.get("claim_name"),
            "version_number": int(context["version_number"]),
        })
    selected_claim_crosswalk = _profile_mapping_crosswalk(selected_claims, mapping_context)

    profile_analytics = []
    for context in contexts:
        analytics_started = perf_counter()
        analytics_result = _load_subject_claim_analytics(
            db,
            ucs=ucs,
            workspace_id=workspace_id,
            subject=subject,
            mapping_context=mapping_context,
            claim={
                "claim_id": int(context["claim_id"]),
                "version_number": int(context["version_number"]),
                "claim_number": _mapping(_mapping(context.get("public_claim")).get("claim")).get("claim_number") or context.get("claim_number"),
                "claim_type": _mapping(_mapping(context.get("public_claim")).get("claim")).get("claim_type") or context.get("claim_type"),
                "claim_hash": context.get("claim_hash"),
            },
        )
        profile_analytics.append(analytics_result)
        _log_ptl_performance(
            "allocator.profile_claim_analytics",
            analytics_started,
            workspace_id=workspace_id,
            claim_id=int(context["claim_id"]),
            version_number=int(context["version_number"]),
            availability=str(analytics_result.get("availability") or "NOT_ESTABLISHED"),
        )

    def _has_current_claim_hash_projection(context: Mapping[str, Any], projection_key: str) -> bool:
        projection = _mapping(context.get(projection_key))
        snapshot = _mapping(
            projection.get("snapshot")
            if projection_key == "claim_evidence_intelligence_detail"
            else projection.get("canonical_snapshot")
        )
        claim_hash = str(context.get("claim_hash") or "").strip().lower()
        source_hash = str(snapshot.get("source_claim_hash") or "").strip().lower()
        return (
            snapshot.get("provenance_status") == "CURRENT_HASH_MATCH"
            and re.fullmatch(r"[0-9a-f]{64}", claim_hash) is not None
            and re.fullmatch(r"[0-9a-f]{64}", source_hash) is not None
            and source_hash == claim_hash
        )

    available_tvs_count = sum(
        1 for context in contexts
        if _mapping(_mapping(context.get("public_claim")).get("verification")).get("available") is True
        and _mapping(_mapping(context.get("public_claim")).get("verification")).get("certificate_id")
    )
    current_cei_count = sum(1 for context in contexts if _has_current_claim_hash_projection(context, "claim_evidence_intelligence_detail"))
    current_history_count = sum(1 for context in contexts if _has_current_claim_hash_projection(context, "historical"))
    established_claim_ti_count = sum(
        1 for context in contexts
        if _mapping(_mapping(context.get("trust_intelligence")).get("assessment")).get("state_id")
    )
    def _analytics_source_is_exact(result: Mapping[str, Any]) -> bool:
        identity = _mapping(result.get("claim"))
        provenance = _mapping(result.get("provenance"))
        claim_hash = str(identity.get("claim_hash") or "").strip().lower()
        source_hash = str(provenance.get("source_claim_hash") or "").strip().lower()
        return (
            str(result.get("availability") or "").upper() == "AVAILABLE"
            and isinstance(identity.get("claim_id"), int)
            and int(identity.get("claim_id") or 0) > 0
            and isinstance(identity.get("version_number"), int)
            and int(identity.get("version_number") or 0) > 0
            and bool(str(identity.get("claim_type") or "").strip())
            and provenance.get("provenance_status") == "CURRENT_HASH_MATCH"
            and re.fullmatch(r"[0-9a-f]{64}", claim_hash) is not None
            and re.fullmatch(r"[0-9a-f]{64}", source_hash) is not None
            and source_hash == claim_hash
            and bool(str(provenance.get("composite_snapshot_id") or "").strip())
        )

    exact_profile_analytics_count = sum(
        1 for result in profile_analytics if _analytics_source_is_exact(result)
    )
    exact_profile_mapping_count = sum(1 for item in selected_claim_crosswalk if item.get("mapping_status") == "EXACT_VERSION_MAPPED")
    readiness_rows = (
        ("Selected canonical claim versions", len(contexts)),
        ("Canonical TVS records available", available_tvs_count),
        ("Current hash-matched CEI projections", current_cei_count),
        ("Current hash-matched profile analytics projections", exact_profile_analytics_count),
        ("Claim-level Trust Intelligence states established", established_claim_ti_count),
        ("Current hash-matched historical snapshots", current_history_count),
        ("Exact-version profile mappings", exact_profile_mapping_count),
        ("Persisted subject relationship records", len(subject_relationships)),
        ("PTL Profile publication", _human_report_value(publication_context.get("publication_status"))),
        ("PTL Report publication", "Not published — internal preview"),
    )
    title = payload.title or f"Allocator Due-Diligence Report — {subject_data['display_name']}"
    sections: list[ReportSection] = [
        ReportSection(section_id="executive_overview", title="Executive overview", blocks=(
            ParagraphBlock(
                block_id="allocator-overview",
                text=(
                    f"This internal allocator due-diligence preview concerns the PTL "
                    f"{str(subject_data['subject_type']).lower()} subject {subject_data['display_name']}. "
                    "It assembles only the selected canonical locked/public claim versions and their "
                    "available governed projections."
                ),
            ),
            CalloutBlock(
                block_id="subject-claim-linkage",
                title="Subject-to-claim relationship boundary",
                text=(
                    "The claims in this report were selected explicitly for this report. "
                    "A claim is treated as profile-linked only where the existing canonical subject "
                    "profile mapping service returns the exact claim_id and version_number. "
                    "PTL does not infer a canonical legal, operational or ownership relationship."
                ),
                tone="warning",
            ),
            TableBlock(
                block_id="allocator-readiness-summary",
                title="Evidence and assessment readiness",
                columns=("Dimension", "Observed report position"),
                rows=readiness_rows,
                note="These figures describe source and projection availability in this report snapshot. They are not evidence-sufficiency scores, investment ratings or institutional endorsements.",
            ),
        )),
        ReportSection(section_id="subject_profile", title="Manager / strategy subject", blocks=(
            TableBlock(block_id="subject-profile-fields", columns=("Field", "Value"), rows=(
                ("Subject type", _semantic_table_value(subject_data["subject_type"])),
                ("Display name", subject_data["display_name"]),
                ("Legal name", subject_data["legal_name"] or "Not supplied"),
                ("Jurisdiction", subject_data["jurisdiction"] or "Not supplied"),
                ("Profile version", int(subject_data["version"])),
                ("Profile status", _semantic_table_value(subject_data["profile_status"])),
                ("Description", subject_data["description"] or "Not supplied"),
            )),
        )),
        ReportSection(section_id="risk_exposure_selection", title="Risk and exposure representation selection", blocks=(
            BulletListBlock(block_id="risk-claims-selected", items=tuple(
                [
                    f"{c['claim_name']} · {format_semantic_label(c['claim_type'])} · version {c['version_number']}"
                    for c in contexts if str(c.get("claim_type")).upper() == "RISK"
                ] or [
                    "No separate RISK claim was selected for this report; risk or exposure conclusions are not inferred."
                ]
            )),
        )),
    ]

    selected_claim_rows = []
    for context in contexts:
        public_claim = _mapping(context.get("public_claim"))
        definition = _mapping(public_claim.get("claim"))
        lifecycle = _mapping(public_claim.get("claim_lifecycle"))
        verification = _mapping(public_claim.get("verification"))
        claim_number = context.get("claim_number") or definition.get("claim_number") or context.get("claim_id") or "Not supplied"
        claim_type = definition.get("claim_type") or context.get("claim_type") or "Not supplied"
        claim_version = int(context.get("version_number") or 0)
        lifecycle_status = lifecycle.get("status") or "Not established"
        verification_state = verification.get("state") or "Not available"
        selected_claim_rows.append((
            f"{claim_number} · {format_semantic_label(claim_type)}",
            str(definition.get("name") or context.get("claim_name") or "Canonical claim"),
            f"Version {claim_version} · {format_semantic_label(lifecycle_status)}",
            format_semantic_label(verification_state),
        ))
    sections.append(ReportSection(
        section_id="selected_claim_register",
        title="Selected canonical claim register",
        blocks=(
            ParagraphBlock(
                block_id="selected-claims-intro",
                text=(
                    "The following claim versions were explicitly selected for this allocator assessment. "
                    "Each claim is assessed independently; selection does not imply a canonical legal, "
                    "operational or ownership relationship with the subject."
                ),
            ),
            TableBlock(
                block_id="selected-claims-table",
                title="Selected claim versions",
                columns=("Claim and type", "Canonical claim", "Version and lifecycle", "Verification result"),
                rows=tuple(selected_claim_rows),
            ),
        ),
    ))
    for index, context in enumerate(contexts, start=1):
        public_claim = _mapping(context.get("public_claim"))
        definition = _mapping(public_claim.get("claim"))
        claim_number = context.get("claim_number") or definition.get("claim_number") or context.get("claim_id")
        claim_name = str(definition.get("name") or context.get("claim_name") or "Canonical claim").strip()[:100]
        claim_sections = _claim_sections(
            context,
            include_evidence=True,
            include_ti=True,
            include_history=True,
            include_analytics=True,
            prefix=f"claim_{index}_",
        )
        for section_index, section in enumerate(claim_sections):
            chapter_title = (
                f"Claim {claim_number} — {claim_name}"
                if section_index == 0
                else f"Claim {claim_number} — {claim_name}: {section.title}"
            )
            sections.append(section.model_copy(update={
                "title": chapter_title,
                "page_break_before": section_index == 0,
                "include_in_contents": section_index == 0,
            }))

    sections.extend(_allocator_profile_sections(
        mapping_context=mapping_context,
        publication_context=publication_context,
        relationships=subject_relationships,
        selected_claim_crosswalk=selected_claim_crosswalk,
        profile_analytics=profile_analytics,
    ))

    sources = []
    methods = []
    source_internal_refs = []
    limitations = [
        "Allocator report is an internal preview and is not published or shared with an external recipient.",
        "Claims are explicitly selected; PTL does not infer a subject-to-claim relationship.",
        "PTL Profile publication and PTL Report publication remain separate and independently governed.",
    ]
    for context in contexts:
        claim = _mapping(context["public_claim"])
        verification = _mapping(claim.get("verification"))
        claim_hash = str(context.get("claim_hash") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", claim_hash):
            raise PTLArtifactSourceUnavailable(
                f"Selected canonical claim {context.get('claim_number') or context['claim_id']} "
                "does not expose a valid immutable SHA-256 source hash."
            )
        canonical_snapshot_ref = str(context.get("canonical_snapshot_ref") or "").strip()
        if not canonical_snapshot_ref or len(canonical_snapshot_ref) > 240:
            raise PTLArtifactSourceUnavailable(
                f"Selected canonical claim {context.get('claim_number') or context['claim_id']} "
                "does not expose an exact canonical UCS snapshot reference."
            )
        sources.append({
            "source_ref": (
                f"Canonical claim {context.get('claim_number') or context['claim_id']} · "
                f"claim ID {context['claim_id']} · version {context['version_number']} · "
                f"snapshot {canonical_snapshot_ref}"
            ),
            "source_domain": "CLAIM_OPERATIONS_UCS",
            "object_type": "LOCKED_PUBLIC_CLAIM_VERSION",
            "source_version": str(context["version_number"]),
            "source_snapshot_ref": canonical_snapshot_ref,
            "content_sha256": claim_hash,
            "scope": (
                f"{context['scope'].get('period_start') or 'start not supplied'} to "
                f"{context['scope'].get('period_end') or 'end not supplied'}"
            ),
            "relationship": "SELECTED_REPORT_INPUT",
            "captured_at": datetime.now(timezone.utc),
        })
        if verification.get("certificate_id"):
            sources.append({
                "source_ref": _claim_scoped_source_ref(f"TVS certificate {verification['certificate_id']}", context),
                "source_domain": "TVS",
                "object_type": "CANONICAL_VERIFICATION_RESULT",
                "source_version": str(verification.get("version") or "Not supplied"),
                "source_snapshot_ref": str(context["canonical_snapshot_ref"]),
                "content_sha256": claim_hash,
                "scope": "Exact selected claim version",
                "relationship": "VERIFICATION_REFERENCE",
                "captured_at": datetime.now(timezone.utc),
            })

        method = _mapping(context.get("method"))
        if method.get("engine") and method.get("version"):
            method_ref = f"{method['engine']}:{method['version']}"
            method_entry = {
                "method_ref": method_ref,
                "method_name": str(method["engine"]),
                "method_version": str(method["version"]),
                "description": "Canonical claim method metadata.",
            }
            existing_method = next(
                (item for item in methods if item["method_ref"] == method_ref),
                None,
            )
            if existing_method is None:
                methods.append(method_entry)
            elif existing_method != method_entry:
                raise PTLArtifactValidationError(
                    f"Conflicting canonical method metadata for {method_ref}."
                )

        # Bind analytical lineage only to the exact current CEI hash match.
        cei = _mapping(context.get("claim_evidence_intelligence_detail"))
        cei_snapshot = _mapping(cei.get("snapshot"))
        cei_hash = str(cei_snapshot.get("source_claim_hash") or "").strip().lower()
        if (
            cei.get("availability") == "AVAILABLE"
            and cei_snapshot.get("provenance_status") == "CURRENT_HASH_MATCH"
            and cei_hash == claim_hash
            and re.fullmatch(r"[0-9a-f]{64}", cei_hash)
        ):
            sources.append({
                "source_ref": _claim_scoped_source_ref(f"CEI revision {cei_snapshot.get('snapshot_revision_id') or 'not supplied'}", context),
                "source_domain": "CLAIM_OPERATIONS_CEI",
                "object_type": "CURRENT_HASH_MATCHED_CEI_PROJECTION",
                "source_version": str(cei_snapshot.get("schema_version") or "Not supplied"),
                "source_snapshot_ref": str(cei_snapshot.get("composite_snapshot_id") or canonical_snapshot_ref),
                "content_sha256": cei_hash,
                "scope": f"Exact claim {context['claim_id']} version {context['version_number']}",
                "relationship": "SUPPLIES_CLAIM_SPECIFIC_ANALYSIS",
                "captured_at": datetime.now(timezone.utc),
            })

        ti = _mapping(context.get("trust_intelligence"))
        ti_assessment = _mapping(ti.get("assessment"))
        if ti_assessment.get("state_id"):
            sources.append({
                "source_ref": _claim_scoped_source_ref(f"Trust Intelligence state {ti_assessment['state_id']}", context),
                "source_domain": "TRUST_INTELLIGENCE",
                "object_type": "CANONICAL_TI_STATE_PROJECTION",
                "source_version": str(ti_assessment.get("methodology_version") or "Not supplied"),
                "source_snapshot_ref": str(ti_assessment["state_id"]),
                "content_sha256": None,
                "scope": f"Exact claim {context['claim_id']} version {context['version_number']}",
                "relationship": "SUPPLIES_TI_STATE_CONTEXT",
                "captured_at": datetime.now(timezone.utc),
            })

        history = _mapping(context.get("historical"))
        history_snapshot = _mapping(history.get("canonical_snapshot"))
        history_hash = str(history_snapshot.get("source_claim_hash") or "").strip().lower()
        if (
            history_snapshot.get("provenance_status") == "CURRENT_HASH_MATCH"
            and history_hash == claim_hash
            and re.fullmatch(r"[0-9a-f]{64}", history_hash)
        ):
            sources.append({
                "source_ref": _claim_scoped_source_ref(f"Historical intelligence snapshot {history_snapshot.get('snapshot_revision_id') or 'not supplied'}", context),
                "source_domain": "PTL_HISTORICAL_INTELLIGENCE",
                "object_type": "CURRENT_HASH_MATCHED_HISTORICAL_PROJECTION",
                "source_version": str(history_snapshot.get("schema_version") or "Not supplied"),
                "source_snapshot_ref": str(history_snapshot.get("composite_snapshot_id") or canonical_snapshot_ref),
                "content_sha256": history_hash,
                "scope": f"Exact claim {context['claim_id']} version {context['version_number']}",
                "relationship": "SUPPLIES_TEMPORAL_CONTEXT",
                "captured_at": datetime.now(timezone.utc),
            })

        source_internal_refs.append({
            "claim_id": context["claim_id"],
            "version_number": context["version_number"],
            "ucs_snapshot_ref": canonical_snapshot_ref,
            "claim_hash": claim_hash,
        })
        for name in ("evidence_transparency", "trust_intelligence", "historical"):
            projection = _mapping(context.get(name))
            if projection.get("status") == "SOURCE_UNAVAILABLE":
                limitations.extend(projection.get("limitations") or [])
            if projection.get("notice") and projection.get("status") not in {"AVAILABLE", "CURRENT_HASH_MATCH"}:
                limitations.append(str(projection["notice"]))

    # Capture the actual profile/mapping/publication inputs in the immutable
    # internal render snapshot; the renderer never changes source records.
    mapping_source = str(mapping_context.get("source") or "").strip()
    if mapping_source:
        sources.append({
            "source_ref": mapping_source,
            "source_domain": "PTL_PROFILE_CLAIM_MAPPING",
            "object_type": "PROFILE_OWNED_CLAIM_TO_PILLAR_PROJECTION",
            "source_version": str(subject_data["version"]),
            "source_snapshot_ref": None,
            "content_sha256": None,
            "scope": f"PTL subject {subject_data['subject_id']}",
            "relationship": "SUPPLIES_PROFILE_CLAIM_CROSSWALK",
            "captured_at": datetime.now(timezone.utc),
        })
    if publication_context.get("availability") == "AVAILABLE":
        sources.append({
            "source_ref": (
                f"PTL Profile publication {publication_context.get('publication_id')} "
                f"v{publication_context.get('publication_version')}"
            ),
            "source_domain": "PTL_PROFILE_PUBLICATION",
            "object_type": "APPROVED_ALLOCATOR_DISCLOSURE_SNAPSHOT",
            "source_version": _human_report_value(publication_context.get("source_profile_version"), "Not supplied by source"),
            "source_snapshot_ref": str(publication_context.get("disclosure_snapshot_id")),
            "content_sha256": str(publication_context.get("disclosure_sha256")),
            "scope": f"Exact PTL subject {subject_data['subject_id']} profile version {subject_data['version']}",
            "relationship": "AUTHORIZED_PROFILE_DISCLOSURE_CONTEXT",
            "captured_at": datetime.now(timezone.utc),
        })
    else:
        limitations.append(str(publication_context.get("notice") or "The exact current allocator profile disclosure was not established."))

    if subject_relationships:
        sources.append({
            "source_ref": "PTL persisted subject relationship register",
            "source_domain": "PTL_SUBJECT_RELATIONSHIP_V2",
            "object_type": "PERSISTED_EXPLICIT_SUBJECT_RELATIONSHIP_RECORDS",
            "source_version": str(subject_data["version"]),
            "source_snapshot_ref": None,
            "content_sha256": None,
            "scope": f"PTL subject {subject_data['subject_id']}",
            "relationship": "SUPPLIES_EXPLICIT_RELATIONSHIP_MATRIX",
            "captured_at": datetime.now(timezone.utc),
        })
    else:
        limitations.append("No persisted PTL subject relationship records were returned; no related subject is inferred.")

    for analytics_result in profile_analytics:
        provenance = _mapping(analytics_result.get("provenance"))
        analytics_hash = str(provenance.get("source_claim_hash") or "").strip().lower()
        result_claim = _mapping(analytics_result.get("claim"))
        claim_source_hash = str(result_claim.get("claim_hash") or "").strip().lower()
        if (
            str(analytics_result.get("availability") or "").upper() == "AVAILABLE"
            and provenance.get("provenance_status") == "CURRENT_HASH_MATCH"
            and re.fullmatch(r"[0-9a-f]{64}", analytics_hash)
            and analytics_hash == claim_source_hash
            and re.fullmatch(r"[0-9a-f]{64}", claim_source_hash)
            and provenance.get("composite_snapshot_id")
        ):
            sources.append({
                "source_ref": (
                    f"Profile-linked analytics claim {result_claim.get('claim_id')} "
                    f"version {result_claim.get('version_number')}"
                ),
                "source_domain": "PROFILE_LINKED_DAS_TPS",
                "object_type": "CURRENT_HASH_MATCHED_PROFILE_ANALYTICS",
                "source_version": str(_mapping(analytics_result.get("analytics")).get("analytics_version") or "Not supplied"),
                "source_snapshot_ref": str(provenance["composite_snapshot_id"]),
                "content_sha256": analytics_hash,
                "scope": f"Exact claim {result_claim.get('claim_id')} version {result_claim.get('version_number')}",
                "relationship": "SUPPLIES_PROFILE_LINKED_ANALYTICAL_OUTPUTS",
                "captured_at": datetime.now(timezone.utc),
            })
        elif analytics_result.get("notice"):
            limitations.append(str(analytics_result.get("notice")))

    source_ref_normalization_started = perf_counter()
    sources, duplicate_source_ref_count, duplicate_source_domains = _ensure_unique_allocator_source_refs(sources)
    if duplicate_source_ref_count:
        _log_ptl_performance(
            "allocator.source_lineage_reference_disambiguation",
            source_ref_normalization_started,
            workspace_id=workspace_id,
            disambiguated_source_reference_count=duplicate_source_ref_count,
            source_domains=duplicate_source_domains,
        )

    snapshot_input = {
        "subject": {
            "subject_id": str(subject_data["subject_id"]),
            "subject_type": str(subject_data["subject_type"]),
            "subject_version": int(subject_data["version"]),
        },
        "claims": contexts,
        "profile_mapping": mapping_context,
        "profile_publication": publication_context,
        "subject_relationships": subject_relationships,
        "profile_linked_analytics": profile_analytics,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    snapshot_hash = _sha256(_canonical_json(_json_safe(snapshot_input)))
    lineage = {
        "snapshot_ref": f"PTL_RENDER_INPUT:{artifact_id}:v{artifact_version}",
        "snapshot_sha256": snapshot_hash,
        "scope_statement": (
            "Selected active PTL subject and explicitly selected canonical claim versions. "
            "Profile mappings, publication disclosure and analytics are included only from their "
            "existing exact-version source services. No subject-to-claim identity is inferred."
        ),
        "sources": _json_safe(sources),
        "methods": _json_safe(methods),
        "limitations": list(dict.fromkeys(limitations)),
        "internal_source_refs": {
            "workspace_id": workspace_id,
            "subject_id": str(subject_data["subject_id"]),
            "subject_version": int(subject_data["version"]),
            "profile_publication_id": (
                str(publication_context.get("publication_id"))
                if publication_context.get("availability") == "AVAILABLE" else None
            ),
            "profile_disclosure_snapshot_id": (
                str(publication_context.get("disclosure_snapshot_id"))
                if publication_context.get("availability") == "AVAILABLE" else None
            ),
            "profile_mapping_availability": mapping_context.get("availability"),
            "subject_relationship_ids": [
                str(item.get("relationship_id")) for item in subject_relationships
            ],
            "claims": source_internal_refs,
        },
    }
    document = _report_document(
        artifact_id=artifact_id,
        artifact_version=artifact_version,
        artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
        title=title,
        audience="ALLOCATOR",
        classification="CONFIDENTIAL",
        subject=subject_data["display_name"],
        sections=sections,
        source_lineage=lineage,
        footer="INTERNAL PREVIEW — NOT PUBLISHED — NO EXTERNAL ACCESS",
    )
    scope = {
        "subject_type": subject_data["subject_type"],
        "subject_code": subject_data["subject_code"],
        "subject_version": int(subject_data["version"]),
        "claim_count": len(contexts),
        "claim_versions": [
            {"claim_number": c.get("claim_number"), "version_number": c.get("version_number")}
            for c in contexts
        ],
        "profile_mapping_availability": mapping_context.get("availability"),
        "profile_publication_status": publication_context.get("publication_status"),
        "explicit_subject_relationship_count": len(subject_relationships),
        "profile_analytics_availability": [
            item.get("availability") for item in profile_analytics
        ],
    }
    _log_ptl_performance(
        "allocator.document_assembly_total",
        allocator_build_started,
        workspace_id=workspace_id,
        selected_claim_count=len(contexts),
        report_section_count=len(sections),
        source_count=len(lineage["sources"]),
        method_count=len(lineage["methods"]),
    )
    return document, lineage, scope, title

def _safe_investigation_sections(detail: Mapping[str, Any]) -> list[ReportSection]:
    projection = _mapping(detail.get("projection"))
    safe_sections = projection.get("sections") or []
    if not isinstance(safe_sections, list) or not safe_sections:
        raise PTLArtifactSourceUnavailable("The accepted IIS handoff does not contain an approved disclosure projection.")
    result: list[ReportSection] = []
    for index, raw in enumerate(safe_sections[:30], start=1):
        row = _mapping(raw)
        title = str(row.get("title") or row.get("section_id") or f"Approved disclosure section {index}")[:240]
        description = row.get("description")
        blocks = []
        raw_blocks = row.get("blocks")
        if isinstance(raw_blocks, list):
            for bidx, block in enumerate(raw_blocks[:100], start=1):
                b = _mapping(block)
                kind = str(b.get("kind") or "").lower()
                if kind == "paragraph" and b.get("text"):
                    blocks.append(ParagraphBlock(block_id=f"iis-{index}-{bidx}", text=str(b["text"])[:12000]))
                elif kind == "bullet_list" and isinstance(b.get("items"), list) and b["items"]:
                    blocks.append(BulletListBlock(block_id=f"iis-{index}-{bidx}", items=tuple(str(v)[:1000] for v in b["items"][:100])))
                elif kind == "callout" and b.get("text"):
                    blocks.append(CalloutBlock(block_id=f"iis-{index}-{bidx}", title=str(b.get("title") or "Approved finding"), text=str(b["text"])[:4000], tone="warning"))
                elif b.get("text"):
                    blocks.append(ParagraphBlock(block_id=f"iis-{index}-{bidx}", text=str(b["text"])[:12000]))
        if not blocks:
            # The IIS service has already verified the exact allocator-safe projection and redaction manifest.
            content_keys = ("summary", "text", "narrative", "conclusion", "findings", "actions", "limitations", "recommendations")
            for key in content_keys:
                value = row.get(key)
                if isinstance(value, str) and value.strip():
                    blocks.append(ParagraphBlock(block_id=f"iis-{index}-{key}", text=value[:12000]))
                elif isinstance(value, list) and value:
                    items = tuple(str(item)[:1000] for item in value[:100] if item is not None)
                    if items:
                        blocks.append(BulletListBlock(block_id=f"iis-{index}-{key}", items=items))
        if not blocks:
            blocks = [ParagraphBlock(block_id=f"iis-{index}-content", text="The approved IIS disclosure section contains structured information not available in a renderer-compatible text block. See the associated approved source version in IIS.")]
        result.append(ReportSection(section_id=f"iis_section_{index}", title=title, description=str(description)[:1000] if description else None, blocks=tuple(blocks)))
    return result


def _build_investigation_projection(*, db: Session, workspace_id: int, handoff_id: str, artifact_id: UUID, artifact_version: int, title_override: str | None = None) -> tuple[ReportDocument, dict[str, Any], dict[str, Any], str]:
    try:
        detail = get_ptl_iis_disclosure_handoff(db, workspace_id=workspace_id, handoff_id=handoff_id)
    except (PTLIISHandoffNotFound, PTLIISHandoffIntegrityNotEstablished, PTLIISHandoffSourceUnavailable) as exc:
        raise PTLArtifactSourceUnavailable(str(exc)) from exc
    if detail.get("publication_authorized") is not False or detail.get("public_url_created") is not False or detail.get("publication_state") != "NOT_PUBLISHED":
        raise PTLArtifactSourceUnavailable("The IIS disclosure handoff is not in the required unpublished state.")
    layer = str(_mapping(detail.get("report")).get("disclosure_layer") or "")
    if layer not in {"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT"}:
        raise PTLArtifactSourceUnavailable("The IIS disclosure layer is not allocator-safe for PTL report projection.")
    title = title_override or f"Institutional Investigation Report Projection — {_mapping(detail.get('report')).get('title') or 'Approved IIS report'}"
    source_lineage = _mapping(_mapping(detail.get("projection")).get("source_lineage"))
    report_version = _mapping(detail.get("report")).get("version_number")
    render_snapshot = {
        "handoff_review_state": detail.get("review_state"),
        "report": detail.get("report"),
        "projection": detail.get("projection"),
        "integrity": detail.get("integrity"),
        "limitations": detail.get("limitations"),
    }
    snapshot_hash = _sha256(_canonical_json(render_snapshot))
    # Keep exact internal IIS identifiers in the protected index only; the PDF carries a disclosure-safe source description.
    sources = [{
        "source_ref": f"Approved IIS disclosure · {layer} · source version {report_version}",
        "source_domain": "INSTITUTIONAL_INVESTIGATION_SYSTEM",
        "object_type": "APPROVED_ALLOCATOR_DISCLOSURE_PROJECTION",
        "source_version": str(report_version or "Not supplied"),
        "source_snapshot_ref": f"IIS_REPORT_VERSION:{report_version}",
        "content_sha256": _mapping(detail.get("integrity")).get("projection_sha256"),
        "scope": "The exact redacted IIS handoff projection is rechecked at artifact generation and access time.",
        "relationship": "APPROVED_DISCLOSURE_INPUT",
        "captured_at": datetime.now(timezone.utc),
    }]
    lineage = {
        "snapshot_ref": f"PTL_RENDER_INPUT:{artifact_id}:v{artifact_version}",
        "snapshot_sha256": snapshot_hash,
        "scope_statement": f"Only the exact IIS allocator-safe {layer} disclosure projection was consumed; PTL publication remains unauthorized.",
        "sources": sources,
        "methods": [],
        "limitations": list(detail.get("limitations") or []) + ["IIS internal approval and PTL handoff acceptance do not constitute PTL publication authorization."],
        "internal_source_refs": {"workspace_id": workspace_id, "handoff_id": handoff_id, "report_version": report_version, "integrity": detail.get("integrity")},
    }
    intro = ReportSection(section_id="disclosure_context", title="Disclosure and approval context", blocks=(
        ParagraphBlock(block_id="iis-intro", text=f"This report projection was composed from an accepted IIS-to-PTL handoff for an internally approved report version. The authorized disclosure layer is {layer.replace('_',' ').title()} and the exact IIS integrity checks were re-run at generation time."),
        CalloutBlock(block_id="iis-not-published", title="Not published", text="IIS approval and handoff acceptance do not constitute PTL publication approval. This generated artifact remains an internal preview; no external access or public URL is enabled.", tone="warning"),
        TableBlock(block_id="iis-integrity", title="Rechecked handoff integrity", columns=("Control", "Result"), rows=tuple((str(k).replace('_',' ').title(), str(v)) for k, v in _mapping(detail.get("integrity")).items() if k not in {"projection_sha256_prefix", "document_sha256_prefix"}) or (("Integrity", "Unavailable"),)),
    ))
    sections = [intro] + _safe_investigation_sections(detail)
    document = _report_document(artifact_id=artifact_id, artifact_version=artifact_version, artifact_type="INVESTIGATION_REPORT_PROJECTION", title=title, audience="ALLOCATOR", classification="RESTRICTED", subject=str(_mapping(detail.get("report")).get("title") or "Approved IIS report"), sections=sections, source_lineage=lineage, footer="RESTRICTED INTERNAL PREVIEW — NOT PUBLISHED — IIS DISCLOSURE SCOPE APPLIES")
    scope = {"disclosure_layer": layer, "report_version": report_version, "audience": detail.get("audience"), "review_state": detail.get("review_state")}
    metadata = {"handoff_id": handoff_id, "integrity": _json_safe(detail.get("integrity")), "source_report_version": report_version, "disclosure_layer": layer}
    return document, lineage, scope, title


def _build_bundle(*, db: Session, workspace_id: int, included: list[Any], artifact_id: UUID, artifact_version: int, title_override: str | None = None, recipient_access_ready: bool = False) -> tuple[bytes, str, dict[str, Any], dict[str, Any], str]:
    rows: list[PTLArtifactV2] = []
    for ref in included:
        row = db.query(PTLArtifactV2).filter(
            PTLArtifactV2.workspace_id == workspace_id,
            PTLArtifactV2.artifact_id == ref.artifact_id,
            PTLArtifactV2.artifact_version == ref.artifact_version,
        ).first()
        if row is None or row.artifact_status != "GENERATED_INTERNAL_PREVIEW" or row.external_access_enabled is not False or row.publication_authorized is not False:
            raise PTLArtifactNotFound("One or more selected PTL artifacts are not available for bundling.")
        if recipient_access_ready:
            if (
                row.artifact_type != "ALLOCATOR_DUE_DILIGENCE_REPORT"
                or row.intended_audience != "ALLOCATOR"
                or row.purpose_code != "ALLOCATOR_DUE_DILIGENCE"
                or row.classification not in {"CONFIDENTIAL", "RESTRICTED"}
                or row.integrity_artifact_id is None
                or not re.fullmatch(r"[0-9a-f]{64}", str(row.integrity_manifest_sha256 or "").lower())
                or row.media_type != "application/pdf"
                or not str(row.file_name or "").lower().endswith(".pdf")
            ):
                raise PTLArtifactNotFound(
                    "Recipient-ready Evidence Bundles may contain only AIV2-linked allocator due-diligence PDF artifacts."
                )
        _revalidate_restricted_sources(db, workspace_id=workspace_id, row=row)
        rows.append(row)
    if len(rows) != len(included):
        raise PTLArtifactNotFound("One or more selected PTL artifacts are not available for bundling.")

    assembled_at = datetime.now(timezone.utc)

    def timestamp(value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.isoformat()
        text_value = str(value).strip()
        return text_value or None

    artifact_types = sorted({str(row.artifact_type) for row in rows})
    bundle_manifest: dict[str, Any] = {
        "manifest_schema": "PTL_EVIDENCE_DOSSIER_1.1",
        "artifact_id": str(artifact_id),
        "artifact_version": artifact_version,
        "status": "GENERATED_INTERNAL_PREVIEW",
        "publication_authorized": False,
        "external_access_enabled": False,
        "recipient_access_ready": bool(recipient_access_ready),
        "dossier": {
            "purpose": "GOVERNED_EVIDENCE_DOSSIER",
            "assembled_at": assembled_at.isoformat(),
            "artifact_count": len(rows),
            "included_product_types": artifact_types,
            "chronology_basis": (
                "Artifact creation and source capture timestamps only; this index is not a reconstruction "
                "of underlying real-world evidence-event chronology."
            ),
        },
        "contents": [],
        "provenance_index": [],
        "capture_chronology": [],
        "integrity_manifest": {
            "algorithm": "SHA-256",
            "entries": [],
            "manifest_checksum_file": "MANIFEST.sha256",
            "checksum_semantics": "The detached checksum covers the exact MANIFEST.json bytes.",
        },
        "publication_history": [{"event": "GENERATED_INTERNAL_PREVIEW", "at": assembled_at.isoformat()}],
        "limitations": (
            [
                "This recipient-ready package contains only AIV2-linked allocator due-diligence PDF artifacts.",
                "No raw Registry evidence, source payloads, investigation workpapers or internal lineage metadata are copied into this package.",
                "The provenance index records the included artifact and AIV2 integrity references only; source-level internal lineage remains protected.",
                "Capture chronology reflects artifact/source capture timestamps, not underlying evidence-event chronology.",
                "The package remains unpublished; delivery requires an independently approved, recipient-bound, time-limited, one-time file grant.",
            ]
            if recipient_access_ready else
            [
                "This package contains only previously generated PTL artifacts selected from the same workspace.",
                "No raw Registry evidence, canonical source payloads or IIS workpapers are copied into this bundle.",
                "The package is not published or externally accessible.",
                "Capture chronology reflects artifact/source capture timestamps, not underlying evidence-event chronology.",
            ]
        ),
    }

    buffer = io.BytesIO()
    total_bytes = 0
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for index, row in enumerate(rows, start=1):
            try:
                content = read_ptl_artifact_bytes(
                    row.storage_key,
                    workspace_id=workspace_id,
                    session=db,
                    legacy_storage=_storage(),
                )
            except (FileNotFoundError, PTLArtifactIntegrityError) as exc:
                raise PTLArtifactSourceUnavailable(
                    "A selected PTL artifact file is unavailable through its authorized storage path."
                ) from exc
            content_sha256 = _sha256(content)
            if content_sha256 != str(row.content_sha256).lower() or len(content) != int(row.byte_length):
                raise PTLArtifactSourceUnavailable("A selected PTL artifact failed its integrity check.")

            total_bytes += len(content)
            if total_bytes > _MAX_BUNDLE_BYTES:
                raise PTLArtifactValidationError("The selected artifacts exceed the 40 MiB evidence bundle limit.")
            safe_name = f"artifacts/{index:02d}_{row.artifact_type.lower()}_v{row.artifact_version}{Path(row.file_name).suffix.lower()}"
            archive.writestr(safe_name, content)

            created_at = timestamp(row.created_at)
            aiv2_manifest_sha256 = (
                str(row.integrity_manifest_sha256).lower()
                if row.integrity_manifest_sha256 else None
            )
            integrity_entry = {
                "file": safe_name,
                "artifact_type": str(row.artifact_type),
                "artifact_version": int(row.artifact_version),
                "sha256": content_sha256,
                "byte_length": int(len(content)),
                "integrity_authority": "AIV2" if row.integrity_artifact_id is not None else "PTL_CONTENT_DIGEST",
                "aiv2_manifest_sha256": aiv2_manifest_sha256,
            }
            bundle_manifest["integrity_manifest"]["entries"].append(integrity_entry)

            bundle_manifest["capture_chronology"].append({
                "sequence": index,
                "event": "ARTIFACT_INCLUDED",
                "artifact_file": safe_name,
                "artifact_type": str(row.artifact_type),
                "artifact_version": int(row.artifact_version),
                "artifact_created_at": created_at,
                "chronology_basis": "PTL_ARTIFACT_CREATED_AT",
            })

            source_lineage = _mapping(row.source_lineage_json)
            raw_sources = source_lineage.get("sources") if isinstance(source_lineage.get("sources"), list) else []
            if recipient_access_ready:
                # The recipient-bound package deliberately does not copy source
                # refs, snapshot IDs, source hashes, scopes or internal lineage.
                bundle_manifest["contents"].append({
                    "file": safe_name,
                    "artifact_type": row.artifact_type,
                    "title": str(row.title or "Allocator due-diligence report")[:240],
                    "content_sha256": content_sha256,
                    "byte_length": int(len(content)),
                    "aiv2_manifest_sha256": aiv2_manifest_sha256,
                })
                bundle_manifest["provenance_index"].append({
                    "artifact_file": safe_name,
                    "artifact_type": str(row.artifact_type),
                    "artifact_version": int(row.artifact_version),
                    "provenance_authority": "PTL_ARTIFACT_INDEX_AND_AIV2",
                    "content_sha256": content_sha256,
                    "aiv2_manifest_sha256": aiv2_manifest_sha256,
                    "source_level_internal_lineage_included": False,
                })
            else:
                bundle_manifest["contents"].append({
                    "file": safe_name,
                    "artifact_id": str(row.artifact_id),
                    "artifact_version": int(row.artifact_version),
                    "artifact_type": row.artifact_type,
                    "title": row.title,
                    "content_sha256": content_sha256,
                    "byte_length": int(len(content)),
                    "source_lineage": _json_safe(row.source_lineage_json),
                    "scope": _json_safe(row.scope_json),
                })
                for source_index, source in enumerate(raw_sources, start=1):
                    source_row = _mapping(source)
                    bundle_manifest["provenance_index"].append({
                        "artifact_file": safe_name,
                        "source_index": source_index,
                        **_json_safe(source_row),
                    })
                    captured_at = timestamp(source_row.get("captured_at"))
                    if captured_at:
                        bundle_manifest["capture_chronology"].append({
                            "sequence": None,
                            "event": "SOURCE_CAPTURE_RECORDED",
                            "artifact_file": safe_name,
                            "source_domain": source_row.get("source_domain"),
                            "object_type": source_row.get("object_type"),
                            "source_version": source_row.get("source_version"),
                            "captured_at": captured_at,
                            "chronology_basis": "SOURCE_LINEAGE_CAPTURED_AT",
                        })

        bundle_manifest["capture_chronology"].sort(
            key=lambda item: (
                str(item.get("artifact_created_at") or item.get("captured_at") or ""),
                str(item.get("artifact_file") or ""),
                str(item.get("event") or ""),
            )
        )
        manifest_bytes = _canonical_json(bundle_manifest)
        manifest_sha256 = _sha256(manifest_bytes)
        archive.writestr("MANIFEST.json", manifest_bytes)
        archive.writestr(
            "MANIFEST.sha256",
            f"{manifest_sha256}  MANIFEST.json\n".encode("ascii"),
        )

    content = buffer.getvalue()
    if not content or len(content) > _MAX_BUNDLE_BYTES:
        raise PTLArtifactValidationError("The generated evidence bundle exceeds the 40 MiB limit.")
    title = title_override or f"PTL Evidence Bundle — {len(rows)} artifacts"
    storage_key = f"evidence-bundles/{artifact_id.hex}/v{artifact_version}/ptl_evidence_bundle_v{artifact_version}.zip"
    lineage = {
        "snapshot_ref": f"PTL_EVIDENCE_BUNDLE:{artifact_id}:v{artifact_version}",
        "snapshot_sha256": manifest_sha256,
        "scope_statement": f"Contains {len(rows)} selected, workspace-scoped PTL artifacts; no raw upstream source data is copied.",
        "sources": [{
            "source_ref": f"PTL artifact {row.artifact_id} v{row.artifact_version}",
            "source_domain": "PUBLIC_TRUST_LAYER",
            "object_type": row.artifact_type,
            "source_version": str(row.artifact_version),
            "source_snapshot_ref": None,
            "content_sha256": row.content_sha256,
            "scope": row.title,
            "relationship": "INCLUDED_ARTIFACT",
            "captured_at": row.created_at or assembled_at,
        } for row in rows],
        "methods": [],
        "limitations": bundle_manifest["limitations"],
        "internal_source_refs": {
            "workspace_id": workspace_id,
            "included_artifacts": [
                {"artifact_id": str(row.artifact_id), "version": int(row.artifact_version)}
                for row in rows
            ],
        },
    }
    scope = {
        "artifact_count": len(rows),
        "included_types": artifact_types,
        "recipient_access_ready": bool(recipient_access_ready),
    }
    return content, storage_key, lineage, scope, title


@ptl_features_required(PTL_REPORTS_PUBLISH_KEY)
@_serialize_pdf_artifact_generation
def create_artifact(db: Session, *, ucs: ClaimOperationsService, workspace_id: int, actor_user_id: int, payload: PTLArtifactCreate) -> dict[str, Any]:  # PTL_PERFORMANCE_INSTRUMENTATION_1_0_0
    request_started = perf_counter()
    artifact_type = payload.artifact_type
    if artifact_type not in _ALLOWED_TYPES:
        raise PTLArtifactValidationError("Unsupported PTL artifact type.")
    artifact_id = payload.artifact_id or uuid4()
    previous = db.query(func.max(PTLArtifactV2.artifact_version)).filter(
        PTLArtifactV2.workspace_id == workspace_id,
        PTLArtifactV2.artifact_id == artifact_id,
    ).scalar()
    if payload.artifact_id is not None and previous is None:
        raise PTLArtifactNotFound("The selected artifact version family is not available in this workspace.")
    artifact_version = int(previous or 0) + 1
    prior = None
    if artifact_version > 1:
        prior = db.query(PTLArtifactV2).filter(
            PTLArtifactV2.workspace_id == workspace_id,
            PTLArtifactV2.artifact_id == artifact_id,
        ).order_by(PTLArtifactV2.artifact_version.desc()).first()
        if prior is None or prior.artifact_type != artifact_type:
            raise PTLArtifactConflict("A new artifact version must retain its existing artifact family and type.")

    prior_version = int(prior.artifact_version) if prior is not None else None

    # Resolve the exact request/session/workspace-bound runtime before rendering.
    # DISABLED preserves the PTL-local legacy write path; ENFORCE requires the
    # runtime and does not permit a local-storage fallback.
    integrity_runtime = resolve_ptl_runtime_for_registration(db, workspace_id)
    non_claim_report_type = artifact_type == "INVESTIGATION_REPORT_PROJECTION"
    if non_claim_report_type:
        from app.services.public_report_verification_v2.service import public_report_verification_enabled
        if public_report_verification_enabled() and integrity_runtime is None:
            raise PTLArtifactSourceUnavailable(
                "V2 non-claim report generation requires an available shared AIV2 registration runtime."
            )
    if artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":
        # Allocator reports are integrity-verifiable artifacts, not published RPT2
        # summaries. Do not emit a PDF that lacks its exact AIV2 proof locator.
        if integrity_runtime is None:
            raise PTLArtifactSourceUnavailable(
                "Allocator due-diligence reports require the independent AIV2 registration runtime."
            )
        if not _public_verification_enabled():
            raise PTLArtifactSourceUnavailable(
                "Allocator due-diligence reports require enabled AIV2 public artifact verification."
            )

    proof_eligible_type = artifact_type in {
        "VERIFICATION_CERTIFICATE",
        "INSTITUTIONAL_CLAIM_REPORT",
        "ALLOCATOR_DUE_DILIGENCE_REPORT",
    }
    if proof_eligible_type and integrity_runtime is not None and not _public_verification_enabled():
        raise PTLArtifactSourceUnavailable(
            "Automatic public artifact-proof enrollment is required for eligible reports, but public verification is disabled by the approved AIV2 runtime configuration."
        )
    proof_verification_id: UUID | None = uuid4() if proof_eligible_type and integrity_runtime is not None else None
    stored_key: str | None = None
    commit_state: dict[str, bool] = {'attempted': False}
    integrity_link: dict[str, Any] | None = None
    integrity_registration = None
    verification_uri: str | None = None
    verification_ref: str | None = None
    verification_kind = "TVS_CLAIM"


    try:
        renderer_json: dict[str, Any]
        metadata: dict[str, Any]
        if artifact_type in {"VERIFICATION_CERTIFICATE", "INSTITUTIONAL_CLAIM_REPORT"}:
            context_ref = payload.claim
            document, lineage, scope, title = _build_claim_report(
                db=db, ucs=ucs, workspace_id=workspace_id, claim_ref=context_ref,
                artifact_type=artifact_type, artifact_id=artifact_id,
                artifact_version=artifact_version, title_override=payload.title,
            )
            verification_ref = _mapping(lineage.get("internal_source_refs")).get("verification_certificate_id")
            if verification_ref is not None:
                verification_ref = str(verification_ref).strip()
                verification_uri = _canonical_claim_verification_url(
                    verification_ref,
                    workspace_id=workspace_id,
                    artifact_id=artifact_id,
                    artifact_version=artifact_version,
                )
            metadata = {
                "source_kind": "CANONICAL_UCS_TVS",
                "publication_authorized": False,
                "pdf_byte_integrity": "SEPARATE_ARTIFACT_SHA256",
                "public_artifact_proof_enrollment": (
                    "AUTOMATIC_ON_SUCCESSFUL_AIV2_REGISTRATION"
                    if proof_verification_id is not None
                    else "NOT_ENROLLED_AIV2_RUNTIME_NOT_AVAILABLE"
                ),
                **({"public_artifact_proof_reference_id": str(proof_verification_id)} if proof_verification_id else {}),
            }
            if verification_ref is None and proof_verification_id is not None:
                # This is an artifact-only proof, not a TVS claim certificate.
                # The QR resolves the exact PTL artifact through authenticated
                # workspace access; it never uses the public grant endpoint.
                verification_ref = str(artifact_id)
                verification_uri = _canonical_artifact_verification_url(
                    workspace_id=workspace_id,
                    artifact_id=artifact_id,
                    artifact_version=artifact_version,
                )
                verification_kind = "REPORT_ARTIFACT"
        elif artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":
            source_assembly_started = perf_counter()
            document, lineage, scope, title = _build_allocator_report(
                db=db, ucs=ucs, workspace_id=workspace_id, payload=payload,
                artifact_id=artifact_id, artifact_version=artifact_version,
            )
            _log_ptl_performance("artifact.allocator_source_assembly", source_assembly_started, workspace_id=workspace_id, artifact_type=artifact_type, selected_claim_count=len(payload.claims))
            metadata = {
                "source_kind": "PTL_SUBJECT_AND_SELECTED_CANONICAL_CLAIMS",
                "publication_authorized": False,
                "public_artifact_proof_enrollment": "AUTOMATIC_ON_SUCCESSFUL_AIV2_REGISTRATION",
                "public_artifact_proof_reference_id": str(proof_verification_id),
            }
            # Bind the QR to the exact PTL artifact/version before rendering.
            # Its destination requires authenticated workspace read access and
            # verifies the exact signed AIV2 record without issuing a public grant.
            verification_ref = str(artifact_id)
            verification_uri = _canonical_artifact_verification_url(
                workspace_id=workspace_id,
                artifact_id=artifact_id,
                artifact_version=artifact_version,
            )
            verification_kind = "REPORT_ARTIFACT"
        elif artifact_type == "INVESTIGATION_REPORT_PROJECTION":
            document, lineage, scope, title = _build_investigation_projection(
                db=db, workspace_id=workspace_id, handoff_id=str(payload.handoff_id),
                artifact_id=artifact_id, artifact_version=artifact_version,
                title_override=payload.title,
            )
            metadata = {"source_kind": "REVERIFIED_IIS_ALLOCATOR_SAFE_HANDOFF", "publication_authorized": False}
        else:
            if payload.recipient_access_ready and integrity_runtime is None:
                raise PTLArtifactSourceUnavailable(
                    "Recipient-ready Evidence Bundles require the independent AIV2 registration runtime."
                )
            bundle, logical_storage_key, lineage, scope, title = _build_bundle(
                db=db, workspace_id=workspace_id, included=payload.included_artifacts,
                artifact_id=artifact_id, artifact_version=artifact_version,
                title_override=payload.title,
                recipient_access_ready=payload.recipient_access_ready,
            )
            renderer_json = {
                "renderer_id": "ptl-evidence-bundle-zip",
                "renderer_version": "1.0.0",
                "engine_version": "python-zipfile",
            }
            metadata = {
                "bundle_manifest_sha256": lineage["snapshot_sha256"],
                "recipient_access_ready": bool(payload.recipient_access_ready),
                "publication_authorized": False,
                "included_artifact_refs": [
                    {"artifact_id": str(ref.artifact_id), "artifact_version": int(ref.artifact_version)}
                    for ref in payload.included_artifacts
                ],
                "publication_history": [{"event": "GENERATED_INTERNAL_PREVIEW", "at": datetime.now(timezone.utc).isoformat()}],
                "version_relationship": {
                    "kind": "NEW_VERSION" if prior_version is not None else "INITIAL_VERSION",
                    "predecessor_version": prior_version,
                },
            }
            render_input_sha256 = str(lineage["snapshot_sha256"])
            file_name = f"ptl_evidence_bundle_v{artifact_version}.zip"

            if integrity_runtime is not None:
                registration_request = build_ptl_registration_request(
                    workspace_id=workspace_id,
                    artifact_id=artifact_id,
                    artifact_version=artifact_version,
                    artifact_type=artifact_type,
                    classification=("RESTRICTED" if payload.recipient_access_ready else "INTERNAL"),
                    actor_user_id=actor_user_id,
                    file_name=file_name,
                    media_type="application/zip",
                    content=bundle,
                    lineage=lineage,
                    renderer_metadata=renderer_json,
                )
                stored, integrity_registration = register_and_store_ptl_artifact(
                    integrity_runtime, registration_request, logical_storage_key
                )
                stored_key = stored.key
                integrity_link = _integrity_link_values(integrity_registration)
            else:
                stored = _storage().put(logical_storage_key, bundle, "application/zip")
                stored_key = stored.key

            storage_digest = _sha256(bundle)
            if str(stored.sha256).lower() != storage_digest or int(stored.byte_length) != len(bundle):
                raise PTLArtifactSourceUnavailable("The evidence bundle storage integrity check failed.")

            row = PTLArtifactV2(
                workspace_id=workspace_id,
                artifact_id=artifact_id,
                artifact_version=artifact_version,
                artifact_type=artifact_type,
                title=title,
                classification=("RESTRICTED" if payload.recipient_access_ready else "INTERNAL"),
                intended_audience=("ALLOCATOR" if payload.recipient_access_ready else "INTERNAL_REVIEWER"),
                purpose_code=("ALLOCATOR_DUE_DILIGENCE" if payload.recipient_access_ready else "INTERNAL_EVIDENCE_REVIEW"),
                artifact_status="GENERATED_INTERNAL_PREVIEW",
                scope_json=_json_safe(scope),
                source_lineage_json=_json_safe(lineage),
                artifact_metadata_json=_json_safe(metadata),
                render_input_sha256=render_input_sha256,
                storage_key=stored.key,
                file_name=file_name,
                media_type="application/zip",
                content_sha256=storage_digest,
                byte_length=len(bundle),
                renderer_json=renderer_json,
                publication_authorized=False,
                external_access_enabled=False,
                created_by_user_id=actor_user_id,
                **_integrity_link_values(integrity_registration),
            )
            db.add(row)
            _record_audit(
                db,
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                artifact_id=artifact_id,
                artifact_version=artifact_version,
                event_type="PTL_EVIDENCE_BUNDLE_GENERATED",
                integrity_link=integrity_link,
            )
            return _commit_artifact_response(
                db,
                row,
                workspace_id=workspace_id,
                artifact_id=artifact_id,
                artifact_version=artifact_version,
                artifact_type=artifact_type,
                commit_state=commit_state,
                request_started=request_started,
            )

        # IIS investigation projections use the separate RPT2 publication lifecycle.
        # Allocator due-diligence reports use the artifact-specific AIV2 proof locator
        # prepared above, because an internal preview must verify before publication.
        if artifact_type == "INVESTIGATION_REPORT_PROJECTION" and integrity_runtime is not None:
            from app.services.public_report_verification_v2.service import public_report_verification_enabled
            if public_report_verification_enabled():
                from app.services.public_report_verification_v2.producer_integration import (
                    create_pending_public_report_verification_identity,
                )
                from app.services.public_report_verification_v2.verification_urls import (
                    configured_public_report_verification_origin,
                )

                public_origin = configured_public_report_verification_origin()
                if not public_origin:
                    raise PTLArtifactSourceUnavailable(
                        "The trusted public report verification origin is not configured; V2 report artifacts cannot be rendered without their canonical QR locator."
                    )
                try:
                    pending_identity = create_pending_public_report_verification_identity(public_origin)
                except ValueError as exc:
                    raise PTLArtifactSourceUnavailable(
                        "The configured public report verification origin is invalid."
                    ) from exc
                metadata["public_report_verification_v2"] = pending_identity.metadata()
                verification_ref = pending_identity.report_id
                verification_uri = pending_identity.verification_url
                verification_kind = "PUBLIC_REPORT_V2"

        metadata["issuer"] = "Trading Truth Layer"
        metadata["approval_state"] = "NOT_APPROVED_FOR_PUBLICATION"
        metadata["version_relationship"] = {
            "kind": "NEW_VERSION" if prior_version is not None else "INITIAL_VERSION",
            "predecessor_version": prior_version,
        }
        metadata["publication_history"] = [{"event": "GENERATED_INTERNAL_PREVIEW", "at": datetime.now(timezone.utc).isoformat()}]
        document_snapshot_started = perf_counter()
        metadata["document_snapshot"] = document.to_contract_dict()
        _log_ptl_performance("artifact.document_contract_snapshot", document_snapshot_started, workspace_id=workspace_id, artifact_type=artifact_type, section_count=len(document.sections))
        if artifact_type == "INVESTIGATION_REPORT_PROJECTION":
            metadata["handoff_id"] = str(payload.handoff_id)

        # All source ORM reads are complete. The renderer, signed registration
        # and final PTL row use the immutable plain-data snapshot below, not the
        # request session's loaded source entities.
        _release_artifact_source_read_state(
            db,
            workspace_id=workspace_id,
            artifact_type=artifact_type,
        )

        # Embed the exact canonical TVS locator before the final PDF bytes are
        # hashed, stored and registered. The QR is a locator, not PDF-byte proof.
        use_native_ptl_renderer = _use_native_ptl_pdf_renderer(artifact_type)
        renderer = (
            ReportLabPTLPDFRenderer()
            if use_native_ptl_renderer
            else PDFRenderer()
        )
        logical_storage_key = f"reports/{artifact_id}/{artifact_version}/{artifact_id}_v{artifact_version}.pdf"
        if integrity_runtime is not None:
            pdf_render_started = perf_counter()
            try:
                if verification_uri is not None and verification_ref is not None:
                    if verification_kind == "TVS_CLAIM":
                        rendered = renderer.render_with_verification(
                            document,
                            verification_uri=verification_uri,
                            verification_ref=verification_ref,
                            verification_kind="TVS_CLAIM",
                        )
                    else:
                        rendered = renderer.render_with_verification(
                            document,
                            verification_uri=verification_uri,
                            verification_ref=verification_ref,
                            verification_kind=verification_kind,
                        )
                else:
                    rendered = renderer.render(document)
            except PDFRendererRuntimeError as exc:
                raise PTLArtifactSourceUnavailable(
                    "The PDF renderer is unavailable because Chromium did not pass its startup preflight."
                ) from exc
            _log_ptl_performance(
                "artifact.pdf_render_total",
                pdf_render_started,
                workspace_id=workspace_id,
                artifact_type=artifact_type,
                renderer_path=("REPORTLAB_NATIVE" if use_native_ptl_renderer else "PLAYWRIGHT_CHROMIUM"),
                byte_length=len(rendered.content),
            )
            renderer_json = {
                "renderer_id": rendered.renderer_id,
                "renderer_version": rendered.renderer_version,
                "engine_version": rendered.engine_version,
                "render_path": ("REPORTLAB_NATIVE" if use_native_ptl_renderer else "PLAYWRIGHT_CHROMIUM"),
                "layout_id": rendered.layout_id,
                "layout_version": rendered.layout_version,
                "rendered_at": rendered.rendered_at.isoformat(),
            }
            classification = "RESTRICTED" if artifact_type == "INVESTIGATION_REPORT_PROJECTION" else "CONFIDENTIAL"
            registration_request = build_ptl_registration_request(
                workspace_id=workspace_id,
                artifact_id=artifact_id,
                artifact_version=artifact_version,
                artifact_type=artifact_type,
                classification=classification,
                actor_user_id=actor_user_id,
                file_name=rendered.file_name,
                media_type=rendered.media_type,
                content=rendered.content,
                lineage=lineage,
                renderer_metadata=renderer_json,
                created_at=rendered.rendered_at,
            )
            registration_started = perf_counter()
            stored, integrity_registration = register_and_store_ptl_artifact(
                integrity_runtime, registration_request, logical_storage_key
            )
            _log_ptl_performance("artifact.shared_integrity_registration_and_storage", registration_started, workspace_id=workspace_id, artifact_type=artifact_type, byte_length=len(rendered.content))
            stored_key = stored.key
            integrity_link = _integrity_link_values(integrity_registration)
        else:
            render_service = ReportRenderService(renderer, _storage())
            render_store_started = perf_counter()
            try:
                stored, rendered = render_service.render_and_store(
                    document,
                    verification_uri=verification_uri,
                    verification_ref=verification_ref,
                    verification_kind=verification_kind,
                )
            except PDFRendererRuntimeError as exc:
                raise PTLArtifactSourceUnavailable(
                    "The PDF renderer is unavailable because Chromium did not pass its startup preflight."
                ) from exc
            _log_ptl_performance("artifact.pdf_render_and_legacy_storage_total", render_store_started, workspace_id=workspace_id, artifact_type=artifact_type, byte_length=int(rendered.byte_length))
            stored_key = stored.key
            renderer_json = {
                "renderer_id": rendered.renderer_id,
                "renderer_version": rendered.renderer_version,
                "engine_version": rendered.engine_version,
                "layout_id": rendered.layout_id,
                "layout_version": rendered.layout_version,
                "rendered_at": rendered.rendered_at.isoformat(),
            }

        if (
            str(stored.sha256).lower() != str(rendered.sha256).lower()
            or int(stored.byte_length) != int(rendered.byte_length)
        ):
            raise PTLArtifactSourceUnavailable("The rendered PDF failed its post-storage integrity check.")

        row = PTLArtifactV2(
            workspace_id=workspace_id,
            artifact_id=artifact_id,
            artifact_version=artifact_version,
            artifact_type=artifact_type,
            title=title,
            classification=("RESTRICTED" if artifact_type == "INVESTIGATION_REPORT_PROJECTION" else "CONFIDENTIAL"),
            intended_audience="ALLOCATOR",
            purpose_code=("PUBLICATION_REVIEW" if artifact_type == "INVESTIGATION_REPORT_PROJECTION" else "ALLOCATOR_DUE_DILIGENCE"),
            artifact_status="GENERATED_INTERNAL_PREVIEW",
            scope_json=_json_safe(scope),
            source_lineage_json=_json_safe(lineage),
            artifact_metadata_json=_json_safe(metadata),
            render_input_sha256=str(lineage["snapshot_sha256"]),
            storage_key=stored.key,
            file_name=rendered.file_name,
            media_type=rendered.media_type,
            content_sha256=stored.sha256,
            byte_length=stored.byte_length,
            renderer_json=_json_safe(renderer_json),
            publication_authorized=False,
            external_access_enabled=False,
            created_by_user_id=actor_user_id,
            **_integrity_link_values(integrity_registration),
        )
        db.add(row)
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            artifact_id=artifact_id,
            artifact_version=artifact_version,
            event_type=f"PTL_{artifact_type}_GENERATED",
            integrity_link=integrity_link,
        )
        def _prepare_proof_before_commit() -> dict[str, Any]:
            if proof_verification_id is None or integrity_runtime is None:
                return {"status": "NOT_APPLICABLE"}
            # Registration committed its own AIV2 transaction. Re-establish
            # the same authorized workspace capability while the Production
            # request transaction is still active, then stage the immutable
            # grant/event in AIV2 without committing it yet.
            attach_verified_workspace_rls_context(
                db, integrity_runtime.integrity_session, workspace_id=workspace_id,
            )
            return ensure_public_artifact_verification(
                db,
                integrity_session=integrity_runtime.integrity_session,
                workspace_id=workspace_id,
                ptl_artifact_id=artifact_id,
                ptl_artifact_version=artifact_version,
                actor_user_id=actor_user_id,
                verification_id=proof_verification_id,
                commit=False,
            )

        def _commit_proof_after_ptl_commit(prepared: dict[str, Any] | None) -> dict[str, Any]:
            if proof_verification_id is None or integrity_runtime is None:
                return {"status": "NOT_APPLICABLE"}
            prepared = dict(prepared or {})
            if prepared.get("status") == "PREPARED":
                try:
                    integrity_runtime.commit_integrity()
                except Exception:
                    integrity_runtime.rollback_integrity()
                    raise
                prepared["status"] = "ACTIVE"
                prepared["commit_pending"] = False
            return prepared

        def _rollback_prepared_proof() -> None:
            if integrity_runtime is not None:
                integrity_runtime.rollback_integrity()

        return _commit_artifact_response(
            db,
            row,
            workspace_id=workspace_id,
            artifact_id=artifact_id,
            artifact_version=artifact_version,
            artifact_type=artifact_type,
            commit_state=commit_state,
            request_started=request_started,
            before_commit=_prepare_proof_before_commit if proof_verification_id is not None else None,
            after_commit=_commit_proof_after_ptl_commit if proof_verification_id is not None else None,
            on_commit_failure=_rollback_prepared_proof if proof_verification_id is not None else None,
        )
    except IntegrityError as exc:
        original = getattr(exc, "orig", None)
        sqlstate = (
            getattr(original, "sqlstate", None)
            or getattr(original, "pgcode", None)
        )
        diagnostics = getattr(original, "diag", None)
        constraint_name = getattr(diagnostics, "constraint_name", None)
        _log_ptl_performance(
            "artifact.service_failed",
            request_started,
            workspace_id=workspace_id,
            artifact_type=artifact_type,
            error_type=type(exc).__name__,
            sqlstate=sqlstate,
            constraint_name=constraint_name,
        )
        _logger.exception(
            "PTL_ARTIFACT_DATABASE_INTEGRITY_FAILURE",
            extra={
                "workspace_id": int(workspace_id),
                "artifact_id": str(artifact_id),
                "artifact_version": int(artifact_version),
                "artifact_type": str(artifact_type),
                "database_sqlstate": sqlstate,
                "database_constraint": constraint_name,
                "commit_attempted": bool(commit_state["attempted"]),
            },
        )
        db.rollback()
        _cleanup_artifact_only_before_commit(
            stored_key,
            commit_attempted=commit_state["attempted"],
            workspace_id=workspace_id,
            artifact_id=artifact_id,
            artifact_version=artifact_version,
            artifact_type=artifact_type,
        )

        # Only the PTL composite primary-key collision represents the
        # SELECT-MAX(version)+1 optimistic-concurrency race. Other database
        # integrity failures must retain their real exception and diagnostics.
        classified_conflict = _classify_ptl_artifact_integrity_error(exc)
        if classified_conflict is not None:
            raise classified_conflict from exc
        raise
    except Exception as exc:
        _log_ptl_performance("artifact.service_failed", request_started, workspace_id=workspace_id, artifact_type=artifact_type, error_type=type(exc).__name__)
        db.rollback()
        _cleanup_artifact_only_before_commit(
            stored_key,
            commit_attempted=commit_state["attempted"],
            workspace_id=workspace_id,
            artifact_id=artifact_id,
            artifact_version=artifact_version,
            artifact_type=artifact_type,
        )
        raise


__all__ = [
    "PTLArtifactNotFound", "PTLArtifactConflict", "PTLArtifactValidationError", "PTLArtifactSourceUnavailable",
    "list_artifacts", "get_artifact", "load_artifact_bytes", "load_recipient_artifact_bytes", "create_artifact",
]
