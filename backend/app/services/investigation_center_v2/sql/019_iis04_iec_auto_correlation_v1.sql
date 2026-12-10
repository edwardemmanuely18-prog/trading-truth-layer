BEGIN;

-- IIS-04 V1.0: enforce one prepared correlation and one IEC request identity
-- per workspace. The request and canonical evidence records remain owned by
-- their existing domains; this adds indexes only to the IIS coordination table.

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM ttl_iis_evidence_acquisition_requests_v2
        GROUP BY workspace_id, correlation_id
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION 'IIS-04 preflight failed: duplicate workspace/correlation_id values exist';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM ttl_iis_evidence_acquisition_requests_v2
        WHERE iec_request_id IS NOT NULL
        GROUP BY workspace_id, iec_request_id
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION 'IIS-04 preflight failed: duplicate workspace/iec_request_id values exist';
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_iec_acquisition_workspace_correlation
    ON ttl_iis_evidence_acquisition_requests_v2 (workspace_id, correlation_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_iis_iec_acquisition_workspace_external_request
    ON ttl_iis_evidence_acquisition_requests_v2 (workspace_id, iec_request_id)
    WHERE iec_request_id IS NOT NULL;

COMMIT;
