from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping


class AnalysisValidationError(ValueError):
    """The analytical workpaper contract is invalid."""


class AnalysisConflict(RuntimeError):
    """The requested analytical transition conflicts with governed case state."""


ANALYTICAL_VIEWS = frozenset({
    "MARKET_ENVIRONMENT",
    "STRATEGY_PORTFOLIO_EXPOSURES",
    "FINANCING_LIQUIDITY",
    "OBSERVED_EVENTS",
    "OUTCOMES",
    "EVIDENCE_CLAIM_CONTEXT",
})
WORKPAPER_STATUSES = frozenset({"DRAFT", "SUBMITTED", "REVIEWED", "RETURNED", "SUPERSEDED"})
DISCREPANCY_TYPES = frozenset({
    "VALUE_MISMATCH", "TIMESTAMP_MISMATCH", "SCOPE_MISMATCH", "CLASSIFICATION_MISMATCH",
    "RECONCILIATION_BREAK", "MISSING_RECORD", "DUPLICATE_RECORD", "METHODOLOGY_DIVERGENCE",
    "OTHER",
})
SUPPORT_ASSESSMENTS = frozenset({"SUPPORTS", "CONTRADICTS", "MIXED", "INCONCLUSIVE", "NOT_TESTED"})
OUTPUT_OWNERS = frozenset({"TPS", "DAS", "TVS", "MARKET_ENVIRONMENT", "UCS", "EVIDENCE_REGISTRY"})
OUTPUT_TYPES = frozenset({"PERFORMANCE_RESULT", "DOMAIN_ANALYTICS_RESULT", "VERIFICATION_CERTIFICATE", "MARKET_CONTEXT_SNAPSHOT", "CLAIM_SNAPSHOT", "REGISTRY_SNAPSHOT"})
REFERENCE_TYPES = frozenset({"EVIDENCE_LINK", "TEMPORAL_RECORD", "TEMPORAL_RECONSTRUCTION", "HISTORICAL_REPLAY", "QUESTION", "HYPOTHESIS", "UCS_SNAPSHOT"})

# Only non-measurement lineage fields may cross into IIS. Metric payloads, curves,
# scores, raw evidence content, provider account IDs and transaction identifiers are excluded.
OUTPUT_METADATA_ALLOWLIST = frozenset({
    "result_id", "output_id", "certificate_id", "snapshot_id", "registry_snapshot_id",
    "composite_snapshot_id", "calculation_run_id", "version", "engine_version",
    "methodology_version", "analytics_version", "generated_at", "calculated_at",
    "published_at", "publicly_released_at", "limitations", "warnings",
    "snapshot_version", "snapshot_hash", "context_status", "market_scope_code",
    "scope_period_start", "scope_period_end",
})
_FORBIDDEN_OUTPUT_KEYS = frozenset({
    "metrics", "metric_values", "equity_curve", "trade_distribution", "pnl", "profit_factor",
    "max_drawdown", "sharpe", "sortino", "verification_score", "score", "certificate_payload",
    "canonical_payload", "raw_payload", "provider_payload", "account_id", "account_ids",
    "ticket_id", "deal_id", "order_id", "native_identifier", "provider_reference",
})


def _text(value: Any, name: str, minimum: int = 1, maximum: int = 2000) -> str:
    if not isinstance(value, str):
        raise AnalysisValidationError(f"{name} must be a string")
    value = value.strip()
    if not minimum <= len(value) <= maximum:
        raise AnalysisValidationError(f"{name} must contain {minimum} to {maximum} characters")
    return value


def _list(value: Any, name: str, *, minimum: int = 0, maximum: int = 250) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise AnalysisValidationError(f"{name} must be an array with {minimum} to {maximum} entries")
    out = [_text(v, f"{name} entry", 1, 256) for v in value]
    if len(out) != len(set(out)):
        raise AnalysisValidationError(f"{name} cannot contain duplicate references")
    return out


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()




def validate_workpaper_methodology(normalized: Mapping[str, Any], workplan: Mapping[str, Any],
                                   workplan_payload: Mapping[str, Any]) -> None:
    """Require methodology name/version to identify one exact approved-plan procedure."""
    procedures = workplan_payload.get("procedures")
    if not isinstance(procedures, list) or not procedures:
        raise AnalysisValidationError("The current approved workplan has no selectable methodology procedures")
    try:
        workplan_version = int(workplan.get("version_number"))
    except (TypeError, ValueError) as exc:
        raise AnalysisValidationError("The current approved workplan version is unavailable") from exc
    supplied_name = str(normalized.get("methodology_name") or "").strip()
    supplied_version = str(normalized.get("methodology_version") or "").strip()
    matches = []
    for procedure in procedures:
        if not isinstance(procedure, Mapping):
            continue
        procedure_code = str(procedure.get("procedure_code") or "").strip()
        procedure_title = str(procedure.get("title") or "").strip()
        if not procedure_code or not procedure_title:
            continue
        expected_version = f"WORKPLAN-{workplan_version}/{procedure_code}"
        if supplied_name == procedure_title and supplied_version == expected_version:
            matches.append(procedure)
    if len(matches) != 1:
        raise AnalysisValidationError(
            "Methodology name and version must match exactly one procedure in the current approved workplan"
        )


def normalize_workpaper(payload: Mapping[str, Any]) -> dict[str, Any]:
    view = str(payload.get("view_code") or "").strip().upper()
    if view not in ANALYTICAL_VIEWS:
        raise AnalysisValidationError("view_code must identify one of the six IIS analytical views")
    analysis_code = _text(payload.get("analysis_code"), "analysis_code", 2, 64).upper()
    title = _text(payload.get("title"), "title", 5, 240)
    objective = _text(payload.get("objective"), "objective", 12, 4000)
    method_name = _text(payload.get("methodology_name"), "methodology_name", 2, 200)
    method_version = _text(payload.get("methodology_version"), "methodology_version", 1, 96)
    assumptions = _list(payload.get("assumptions", []), "assumptions", maximum=100)
    limitations = _list(payload.get("limitations", []), "limitations", maximum=100)
    question_ids = _list(payload.get("question_ids", []), "question_ids", maximum=100)
    hypothesis_ids = _list(payload.get("hypothesis_ids", []), "hypothesis_ids", maximum=100)
    evidence_link_ids = _list(payload.get("evidence_link_ids", []), "evidence_link_ids", maximum=500)
    temporal_record_ids = _list(payload.get("temporal_record_ids", []), "temporal_record_ids", maximum=500)
    reconstruction_ids = _list(payload.get("reconstruction_ids", []), "reconstruction_ids", maximum=500)
    replay_ids = _list(payload.get("replay_ids", []), "replay_ids", maximum=100)
    idempotency_key = _text(payload.get("idempotency_key"), "idempotency_key", 8, 256)
    if not (evidence_link_ids or temporal_record_ids or reconstruction_ids or replay_ids or payload.get("claim_id")):
        raise AnalysisValidationError("workpaper requires at least one governed input reference or exact claim snapshot")
    claim_identity = None
    if payload.get("claim_id") is not None:
        try:
            claim_id = int(payload.get("claim_id"))
            claim_version = int(payload.get("claim_version"))
        except (TypeError, ValueError) as exc:
            raise AnalysisValidationError("claim_id and claim_version must be supplied together as positive integers") from exc
        if claim_id <= 0 or claim_version <= 0:
            raise AnalysisValidationError("claim_id and claim_version must be positive")
        claim_snapshot = _text(payload.get("composite_snapshot_id"), "composite_snapshot_id", 3, 256)
        claim_identity = {"claim_id": claim_id, "claim_version": claim_version, "composite_snapshot_id": claim_snapshot}
    elif any(payload.get(k) is not None for k in ("claim_version", "composite_snapshot_id")):
        raise AnalysisValidationError("claim version or snapshot cannot be supplied without claim_id")
    return {
        "analysis_code": analysis_code, "view_code": view, "title": title, "objective": objective,
        "methodology_name": method_name, "methodology_version": method_version,
        "assumptions": assumptions, "limitations": limitations,
        "question_ids": question_ids, "hypothesis_ids": hypothesis_ids,
        "evidence_link_ids": evidence_link_ids, "temporal_record_ids": temporal_record_ids,
        "reconstruction_ids": reconstruction_ids, "replay_ids": replay_ids,
        "claim_identity": claim_identity, "idempotency_key": idempotency_key,
    }


def normalize_discrepancy(payload: Mapping[str, Any]) -> dict[str, Any]:
    kind = str(payload.get("discrepancy_type") or "").strip().upper()
    if kind not in DISCREPANCY_TYPES:
        raise AnalysisValidationError("unsupported discrepancy_type")
    source_refs = _list(payload.get("source_reference_ids"), "source_reference_ids", minimum=2, maximum=100)
    explanations = _list(payload.get("alternative_explanations", []), "alternative_explanations", maximum=30)
    limitations = _list(payload.get("limitations", []), "limitations", maximum=50)
    return {
        "discrepancy_type": kind,
        "statement": _text(payload.get("statement"), "statement", 16, 8000),
        "observed_difference": _text(payload.get("observed_difference"), "observed_difference", 4, 4000),
        "alternative_explanations": explanations,
        "materiality_context": _text(payload.get("materiality_context"), "materiality_context", 8, 2000),
        "limitations": limitations,
        "source_reference_ids": source_refs,
        "idempotency_key": _text(payload.get("idempotency_key"), "idempotency_key", 8, 256),
    }


def normalize_hypothesis_examination(payload: Mapping[str, Any]) -> dict[str, Any]:
    assessment = str(payload.get("support_assessment") or "").strip().upper()
    if assessment not in SUPPORT_ASSESSMENTS:
        raise AnalysisValidationError("support_assessment must be SUPPORTS, CONTRADICTS, MIXED, INCONCLUSIVE or NOT_TESTED")
    source_refs = _list(payload.get("source_reference_ids"), "source_reference_ids", minimum=1, maximum=200)
    limitations = _list(payload.get("limitations", []), "limitations", maximum=100)
    return {
        "hypothesis_id": _text(payload.get("hypothesis_id"), "hypothesis_id", 5, 256),
        "support_assessment": assessment,
        "examination_basis": _text(payload.get("examination_basis"), "examination_basis", 16, 6000),
        "reasoning": _text(payload.get("reasoning"), "reasoning", 24, 10000),
        "source_reference_ids": source_refs,
        "limitations": limitations,
        "idempotency_key": _text(payload.get("idempotency_key"), "idempotency_key", 8, 256),
    }


def normalize_output_reference(payload: Mapping[str, Any]) -> dict[str, Any]:
    owner = str(payload.get("output_owner") or "").strip().upper()
    output_type = str(payload.get("output_type") or "").strip().upper()
    if owner not in OUTPUT_OWNERS or output_type not in OUTPUT_TYPES:
        raise AnalysisValidationError("output owner/type is not a supported canonical analytical authority")
    if (owner, output_type) not in {
        ("TPS", "PERFORMANCE_RESULT"), ("DAS", "DOMAIN_ANALYTICS_RESULT"),
        ("TVS", "VERIFICATION_CERTIFICATE"), ("MARKET_ENVIRONMENT", "MARKET_CONTEXT_SNAPSHOT"),
        ("UCS", "CLAIM_SNAPSHOT"), ("EVIDENCE_REGISTRY", "REGISTRY_SNAPSHOT"),
    }:
        raise AnalysisValidationError("output_type does not match its canonical owner")
    metadata = payload.get("reference_metadata")
    if not isinstance(metadata, Mapping):
        raise AnalysisValidationError("reference_metadata must be an object containing lineage metadata only")
    forbidden = _FORBIDDEN_OUTPUT_KEYS.intersection(str(k).lower() for k in metadata.keys())
    if forbidden:
        raise AnalysisValidationError("canonical metric or raw evidence payloads cannot be copied into IIS")
    safe = {str(k): v for k, v in metadata.items() if str(k) in OUTPUT_METADATA_ALLOWLIST}
    if not safe:
        raise AnalysisValidationError("reference_metadata contains no permitted lineage fields")
    for key in ("limitations", "warnings"):
        if key in safe:
            safe[key] = _list(safe[key], key, maximum=100)
    output_id = payload.get("output_id") or safe.get("result_id") or safe.get("output_id") or safe.get("certificate_id") or safe.get("snapshot_id") or safe.get("composite_snapshot_id")
    output_id = _text(output_id, "output_id", 3, 256)
    return {
        "output_owner": owner, "output_type": output_type,
        "output_id": output_id,
        "output_version": _text(str(payload.get("output_version") or safe.get("version") or safe.get("analytics_version") or "UNSPECIFIED"), "output_version", 1, 128),
        "snapshot_id": safe.get("snapshot_id") or safe.get("composite_snapshot_id") or safe.get("registry_snapshot_id"),
        "engine_version": safe.get("engine_version"),
        "methodology_version": safe.get("methodology_version"),
        "calculated_at": safe.get("calculated_at") or safe.get("generated_at"),
        "published_at": safe.get("publicly_released_at") or safe.get("published_at"),
        "reference_metadata": safe,
        "idempotency_key": _text(payload.get("idempotency_key"), "idempotency_key", 8, 256),
    }


def normalize_review(payload: Mapping[str, Any]) -> dict[str, str]:
    decision = str(payload.get("decision") or "").strip().upper()
    if decision not in {"ACCEPTED", "RETURNED"}:
        raise AnalysisValidationError("decision must be ACCEPTED or RETURNED")
    return {"decision": decision, "rationale": _text(payload.get("rationale"), "rationale", 24, 6000)}


def safe_ucs_output_references(snapshot: Mapping[str, Any], *, workspace_id: int, claim_id: int, version_number: int, composite_snapshot_id: str) -> dict[str, Any]:
    """Extract only safe lineage pointers from an exact canonical UCS snapshot."""
    if not isinstance(snapshot, Mapping):
        raise AnalysisValidationError("canonical UCS snapshot must be an object")
    if int(snapshot.get("workspace_id") or -1) != int(workspace_id):
        raise AnalysisValidationError("UCS snapshot workspace does not match the case")
    if int(snapshot.get("claim_id") or -1) != int(claim_id) or int(snapshot.get("version_number") or -1) != int(version_number):
        raise AnalysisValidationError("UCS snapshot claim version does not match the case")
    actual_snapshot = snapshot.get("composite_snapshot_id") or snapshot.get("snapshot_id")
    if str(actual_snapshot or "") != str(composite_snapshot_id):
        raise AnalysisValidationError("UCS composite snapshot identity does not match the case")
    def pick(meta: Any) -> dict[str, Any]:
        if not isinstance(meta, Mapping):
            return {}
        return {str(k): v for k, v in meta.items() if str(k) in OUTPUT_METADATA_ALLOWLIST and str(k).lower() not in _FORBIDDEN_OUTPUT_KEYS}
    tps = pick(snapshot.get("performance_meta"))
    tvs = pick(snapshot.get("verification_meta"))
    das = pick(snapshot.get("das_result"))
    # Snapshot table pointers are canonical IDs even when the bundle omits richer metadata.
    if snapshot.get("performance_snapshot_id"):
        tps.setdefault("snapshot_id", str(snapshot["performance_snapshot_id"]))
    if snapshot.get("verification_snapshot_id"):
        tvs.setdefault("snapshot_id", str(snapshot["verification_snapshot_id"]))
    if snapshot.get("evidence_snapshot_id"):
        evidence = {"snapshot_id": str(snapshot["evidence_snapshot_id"])}
    else:
        evidence = {}
    # Some UCS bundle versions store TPS/TVS/DAS references under canonical envelope names.
    if not tps:
        tps = pick(snapshot.get("tps_result"))
    if not tvs:
        tvs = pick(snapshot.get("tvs_certificate"))
    if not das:
        das = pick(snapshot.get("das_result"))
    result = {
        "workspace_id": int(workspace_id), "claim_id": int(claim_id),
        "version_number": int(version_number), "composite_snapshot_id": str(composite_snapshot_id),
        "calculation_run_id": snapshot.get("calculation_run_id"),
        "generated_at": snapshot.get("generated_at"),
        "TPS": tps, "TVS": tvs, "DAS": das, "EVIDENCE": evidence,
    }
    return result


__all__ = [
    "AnalysisValidationError", "AnalysisConflict", "ANALYTICAL_VIEWS", "WORKPAPER_STATUSES",
    "DISCREPANCY_TYPES", "SUPPORT_ASSESSMENTS", "OUTPUT_OWNERS", "OUTPUT_TYPES",
    "normalize_workpaper", "normalize_discrepancy", "normalize_hypothesis_examination",
    "normalize_output_reference", "normalize_review", "safe_ucs_output_references", "sha256_json",
]
