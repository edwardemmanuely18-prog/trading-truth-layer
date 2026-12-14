-- Read-only finalization readiness check. No trigger is installed by this script.
SELECT
  (SELECT count(*) FROM public.integrity_alerts) AS source_alert_rows,
  (SELECT count(*) FROM public.ttl_integrity_alert_state_current_v2) AS state_rows,
  (SELECT count(*) FROM public.integrity_alerts a
    LEFT JOIN public.ttl_integrity_alert_state_current_v2 s
      ON s.alert_id=a.id AND s.workspace_id=a.workspace_id
    WHERE s.alert_id IS NULL) AS alerts_without_state,
  (SELECT count(*) FROM public.ttl_integrity_alert_transitions_v2 t
    LEFT JOIN public.integrity_alerts a ON a.id=t.alert_id AND a.workspace_id=t.workspace_id
    WHERE a.id IS NULL) AS orphan_transitions,
  (SELECT count(*) FROM pg_trigger
    WHERE tgrelid='public.integrity_alerts'::regclass
      AND tgname='trg_ttl_integrity_alerts_immutable_v2'
      AND NOT tgisinternal) AS immutability_trigger_count;
-- PostgreSQL triggers are catalog objects, not relations; inventory is checked below.
SELECT tgname, tgenabled
FROM pg_trigger
WHERE tgrelid='public.integrity_alerts'::regclass
  AND tgname='trg_ttl_integrity_alerts_immutable_v2'
  AND NOT tgisinternal;
