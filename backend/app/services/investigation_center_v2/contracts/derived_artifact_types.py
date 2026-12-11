from __future__ import annotations

from typing import Any

# Stable, product-level artifact type vocabulary shared by workplan procedures,
# workpaper provenance resolution and Derived Artifact registration.
# These are output types, not source evidence types in the canonical Registry.
DERIVED_ARTIFACT_TYPE_CATALOG: tuple[dict[str, str], ...] = (
    {"code": "RECONCILIATION_REPORT", "label": "Reconciliation report", "category": "Analytical reports"},
    {"code": "DISCREPANCY_ANALYSIS_REPORT", "label": "Discrepancy analysis report", "category": "Analytical reports"},
    {"code": "INVESTIGATIVE_ANALYSIS_REPORT", "label": "Investigative analysis report", "category": "Analytical reports"},
    {"code": "TEMPORAL_RECONSTRUCTION_REPORT", "label": "Temporal reconstruction report", "category": "Analytical reports"},
    {"code": "VALUATION_REPORT", "label": "Valuation report", "category": "Analytical reports"},
    {"code": "PERFORMANCE_ANALYSIS_REPORT", "label": "Performance analysis report", "category": "Analytical reports"},
    {"code": "RISK_ASSESSMENT_REPORT", "label": "Risk assessment report", "category": "Analytical reports"},
    {"code": "FORENSIC_EXAMINATION_REPORT", "label": "Forensic examination report", "category": "Analytical reports"},
    {"code": "CONTROL_TEST_REPORT", "label": "Control test report", "category": "Analytical reports"},
    {"code": "GOVERNANCE_ASSURANCE_REPORT", "label": "Governance assurance report", "category": "Analytical reports"},
    {"code": "AUTHORITY_VALIDATION_REPORT", "label": "Authority validation report", "category": "Analytical reports"},
    {"code": "VALIDATION_RESULTS_REPORT", "label": "Validation results report", "category": "Analytical reports"},
    {"code": "COMPLIANCE_ASSESSMENT_REPORT", "label": "Compliance assessment report", "category": "Analytical reports"},
    {"code": "DUE_DILIGENCE_REPORT", "label": "Due diligence report", "category": "Analytical reports"},
    {"code": "REGULATORY_EXAMINATION_REPORT", "label": "Regulatory examination report", "category": "Analytical reports"},
    {"code": "EVIDENCE_BUNDLE", "label": "Evidence bundle", "category": "Evidence compilations"},
    {"code": "EVIDENCE_INDEX", "label": "Evidence index", "category": "Evidence compilations"},
    {"code": "SOURCE_COMPARISON_DOSSIER", "label": "Source comparison dossier", "category": "Evidence compilations"},
    {"code": "CHRONOLOGY_PACKAGE", "label": "Chronology package", "category": "Evidence compilations"},
    {"code": "SOURCE_PROVENANCE_REPORT", "label": "Source provenance report", "category": "Evidence compilations"},
    {"code": "AUDIT_TRAIL_EXPORT", "label": "Audit trail export", "category": "Evidence compilations"},
    {"code": "NORMALIZED_DATASET", "label": "Normalized dataset", "category": "Data derivatives"},
    {"code": "TRANSFORMED_DATASET", "label": "Transformed dataset", "category": "Data derivatives"},
    {"code": "EXTRACTED_DATASET", "label": "Extracted dataset", "category": "Data derivatives"},
    {"code": "RECONCILED_DATASET", "label": "Reconciled dataset", "category": "Data derivatives"},
    {"code": "MERGED_DATASET", "label": "Merged dataset", "category": "Data derivatives"},
    {"code": "DATA_QUALITY_REPORT", "label": "Data quality report", "category": "Data derivatives"},
    {"code": "RECONCILIATION_SCHEDULE", "label": "Reconciliation schedule", "category": "Data derivatives"},
    {"code": "REDACTED_DOCUMENT", "label": "Redacted document", "category": "Redacted derivatives"},
    {"code": "REDACTED_DATASET", "label": "Redacted dataset", "category": "Redacted derivatives"},
    {"code": "MINIMIZED_EVIDENCE_COPY", "label": "Minimized evidence copy", "category": "Redacted derivatives"},
    {"code": "DIGITAL_FORENSIC_IMAGE", "label": "Digital forensic image", "category": "Technical and forensic outputs"},
    {"code": "FILE_INTEGRITY_REPORT", "label": "File integrity report", "category": "Technical and forensic outputs"},
    {"code": "TECHNICAL_EXAMINATION_RECORD", "label": "Technical examination record", "category": "Technical and forensic outputs"},
    {"code": "FORENSIC_METADATA_EXPORT", "label": "Forensic metadata export", "category": "Technical and forensic outputs"},
    {"code": "EXECUTION_MANIFEST", "label": "Execution manifest", "category": "Technical and forensic outputs"},
    {"code": "TIMELINE_VISUALIZATION", "label": "Timeline visualization", "category": "Visualizations and models"},
    {"code": "RELATIONSHIP_GRAPH", "label": "Relationship graph", "category": "Visualizations and models"},
    {"code": "ANALYTICAL_CHART", "label": "Analytical chart", "category": "Visualizations and models"},
    {"code": "MODEL_OUTPUT", "label": "Model output", "category": "Visualizations and models"},
    {"code": "OTHER_APPROVED_DERIVATIVE", "label": "Other approved derivative", "category": "Other approved outputs"},
)
DERIVED_ARTIFACT_TYPES = frozenset(item["code"] for item in DERIVED_ARTIFACT_TYPE_CATALOG)
DERIVED_ARTIFACT_TYPE_BY_CODE = {item["code"]: item for item in DERIVED_ARTIFACT_TYPE_CATALOG}


def normalize_derived_artifact_type(value: Any, *, field: str = "artifact_type") -> str:
    code = str(value or "").strip().upper()
    if code not in DERIVED_ARTIFACT_TYPES:
        raise ValueError(f"{field} must be selected from the approved Derived Artifact type catalogue")
    return code


def normalize_supported_artifact_types(value: Any, *, field: str = "supported_artifact_types") -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 100:
        raise ValueError(f"{field} must be an array containing no more than 100 approved artifact types")
    values = [normalize_derived_artifact_type(item, field=field) for item in value]
    if len(values) != len(set(values)):
        raise ValueError(f"{field} cannot contain duplicate artifact types")
    return values


def procedure_supports_artifact_type(procedure: Any, artifact_type: str) -> bool:
    if not isinstance(procedure, dict):
        return False
    declared = procedure.get("supported_artifact_types")
    if not isinstance(declared, list):
        return False
    return artifact_type in {str(item).strip().upper() for item in declared}


__all__ = [
    "DERIVED_ARTIFACT_TYPE_CATALOG", "DERIVED_ARTIFACT_TYPES", "DERIVED_ARTIFACT_TYPE_BY_CODE",
    "normalize_derived_artifact_type", "normalize_supported_artifact_types", "procedure_supports_artifact_type",
]
