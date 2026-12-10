"""IIS-08-02 investigation report contracts.

Contracts preserve governed references to canonical source records. They do not
copy evidence payloads, issue verification opinions, authorize publication, or
change source-domain records.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping

from .identifiers import ContractValidationError, validate_opaque_id, validate_positive_integer


class ReportContractValidationError(ValueError):
    """Invalid IIS investigation report contract."""


REPORT_TYPES = frozenset({
    "EXECUTIVE_INVESTIGATION_SUMMARY",
    "DETAILED_INVESTIGATION_REPORT",
    "EVIDENCE_DISCREPANCY_REPORT",
    "TEMPORAL_RECONSTRUCTION_REPORT",
    "FINANCIAL_RECONCILIATION_INVESTIGATION_REPORT",
    "INSTITUTIONAL_EVENT_REPORT",
    "ACTION_FOLLOW_UP_REPORT",
})
REPORT_AUDIENCES = frozenset({
    "INTERNAL_REVIEWER",
    "MANAGEMENT",
    "ALLOCATOR",
    "AUTHORIZED_EXTERNAL",
    "PUBLIC",
})
DISCLOSURE_LAYERS = frozenset({
    "EXECUTIVE_SUMMARY",
    "INVESTIGATIVE_ASSESSMENT",
    "DETAILED_WORKPAPERS",
})
REPORT_CLASSIFICATIONS = frozenset({"INTERNAL", "CONFIDENTIAL", "RESTRICTED"})
REPORT_LAYOUTS = frozenset({
    "institutional_standard",
    "executive_brief",
    "technical_report",
    "evidence_report",
})
SOURCE_DOMAINS = frozenset({
    "IIS",
    "EVIDENCE_REGISTRY",
    "UCS",
    "TVS",
    "MARKET_ENVIRONMENT",
    "TRUST_INTELLIGENCE",
    "IEC",
    "AUTHORIZATION_V2",
    "REPORTING_V2",
})
SOURCE_RELATIONSHIPS = frozenset({
    "SUPPORTS",
    "CONTRADICTS",
    "CONTEXTUALIZES",
    "LIMITS",
    "DERIVED_FROM",
    "REFERENCES",
})
REVIEW_DECISIONS = frozenset({"RECOMMEND_APPROVAL", "RETURN_FOR_REVISION", "DECLINE"})
APPROVAL_DECISIONS = frozenset({"APPROVE", "RETURN_FOR_REVISION", "DECLINE_APPROVAL"})
AUDIENCE_DISCLOSURE_LAYERS = {
    "INTERNAL_REVIEWER": frozenset({"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT", "DETAILED_WORKPAPERS"}),
    "MANAGEMENT": frozenset({"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT", "DETAILED_WORKPAPERS"}),
    "ALLOCATOR": frozenset({"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT"}),
    "AUTHORIZED_EXTERNAL": frozenset({"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT"}),
    "PUBLIC": frozenset({"EXECUTIVE_SUMMARY"}),
}
IIS_SOURCE_OBJECTS = frozenset({
    "FINDING_VERSION", "CONCLUSION_VERSION", "EVIDENCE_LINK", "ACTION_VERSION",
    "ANALYSIS_WORKPAPER", "TEMPORAL_RECONSTRUCTION", "HISTORICAL_REPLAY",
})

_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


def _object(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ReportContractValidationError(f"{field} must be an object")
    return value


def _strict(value: Mapping[str, Any], allowed: set[str], field: str) -> None:
    extra = set(value) - allowed
    if extra:
        raise ReportContractValidationError(f"Unsupported {field} fields: {sorted(str(x) for x in extra)}")


def _text(value: Any, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise ReportContractValidationError(f"{field} must be text")
    normalized = value.strip()
    if not minimum <= len(normalized) <= maximum:
        raise ReportContractValidationError(f"{field} must contain {minimum} to {maximum} characters")
    return normalized


def _enum(value: Any, field: str, allowed: frozenset[str]) -> str:
    normalized = _text(value, field, 2, 96).upper()
    if normalized not in allowed:
        raise ReportContractValidationError(f"{field} must be one of: {', '.join(sorted(allowed))}")
    return normalized


def _id(value: Any, field: str) -> str:
    try:
        return validate_opaque_id(value, field)
    except ContractValidationError as exc:
        raise ReportContractValidationError(str(exc)) from exc


def _idempotency_key(value: Any) -> str:
    normalized = _id(value, "idempotency_key")
    if not 8 <= len(normalized) <= 256:
        raise ReportContractValidationError("idempotency_key must contain 8 to 256 characters")
    return normalized


def _text_list(value: Any, field: str, *, minimum: int, maximum: int, item_maximum: int = 1000) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ReportContractValidationError(f"{field} must contain {minimum} to {maximum} entries")
    result = [_text(item, f"{field} entry", 1, item_maximum) for item in value]
    if len(set(result)) != len(result):
        raise ReportContractValidationError(f"{field} cannot contain duplicate entries")
    return result


def normalize_methodology_criteria(payload: Any) -> list[str] | list[dict[str, Any]]:
    """Validate legacy summary strings or complete governed assessment criteria.

    New IIS assessment criteria are retained as structured records so a report
    cannot lose the distinction between the question, criterion statement,
    evaluation method, acceptance/failure conditions and evidence requirements.
    Historical report contracts using short string criteria remain readable.
    """
    field = "methodology.criteria"
    if not isinstance(payload, list) or not 1 <= len(payload) <= 50:
        raise ReportContractValidationError(f"{field} must contain 1 to 50 entries")

    # Backward compatibility: preserve the original contract for historic
    # report versions. Do not reinterpret or silently expand legacy text.
    if all(isinstance(item, str) for item in payload):
        return _text_list(payload, field, minimum=1, maximum=50, item_maximum=1000)

    if not all(isinstance(item, Mapping) for item in payload):
        raise ReportContractValidationError(
            f"{field} must contain either legacy text entries or structured assessment-criteria objects"
        )

    normalized: list[dict[str, Any]] = []
    identities: set[tuple[str, str]] = set()
    statement_identities: set[tuple[str, str]] = set()
    for index, raw in enumerate(payload, start=1):
        item = _object(raw, f"{field}[{index}]")
        _strict(item, {
            "question_id", "question_code", "criterion_code", "statement",
            "evaluation_method", "acceptance_condition", "failure_condition",
            "evidence_requirements",
        }, f"{field}[{index}]")
        question_id = _id(item.get("question_id"), f"{field}[{index}].question_id")
        question_code_value = item.get("question_code")
        question_code = (
            _text(question_code_value, f"{field}[{index}].question_code", 2, 32)
            if question_code_value is not None else None
        )
        criterion_code = _text(item.get("criterion_code"), f"{field}[{index}].criterion_code", 2, 32)
        statement = _text(item.get("statement"), f"{field}[{index}].statement", 12, 4000)
        evaluation_method = _text(item.get("evaluation_method"), f"{field}[{index}].evaluation_method", 12, 8000)
        acceptance_condition = _text(item.get("acceptance_condition"), f"{field}[{index}].acceptance_condition", 12, 4000)
        failure_condition = _text(item.get("failure_condition"), f"{field}[{index}].failure_condition", 12, 4000)
        evidence_requirements = _text_list(
            item.get("evidence_requirements"),
            f"{field}[{index}].evidence_requirements",
            minimum=1,
            maximum=30,
            item_maximum=1000,
        )
        identity = (question_id, criterion_code.casefold())
        statement_identity = (question_id, statement.casefold())
        if identity in identities:
            raise ReportContractValidationError(
                f"{field} cannot contain duplicate criterion codes for the same approved question"
            )
        if statement_identity in statement_identities:
            raise ReportContractValidationError(
                f"{field} cannot contain duplicate criterion statements for the same approved question"
            )
        identities.add(identity)
        statement_identities.add(statement_identity)
        normalized.append({
            "question_id": question_id,
            "question_code": question_code,
            "criterion_code": criterion_code,
            "statement": statement,
            "evaluation_method": evaluation_method,
            "acceptance_condition": acceptance_condition,
            "failure_condition": failure_condition,
            "evidence_requirements": evidence_requirements,
        })

    # Keep a conservative aggregate ceiling in addition to per-field limits.
    if len(canonical_json(normalized)) > 500_000:
        raise ReportContractValidationError(f"{field} exceeds the 500,000-character aggregate contract limit")
    return normalized


def _sha256(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _SHA256.fullmatch(value.strip()):
        raise ReportContractValidationError(f"{field} must be a 64-character hexadecimal SHA-256")
    return value.strip().lower()


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _source_reference(value: Any) -> dict[str, Any]:
    item = _object(value, "source reference")
    allowed = {
        "source_domain", "object_type", "canonical_id", "source_version",
        "source_snapshot_ref", "content_sha256", "relationship", "scope",
    }
    _strict(item, allowed, "source reference")
    domain = _text(item.get("source_domain"), "source_domain", 2, 64).upper()
    if domain not in SOURCE_DOMAINS:
        raise ReportContractValidationError("source_domain is not an approved TTL source domain")
    source_version = _text(item.get("source_version"), "source_version", 1, 96)
    if source_version.strip().lower() in {"latest", "current", "head", "unversioned"}:
        raise ReportContractValidationError("source_version must identify an exact immutable source version, not a moving alias")
    snapshot_ref = item.get("source_snapshot_ref")
    snapshot_ref = _text(snapshot_ref, "source_snapshot_ref", 1, 300) if snapshot_ref is not None else None
    content_hash = _sha256(item.get("content_sha256"), "content_sha256")
    if snapshot_ref is None and content_hash is None:
        raise ReportContractValidationError("source reference requires an exact source_snapshot_ref or content_sha256")
    object_type = _text(item.get("object_type"), "object_type", 2, 96).upper()
    if domain == "IIS":
        if content_hash is None:
            raise ReportContractValidationError("IIS-owned source references require their canonical content_sha256")
        if object_type not in IIS_SOURCE_OBJECTS:
            raise ReportContractValidationError(
                "IIS source object_type must identify a supported immutable finding, conclusion, evidence, action, workpaper or temporal record"
            )
        if object_type in {"FINDING_VERSION", "CONCLUSION_VERSION", "ACTION_VERSION", "ANALYSIS_WORKPAPER", "EVIDENCE_LINK"}:
            try:
                source_version_number = validate_positive_integer(source_version, "source_version")
            except ContractValidationError as exc:
                raise ReportContractValidationError(str(exc)) from exc
            source_version = str(source_version_number)
        elif object_type in {"TEMPORAL_RECONSTRUCTION", "HISTORICAL_REPLAY"} and source_version != "1":
            raise ReportContractValidationError(f"{object_type} references use immutable canonical source_version '1'")
    relationship = _enum(item.get("relationship", "REFERENCES"), "relationship", SOURCE_RELATIONSHIPS)
    scope = item.get("scope")
    if scope is not None:
        scope = _text(scope, "source_reference.scope", 1, 500)
    return {
        "source_domain": domain,
        "object_type": object_type,
        "canonical_id": _id(item.get("canonical_id"), "canonical_id"),
        "source_version": source_version,
        "source_snapshot_ref": snapshot_ref,
        "content_sha256": content_hash,
        "relationship": relationship,
        "scope": scope,
    }


def normalize_methodology(payload: Any) -> dict[str, Any]:
    item = _object(payload, "methodology")
    _strict(item, {
        "methodology_ref", "methodology_name", "methodology_version", "description",
        "criteria", "assumptions", "exclusions", "limitations",
    }, "methodology")
    return {
        "methodology_ref": _id(item.get("methodology_ref"), "methodology_ref"),
        "methodology_name": _text(item.get("methodology_name"), "methodology_name", 2, 200),
        "methodology_version": _text(item.get("methodology_version"), "methodology_version", 1, 96),
        "description": _text(item.get("description"), "methodology.description", 12, 4000),
        "criteria": normalize_methodology_criteria(item.get("criteria")),
        "assumptions": _text_list(item.get("assumptions", []), "methodology.assumptions", minimum=0, maximum=50, item_maximum=1000),
        "exclusions": _text_list(item.get("exclusions", []), "methodology.exclusions", minimum=0, maximum=50, item_maximum=1000),
        "limitations": _text_list(item.get("limitations", []), "methodology.limitations", minimum=0, maximum=100, item_maximum=2000),
    }


def normalize_source_references(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, list) or not 1 <= len(payload) <= 500:
        raise ReportContractValidationError("source_references must contain 1 to 500 canonical source references")
    references = [_source_reference(item) for item in payload]
    for item in references:
        if item["source_domain"] == "IIS" and item["object_type"] in {"INVESTIGATION_CASE", "SCOPE_VERSION"}:
            raise ReportContractValidationError(
                "INVESTIGATION_CASE and SCOPE_VERSION are captured automatically in the source snapshot"
            )
    identities = [
        (item["source_domain"], item["object_type"], item["canonical_id"], item["source_version"], item["source_snapshot_ref"])
        for item in references
    ]
    if len(set(identities)) != len(identities):
        raise ReportContractValidationError("source_references cannot contain duplicate canonical identities")
    return sorted(references, key=lambda item: (
        item["source_domain"], item["object_type"], item["canonical_id"], item["source_version"], item["source_snapshot_ref"] or ""
    ))


def normalize_report_contract(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize one immutable report-version contract payload."""
    item = _object(payload, "report contract")
    _strict(item, {
        "report_type", "title", "purpose", "audience", "disclosure_layer", "classification",
        "scope_version_id", "scope_version_number", "methodology", "source_references",
        "layout_id", "layout_version", "idempotency_key",
    }, "report contract")
    report_type = _enum(item.get("report_type"), "report_type", REPORT_TYPES)
    audience = _enum(item.get("audience"), "audience", REPORT_AUDIENCES)
    classification = _enum(item.get("classification"), "classification", REPORT_CLASSIFICATIONS)
    disclosure_layer = _enum(item.get("disclosure_layer"), "disclosure_layer", DISCLOSURE_LAYERS)
    if disclosure_layer not in AUDIENCE_DISCLOSURE_LAYERS[audience]:
        raise ReportContractValidationError(
            f"{disclosure_layer} is not permitted for the {audience} audience contract"
        )
    layout_id = _text(item.get("layout_id", "institutional_standard"), "layout_id", 2, 64)
    if layout_id not in REPORT_LAYOUTS:
        raise ReportContractValidationError("layout_id is not supported by Reporting V2")
    try:
        scope_version_number = validate_positive_integer(item.get("scope_version_number"), "scope_version_number")
    except ContractValidationError as exc:
        raise ReportContractValidationError(str(exc)) from exc
    return {
        "report_type": report_type,
        "title": _text(item.get("title"), "title", 5, 300),
        "purpose": _text(item.get("purpose"), "purpose", 12, 2000),
        "audience": audience,
        "disclosure_layer": disclosure_layer,
        "classification": classification,
        "scope_version_id": _id(item.get("scope_version_id"), "scope_version_id"),
        "scope_version_number": scope_version_number,
        "methodology": normalize_methodology(item.get("methodology")),
        "source_references": normalize_source_references(item.get("source_references")),
        "layout_id": layout_id,
        "layout_version": _text(item.get("layout_version", "1.0.0"), "layout_version", 1, 32),
        "idempotency_key": _idempotency_key(item.get("idempotency_key")),
    }


def normalize_report_review(payload: Mapping[str, Any]) -> dict[str, str]:
    item = _object(payload, "report review")
    _strict(item, {"decision", "rationale", "idempotency_key"}, "report review")
    decision = _enum(item.get("decision"), "decision", REVIEW_DECISIONS)
    return {
        "decision": decision,
        "rationale": _text(item.get("rationale"), "rationale", 16, 4000),
        "idempotency_key": _idempotency_key(item.get("idempotency_key")),
    }


def normalize_report_approval(payload: Mapping[str, Any]) -> dict[str, str]:
    item = _object(payload, "report approval")
    _strict(item, {"decision", "rationale", "idempotency_key"}, "report approval")
    decision = _enum(item.get("decision"), "decision", APPROVAL_DECISIONS)
    return {
        "decision": decision,
        "rationale": _text(item.get("rationale"), "rationale", 16, 4000),
        "idempotency_key": _idempotency_key(item.get("idempotency_key")),
    }


__all__ = [
    "ReportContractValidationError", "REPORT_TYPES", "REPORT_AUDIENCES", "DISCLOSURE_LAYERS",
    "REPORT_CLASSIFICATIONS", "REPORT_LAYOUTS", "SOURCE_DOMAINS", "SOURCE_RELATIONSHIPS",
    "REVIEW_DECISIONS", "APPROVAL_DECISIONS", "AUDIENCE_DISCLOSURE_LAYERS", "IIS_SOURCE_OBJECTS",
    "canonical_json", "sha256_json",
    "normalize_methodology_criteria", "normalize_methodology", "normalize_source_references", "normalize_report_contract",
    "normalize_report_review", "normalize_report_approval",
]
