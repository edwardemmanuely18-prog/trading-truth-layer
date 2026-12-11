-- Read-only postcheck for IIS-04 IEC automated correlation V1.0.
SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'ttl_iis_evidence_acquisition_requests_v2'
  AND indexname IN (
    'uq_iis_iec_acquisition_workspace_correlation',
    'uq_iis_iec_acquisition_workspace_external_request'
  )
ORDER BY indexname;

SELECT
  COUNT(*) AS acquisition_request_rows,
  COUNT(DISTINCT (workspace_id, correlation_id)) AS distinct_workspace_correlations,
  COUNT(*) FILTER (WHERE iec_request_id IS NOT NULL) AS requests_with_iec_identity,
  COUNT(DISTINCT (workspace_id, iec_request_id)) FILTER (WHERE iec_request_id IS NOT NULL) AS distinct_workspace_iec_identities
FROM ttl_iis_evidence_acquisition_requests_v2;
