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
    NOT EXISTS (
        SELECT 1
          FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) AS acl
         WHERE acl.grantee = 0
           AND acl.privilege_type = 'EXECUTE'
    ) AS public_cannot_execute
FROM pg_proc AS p
WHERE p.oid = to_regprocedure(
    'public.ttl_ibkr_connection_bridge_authenticate_v1(integer,character varying,character varying)'
);
