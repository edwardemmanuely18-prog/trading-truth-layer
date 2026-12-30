-- TTL IBKR connection-scoped bridge authentication postcheck (read-only).
SELECT
    p.oid::regprocedure::text AS verifier_signature,
    p.prosecdef AS security_definer,
    p.proconfig AS function_settings,
    pg_get_userbyid(p.proowner) AS function_owner,
    has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_ibkr_connection_bridge_authenticate_v1(integer,character varying,character varying)',
        'EXECUTE'
    ) AS runtime_can_execute,
    has_function_privilege(
        'public',
        'public.ttl_ibkr_connection_bridge_authenticate_v1(integer,character varying,character varying)',
        'EXECUTE'
    ) AS public_can_execute
FROM pg_proc AS p
WHERE p.oid = to_regprocedure(
    'public.ttl_ibkr_connection_bridge_authenticate_v1(integer,character varying,character varying)'
);
