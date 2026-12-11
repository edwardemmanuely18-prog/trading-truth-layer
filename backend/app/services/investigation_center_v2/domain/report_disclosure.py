from __future__ import annotations

import copy
import re
from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.report_disclosure import ReportDisclosureRequest

class ReportDisclosureConflict(RuntimeError):
    """The requested projection conflicts with immutable report or disclosure state."""

class ReportDisclosureValidationError(ValueError):
    """The disclosure request is invalid or cannot be safely projected."""

_POLICY_ID = "IIS_REPORT_DISCLOSURE_POLICY"
_POLICY_VERSION = "1.0.0"
_EXECUTIVE_TERMS = {"executive", "summary", "key", "finding", "findings", "conclusion", "limitations", "scope", "purpose", "next", "recommendation", "recommendations"}
_INVESTIGATIVE_TERMS = {"investigative", "assessment", "finding", "findings", "evidence", "coverage", "reconciliation", "methodology", "criteria", "limitations", "conclusion", "temporal", "actions", "recommendations", "scope", "conflict", "conflicts", "analysis", "result", "results"}
_ALWAYS_EXCLUDED_SECTION_TERMS = {"raw", "payload", "access", "log", "audit"}
_SECRET_KEYS = {"password", "passwd", "secret", "access_token", "refresh_token", "api_key", "authorization", "authorization_header", "credential", "private_key", "client_secret"}
_PERSONAL_KEYS = {"person_name", "full_name", "first_name", "last_name", "email", "email_address", "phone", "phone_number", "mobile_number", "date_of_birth", "dob", "home_address", "residential_address", "national_id", "nin", "nida", "passport_number", "tax_id", "tin", "personal_identifier"}
_ACCOUNT_KEYS = {"account", "account_id", "account_number", "account_ref", "bank_account", "bank_account_number", "iban", "swift_account", "custody_account", "portfolio_account"}
_POSITION_KEYS = {"position", "positions", "holding", "holdings", "instrument_position", "trade_id", "ticket_id", "order_id", "lot_id", "notional_position", "counterparty_exposure"}
_PROVIDER_KEYS = {"provider", "provider_name", "provider_id", "counterparty", "counterparty_name", "counterparty_id", "source_provider", "custodian_name", "broker_name", "administrator_name"}
_SOURCE_ID_KEYS = {"source_ref", "source_domain", "canonical_id", "source_version", "source_snapshot_ref", "content_sha256", "snapshot_ref", "snapshot_id", "source_metadata", "provider_metadata", "workspace_id", "workspace_ref", "investigation_id", "generated_by", "creator_user_id", "report_id", "document_id", "artifact_id", "generation_run_id", "disclosure_id"}
_INTERNAL_KEYS = {"hypothesis", "hypotheses", "hypothesis_text", "hypothesis_id", "workpaper", "workpapers", "remediation", "remediation_comment", "remediation_commentary", "internal_note", "internal_notes", "investigator_note", "investigator_notes", "reviewer_private_comment", "private_comment", "restricted_record_title", "raw_record", "raw_records", "raw_payload", "canonical_payload", "original_record_payload", "unredacted_source", "internal_diagnostic"}
_EMAIL_RE = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")
_DROP = object()


def _key_tokens(key: str) -> set[str]:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(key)).lower()
    return {x for x in _TOKEN_SPLIT_RE.split(value) if x}

def _key_matches(key: str, values: set[str]) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(key).lower()).strip("_")
    return normalized in values or bool(_key_tokens(key) & values)

def _section_allowed(section: Mapping[str, Any], layer: str) -> bool:
    # Allowlist is based on the source section identity and its authored title/description;
    # content is never allowed to self-classify as an executive or investigative section.
    section_id = str(section.get("section_id") or "")
    section_label = " ".join((section_id, str(section.get("title") or ""), str(section.get("description") or "")))
    normalized = section_label.strip().lower().replace("_", "-")
    tokens = set(_TOKEN_SPLIT_RE.split(normalized)) - {""}
    if not tokens:
        return False
    # Detailed workpapers may include source metadata and review/audit history for
    # an authorized specialist. Raw payloads and access-control surfaces remain
    # excluded at every layer. Less privileged layers omit log/audit sections.
    if layer == "DETAILED_WORKPAPERS":
        return not bool(tokens & {"raw", "payload", "access"})
    if tokens & _ALWAYS_EXCLUDED_SECTION_TERMS:
        return False
    forbidden = {"detailed", "workpaper", "workpapers", "hypothesis", "hypotheses", "remediation", "raw", "internal", "note", "notes", "access", "log", "audit"}
    if layer == "EXECUTIVE_SUMMARY":
        return bool(tokens & _EXECUTIVE_TERMS) and not bool(tokens & forbidden)
    if layer == "INVESTIGATIVE_ASSESSMENT":
        return bool(tokens & _INVESTIGATIVE_TERMS) and not bool(tokens & forbidden)
    return False

def _record(manifest: list[dict[str, Any]], pointer: str, reason: str, action: str, rationale: str | None = None) -> None:
    item = {"pointer": pointer or "/", "reason_code": reason, "action": action}
    if rationale:
        item["rationale"] = rationale
    manifest.append(item)

def _collect_sensitive_literals(value: Any, *, detailed_internal: bool) -> list[tuple[str, str]]:
    """Collect exact identifiers from structured source fields for free-text scrubbing."""
    if detailed_internal:
        return []
    found: dict[tuple[str, str], None] = {}

    def add_strings(item: Any, reason: str) -> None:
        if isinstance(item, str):
            candidate = item.strip()
            if len(candidate) >= 3 and candidate.lower() not in {"unknown", "none", "n/a", "not provided", "unavailable"}:
                found[(candidate, reason)] = None
        elif isinstance(item, Mapping):
            for child in item.values():
                add_strings(child, reason)
        elif isinstance(item, (list, tuple)):
            for child in item:
                add_strings(child, reason)

    def walk(item: Any) -> None:
        if isinstance(item, Mapping):
            for key, child in item.items():
                if _key_matches(str(key), _PROVIDER_KEYS):
                    add_strings(child, "COUNTERPARTY_PROVIDER")
                elif _key_matches(str(key), _ACCOUNT_KEYS):
                    add_strings(child, "ACCOUNT_IDENTIFIER")
                elif _key_matches(str(key), _PERSONAL_KEYS):
                    add_strings(child, "PERSONAL_DATA")
                elif _key_matches(str(key), _POSITION_KEYS):
                    add_strings(child, "CONFIDENTIAL_POSITION")
                elif _key_matches(str(key), _SOURCE_ID_KEYS | {"finding_ref", "finding_id", "canonical_reference", "record_id"}):
                    add_strings(child, "SENSITIVE_SOURCE_METADATA")
                walk(child)
        elif isinstance(item, (list, tuple)):
            for child in item:
                walk(child)

    walk(value)
    return sorted(found, key=lambda x: len(x[0]), reverse=True)

def _sanitize_value(value: Any, *, pointer: str, recipient: str, layer: str, manifest: list[dict[str, Any]], sensitive_literals: list[tuple[str, str]] | None = None) -> Any:
    allocator = recipient == "ALLOCATOR"
    management = recipient == "MANAGEMENT"
    detailed_internal = recipient == "INTERNAL_REVIEWER" and layer == "DETAILED_WORKPAPERS"
    if isinstance(value, Mapping):
        classification = str(value.get("field_classification") or value.get("disclosure_classification") or "").upper()
        if classification in {"RESTRICTED", "CONFIDENTIAL", "SENSITIVE", "INTERNAL", "INTERNAL_ONLY", "INTERNAL_RESTRICTED"} and not detailed_internal:
            _record(manifest, pointer, "RESTRICTED_FIELD", "OMITTED_OBJECT")
            return _DROP
        block_type = str(value.get("block_type") or value.get("type") or "").upper()
        if not detailed_internal and any(x in block_type for x in ("HYPOTHESIS", "WORKPAPER", "RAW_RECORD", "REMEDIATION", "INTERNAL_NOTE")):
            reason = "REMEDIATION_COMMENTARY" if "REMEDIATION" in block_type else "INTERNAL_HYPOTHESIS"
            _record(manifest, pointer, reason, "OMITTED_BLOCK")
            return _DROP
        result: dict[str, Any] = {}
        for raw_key, child in value.items():
            key = str(raw_key)
            p = f"{pointer}/{key.replace('~', '~0').replace('/', '~1')}"
            if _key_matches(key, _SECRET_KEYS):
                _record(manifest, p, "RESTRICTED_FIELD", "OMITTED")
                continue
            if _key_matches(key, _INTERNAL_KEYS) and (allocator or management or layer != "DETAILED_WORKPAPERS"):
                _record(manifest, p, "INTERNAL_HYPOTHESIS" if "hypothesis" in key.lower() else "REMEDIATION_COMMENTARY", "OMITTED")
                continue
            if _key_matches(key, _PERSONAL_KEYS) and (allocator or management or not detailed_internal):
                _record(manifest, p, "PERSONAL_DATA", "OMITTED" if allocator else "REDACTED")
                if not allocator:
                    result[key] = "[REDACTED:PERSONAL_DATA]"
                continue
            if _key_matches(key, _ACCOUNT_KEYS) and (allocator or management or not detailed_internal):
                _record(manifest, p, "ACCOUNT_IDENTIFIER", "OMITTED" if allocator else "REDACTED")
                if not allocator:
                    result[key] = "[REDACTED:ACCOUNT_IDENTIFIER]"
                continue
            if _key_matches(key, _POSITION_KEYS) and (allocator or management or not detailed_internal):
                _record(manifest, p, "CONFIDENTIAL_POSITION", "OMITTED")
                continue
            if _key_matches(key, _PROVIDER_KEYS) and (allocator or management or not detailed_internal):
                _record(manifest, p, "COUNTERPARTY_PROVIDER", "OMITTED")
                continue
            if (allocator or management or not detailed_internal) and _key_matches(key, _SOURCE_ID_KEYS | {"finding_ref", "finding_id", "canonical_reference", "record_id"}):
                _record(manifest, p, "SENSITIVE_SOURCE_METADATA", "OMITTED")
                continue
            safe = _sanitize_value(child, pointer=p, recipient=recipient, layer=layer, manifest=manifest, sensitive_literals=sensitive_literals)
            if safe is not _DROP:
                result[key] = safe
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for index, child in enumerate(value):
            safe = _sanitize_value(child, pointer=f"{pointer}/{index}", recipient=recipient, layer=layer, manifest=manifest, sensitive_literals=sensitive_literals)
            if safe is not _DROP:
                result.append(safe)
        return result
    if isinstance(value, str):
        text_value = value
        if _EMAIL_RE.search(text_value):
            _record(manifest, pointer, "PERSONAL_DATA", "REDACTED_IN_TEXT")
            text_value = _EMAIL_RE.sub("[REDACTED:PERSONAL_DATA]", text_value)
        for sensitive, reason in sensitive_literals or []:
            pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(sensitive) + r"(?![A-Za-z0-9])", re.IGNORECASE)
            if pattern.search(text_value):
                _record(manifest, pointer, reason, "REDACTED_IN_TEXT")
                text_value = pattern.sub("[REDACTED:" + reason + "]", text_value)
        return text_value
    return copy.deepcopy(value)

def _pointer_parts(pointer: str) -> list[str]:
    if not pointer.startswith("/"):
        raise ReportDisclosureValidationError("Additional redaction pointer must be an RFC 6901 JSON Pointer")
    parts = []
    for item in pointer[1:].split("/"):
        if re.search(r"~(?![01])", item):
            raise ReportDisclosureValidationError("Additional redaction pointer has an invalid escape")
        parts.append(item.replace("~1", "/").replace("~0", "~"))
    return parts

def apply_additional_redactions(projection: dict[str, Any], redactions: tuple[Any, ...], manifest: list[dict[str, Any]]) -> None:
    for redaction in redactions:
        pointer = str(redaction.pointer)
        parts = _pointer_parts(pointer)
        if not parts or parts[0] not in {"sections", "metadata", "source_lineage"}:
            raise ReportDisclosureValidationError("Additional redactions may target projected sections, metadata or source lineage only")
        parent: Any = projection
        for part in parts[:-1]:
            try:
                parent = parent[int(part)] if isinstance(parent, list) else parent[part]
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                raise ReportDisclosureValidationError("Additional redaction pointer does not exist in the projection") from exc
        final = parts[-1]
        if isinstance(parent, list):
            try:
                parent[int(final)] = "[REDACTED:ADDITIONAL_RESTRICTION]"
            except (ValueError, IndexError) as exc:
                raise ReportDisclosureValidationError("Additional redaction pointer does not exist in the projection") from exc
        elif isinstance(parent, dict) and final in parent:
            parent[final] = "[REDACTED:ADDITIONAL_RESTRICTION]"
        else:
            raise ReportDisclosureValidationError("Additional redaction pointer does not exist in the projection")
        _record(manifest, pointer, redaction.reason_code, "REDACTED_BY_REQUEST", redaction.rationale)

def _project_metadata(metadata: Mapping[str, Any], recipient: str, layer: str) -> dict[str, Any]:
    if recipient == "ALLOCATOR":
        return {
            "title": "Institutional Investigation — " + layer.replace("_", " ").title(),
            "report_type": str(metadata.get("report_type") or "INVESTIGATION_REPORT"),
            "version": str(metadata.get("version") or ""),
            "purpose": "Approved investigative information prepared for allocator review.",
            "created_at": metadata.get("created_at"),
            "effective_at": metadata.get("effective_at"),
            "confidentiality_label": "AUTHORIZED_ALLOCATOR_REVIEW",
        }
    if recipient == "MANAGEMENT":
        allowed = {"report_id", "report_type", "title", "version", "subject", "purpose", "created_at", "effective_at", "classification", "confidentiality_label"}
        return {k: v for k, v in metadata.items() if k in allowed}
    return dict(metadata)

def _project_lineage(lineage: Mapping[str, Any], recipient: str, layer: str, manifest: list[dict[str, Any]]) -> dict[str, Any]:
    sources = lineage.get("sources") if isinstance(lineage.get("sources"), list) else []
    methods = lineage.get("methods") if isinstance(lineage.get("methods"), list) else []
    limitations = lineage.get("limitations") if isinstance(lineage.get("limitations"), list) else []
    if recipient == "ALLOCATOR":
        return {
            "captured_at": lineage.get("captured_at"),
            "source_count": len(sources),
            "method_count": len(methods),
            "method_summaries": [{"method_name": x.get("method_name"), "method_version": x.get("method_version")} for x in methods if isinstance(x, Mapping)],
            "limitations": [str(x) for x in limitations],
            "evidence_reference_policy": "SOURCE_IDENTITIES_AND_PROVIDER_METADATA_WITHHELD; PTL_RESOLUTION_REQUIRED",
        }
    if recipient == "MANAGEMENT":
        return {
            "captured_at": lineage.get("captured_at"),
            "source_count": len(sources),
            "method_count": len(methods),
            "method_summaries": [{"method_name": x.get("method_name"), "method_version": x.get("method_version")} for x in methods if isinstance(x, Mapping)],
            "limitations": [str(x) for x in limitations],
            "source_detail": "RESTRICTED_SOURCE_IDENTITIES_WITHHELD_FROM_MANAGEMENT_SUMMARY",
        }
    safe = _sanitize_value(dict(lineage), pointer="/source_lineage", recipient=recipient, layer=layer, manifest=manifest)
    return safe if isinstance(safe, dict) else {}

def build_disclosure_projection(*, document: Mapping[str, Any], request: ReportDisclosureRequest,
    disclosure_id: str, report_id: str, version_number: int, document_id: str,
    document_sha256: str, contract_hash: str, source_snapshot_sha256: str,
    generated_at: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Create an immutable, audience-specific projection from one exact report document."""
    if str(document.get("schema_version") or "") != "1.0":
        raise ReportDisclosureValidationError("Unsupported Reporting V2 document schema version")
    metadata = document.get("metadata")
    sections = document.get("sections")
    lineage = document.get("source_lineage")
    if not isinstance(metadata, Mapping) or not isinstance(sections, list) or not sections or not isinstance(lineage, Mapping):
        raise ReportDisclosureValidationError("Source report document metadata, sections or lineage is missing")
    layer, recipient = request.disclosure_layer, request.recipient_class
    section_by_id: dict[str, Mapping[str, Any]] = {}
    for item in sections:
        if not isinstance(item, Mapping):
            raise ReportDisclosureValidationError("Source report sections must be objects")
        sid = str(item.get("section_id") or "").strip()
        if not sid or sid in section_by_id:
            raise ReportDisclosureValidationError("Source report section IDs must be present and unique")
        section_by_id[sid] = item
    if request.section_ids is None:
        selected = [sid for sid, section in section_by_id.items() if _section_allowed(section, layer)]
    else:
        selected = list(request.section_ids)
        if any(sid not in section_by_id for sid in selected):
            raise ReportDisclosureValidationError("Requested section_ids include a section outside the exact source document")
        if any(not _section_allowed(section_by_id[sid], layer) for sid in selected):
            raise ReportDisclosureValidationError("Requested section_ids exceed the server disclosure-layer allowlist")
    if not selected:
        raise ReportDisclosureValidationError("No source report sections are eligible for this disclosure layer")

    manifest: list[dict[str, Any]] = []
    sensitive_literals = _collect_sensitive_literals(
        document, detailed_internal=(recipient == "INTERNAL_REVIEWER" and layer == "DETAILED_WORKPAPERS")
    )
    projected_sections = []
    for sid in selected:
        safe = _sanitize_value(dict(section_by_id[sid]), pointer=f"/sections/{len(projected_sections)}", recipient=recipient, layer=layer, manifest=manifest, sensitive_literals=sensitive_literals)
        if safe is not _DROP and isinstance(safe, dict):
            safe["section_id"] = sid
            projected_sections.append(safe)
    if not projected_sections:
        raise ReportDisclosureValidationError("All selected report sections were withheld by disclosure policy")

    projected_metadata = _project_metadata(metadata, recipient, layer)
    projected_metadata = _sanitize_value(projected_metadata, pointer="/metadata", recipient=recipient, layer=layer, manifest=manifest, sensitive_literals=sensitive_literals)
    projected_lineage = _project_lineage(lineage, recipient, layer, manifest)
    projected_lineage = _sanitize_value(projected_lineage, pointer="/source_lineage", recipient=recipient, layer=layer, manifest=manifest, sensitive_literals=sensitive_literals)
    projection = {
        "schema_version": "1.0", "disclosure_id": disclosure_id,
        "disclosure_layer": layer, "recipient_class": recipient,
        "projection_status": "PROJECTION_CREATED_NOT_PUBLISHED",
        "publication_authorized": False,
        "publication_route": "NONE; PUBLIC OR ALLOCATOR DISTRIBUTION REQUIRES PTL AUTHORIZATION",
        "source_report": ({
            "version_number": version_number,
        } if recipient != "INTERNAL_REVIEWER" or layer != "DETAILED_WORKPAPERS" else {
            "report_id": report_id,
            "version_number": version_number,
            "document_id": document_id,
            "document_sha256": document_sha256,
            "contract_hash": contract_hash,
            "source_snapshot_sha256": source_snapshot_sha256,
        }),
        "metadata": projected_metadata,
        "source_lineage": projected_lineage,
        "sections": projected_sections,
        "projection_created_at": generated_at,
    }
    apply_additional_redactions(projection, request.additional_redactions, manifest)
    if recipient == "ALLOCATOR":
        serialized = str(projection).lower()
        forbidden = ("canonical_id", "source_snapshot_ref", "content_sha256", "source_snapshot_sha256", "contract_hash", "document_sha256", "workspace_id", "workspace_ref", "generated_by", "hypothesis", "workpaper", "remediation_comment", "raw_payload", "provider_name", "counterparty_name", "account_number")
        if any(x in serialized for x in forbidden):
            raise ReportDisclosureValidationError("Allocator projection failed the external-safe field exclusion guard")
    policy = {
        "policy_id": _POLICY_ID, "policy_version": _POLICY_VERSION,
        "disclosure_layer": layer, "recipient_class": recipient,
        "publication_authorized": False, "public_projection_supported": False,
        "external_distribution_supported": False,
        "section_selection": "SERVER_ALLOWLIST_WITH_OPTIONAL_REQUESTED_SUBSET",
        "field_policy": "RECURSIVE_FIELD_RESTRICTIONS_AND_FAIL_CLOSED_SECTION_PROJECTION",
        "manual_redactions_are_additive_only": True,
        "canonical_source_payloads_copied": False,
        "authorization_rechecked_at_access": True,
    }
    if len(manifest) > 5000:
        raise ReportDisclosureValidationError("Projection redaction manifest exceeds the 5000-entry governance limit")
    redaction_manifest = {"schema_version": "1.0", "entries": manifest, "redaction_count": len(manifest),
        "reason_counts": {reason: sum(1 for x in manifest if x["reason_code"] == reason) for reason in sorted({x["reason_code"] for x in manifest})}}
    return projection, redaction_manifest, policy

__all__ = ["ReportDisclosureConflict", "ReportDisclosureValidationError", "build_disclosure_projection", "apply_additional_redactions"]
