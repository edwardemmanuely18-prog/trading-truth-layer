/** Product-level output taxonomy. These codes describe derived outputs, not source Registry evidence types. */
export type DerivedArtifactTypeOption = { value: string; label: string; category: string };

export const DERIVED_ARTIFACT_TYPE_OPTIONS: DerivedArtifactTypeOption[] = [
  { value: "RECONCILIATION_REPORT", label: "Reconciliation report", category: "Analytical reports" },
  { value: "DISCREPANCY_ANALYSIS_REPORT", label: "Discrepancy analysis report", category: "Analytical reports" },
  { value: "INVESTIGATIVE_ANALYSIS_REPORT", label: "Investigative analysis report", category: "Analytical reports" },
  { value: "TEMPORAL_RECONSTRUCTION_REPORT", label: "Temporal reconstruction report", category: "Analytical reports" },
  { value: "VALUATION_REPORT", label: "Valuation report", category: "Analytical reports" },
  { value: "PERFORMANCE_ANALYSIS_REPORT", label: "Performance analysis report", category: "Analytical reports" },
  { value: "RISK_ASSESSMENT_REPORT", label: "Risk assessment report", category: "Analytical reports" },
  { value: "FORENSIC_EXAMINATION_REPORT", label: "Forensic examination report", category: "Analytical reports" },
  { value: "CONTROL_TEST_REPORT", label: "Control test report", category: "Analytical reports" },
  { value: "GOVERNANCE_ASSURANCE_REPORT", label: "Governance assurance report", category: "Analytical reports" },
  { value: "AUTHORITY_VALIDATION_REPORT", label: "Authority validation report", category: "Analytical reports" },
  { value: "VALIDATION_RESULTS_REPORT", label: "Validation results report", category: "Analytical reports" },
  { value: "COMPLIANCE_ASSESSMENT_REPORT", label: "Compliance assessment report", category: "Analytical reports" },
  { value: "DUE_DILIGENCE_REPORT", label: "Due diligence report", category: "Analytical reports" },
  { value: "REGULATORY_EXAMINATION_REPORT", label: "Regulatory examination report", category: "Analytical reports" },
  { value: "EVIDENCE_BUNDLE", label: "Evidence bundle", category: "Evidence compilations" },
  { value: "EVIDENCE_INDEX", label: "Evidence index", category: "Evidence compilations" },
  { value: "SOURCE_COMPARISON_DOSSIER", label: "Source comparison dossier", category: "Evidence compilations" },
  { value: "CHRONOLOGY_PACKAGE", label: "Chronology package", category: "Evidence compilations" },
  { value: "SOURCE_PROVENANCE_REPORT", label: "Source provenance report", category: "Evidence compilations" },
  { value: "AUDIT_TRAIL_EXPORT", label: "Audit trail export", category: "Evidence compilations" },
  { value: "NORMALIZED_DATASET", label: "Normalized dataset", category: "Data derivatives" },
  { value: "TRANSFORMED_DATASET", label: "Transformed dataset", category: "Data derivatives" },
  { value: "EXTRACTED_DATASET", label: "Extracted dataset", category: "Data derivatives" },
  { value: "RECONCILED_DATASET", label: "Reconciled dataset", category: "Data derivatives" },
  { value: "MERGED_DATASET", label: "Merged dataset", category: "Data derivatives" },
  { value: "DATA_QUALITY_REPORT", label: "Data quality report", category: "Data derivatives" },
  { value: "RECONCILIATION_SCHEDULE", label: "Reconciliation schedule", category: "Data derivatives" },
  { value: "REDACTED_DOCUMENT", label: "Redacted document", category: "Redacted derivatives" },
  { value: "REDACTED_DATASET", label: "Redacted dataset", category: "Redacted derivatives" },
  { value: "MINIMIZED_EVIDENCE_COPY", label: "Minimized evidence copy", category: "Redacted derivatives" },
  { value: "DIGITAL_FORENSIC_IMAGE", label: "Digital forensic image", category: "Technical and forensic outputs" },
  { value: "FILE_INTEGRITY_REPORT", label: "File integrity report", category: "Technical and forensic outputs" },
  { value: "TECHNICAL_EXAMINATION_RECORD", label: "Technical examination record", category: "Technical and forensic outputs" },
  { value: "FORENSIC_METADATA_EXPORT", label: "Forensic metadata export", category: "Technical and forensic outputs" },
  { value: "EXECUTION_MANIFEST", label: "Execution manifest", category: "Technical and forensic outputs" },
  { value: "TIMELINE_VISUALIZATION", label: "Timeline visualization", category: "Visualizations and models" },
  { value: "RELATIONSHIP_GRAPH", label: "Relationship graph", category: "Visualizations and models" },
  { value: "ANALYTICAL_CHART", label: "Analytical chart", category: "Visualizations and models" },
  { value: "MODEL_OUTPUT", label: "Model output", category: "Visualizations and models" },
  { value: "OTHER_APPROVED_DERIVATIVE", label: "Other approved derivative", category: "Other approved outputs" },
];

export const DERIVED_ARTIFACT_TYPE_GROUPS = Array.from(new Set(DERIVED_ARTIFACT_TYPE_OPTIONS.map((item) => item.category))).map((category) => ({
  category,
  options: DERIVED_ARTIFACT_TYPE_OPTIONS.filter((item) => item.category === category),
}));

export function derivedArtifactTypeLabel(code: string): string {
  return DERIVED_ARTIFACT_TYPE_OPTIONS.find((item) => item.value === code)?.label ?? code;
}
