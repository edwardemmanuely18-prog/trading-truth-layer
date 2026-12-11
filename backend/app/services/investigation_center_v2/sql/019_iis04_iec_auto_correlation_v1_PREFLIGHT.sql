-- Read-only preflight for IIS-04 IEC automated correlation V1.0.
-- Stop and investigate any returned duplicate groups before applying the overlay.
SELECT workspace_id, correlation_id, COUNT(*) AS duplicate_count
FROM ttl_iis_evidence_acquisition_requests_v2
GROUP BY workspace_id, correlation_id
HAVING COUNT(*) > 1
ORDER BY workspace_id, correlation_id;

SELECT workspace_id, iec_request_id, COUNT(*) AS duplicate_count
FROM ttl_iis_evidence_acquisition_requests_v2
WHERE iec_request_id IS NOT NULL
GROUP BY workspace_id, iec_request_id
HAVING COUNT(*) > 1
ORDER BY workspace_id, iec_request_id;

SELECT to_regclass('public.ttl_iis_evidence_acquisition_requests_v2') AS required_table;
