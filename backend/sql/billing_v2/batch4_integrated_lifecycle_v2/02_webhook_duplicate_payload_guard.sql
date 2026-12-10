-- SECURITY DEFINER returns only a boolean; it does not expose webhook payloads to the API role.
CREATE OR REPLACE FUNCTION public.ttl_billing_v2_webhook_duplicate_matches(
  p_event_id text, p_payload_sha256 text, p_event_type text
) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
  SELECT EXISTS (
    SELECT 1 FROM public.ttl_paddle_webhook_events_v2 e
    WHERE e.paddle_event_id=p_event_id
      AND e.payload_sha256=p_payload_sha256
      AND e.event_type=p_event_type
      AND e.signature_verified IS TRUE
  );
$function$;
REVOKE ALL ON FUNCTION public.ttl_billing_v2_webhook_duplicate_matches(text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_billing_v2_webhook_duplicate_matches(text,text,text) TO ttl_app_runtime;
