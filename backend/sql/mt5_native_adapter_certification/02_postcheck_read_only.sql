-- MT5 native adapter certification postcheck (read-only).
-- Confirm exactly the expected source-attested adapter and its exact mapping.
-- Also report existing MT4 and cTrader adapter rows without modifying them.

SELECT engine_key, adapter_key, provider_code, display_name, adapter_kind,
       implementation_status, supported_capabilities, source_reference,
       source_sha256, verified_at
FROM public.ttl_acquisition_adapters_v2
WHERE engine_key = 'desktop_trading'
  AND adapter_key = 'mt5_adapter';

SELECT d.entitlement_key, m.resource_type, m.resource_key,
       m.mapping_status, m.source_reference
FROM public.ttl_entitlement_resource_mappings_v2 m
JOIN public.ttl_entitlement_definitions_v2 d
  ON d.entitlement_id = m.entitlement_id
WHERE d.entitlement_key = 'feature.evidence.acquisition.engine.desktop_trading'
  AND m.resource_type = 'adapter'
  AND m.resource_key IN (
      'desktop_trading:mt5_adapter',
      'desktop_trading:mt4_adapter',
      'desktop_trading:ctrader_adapter'
  )
ORDER BY m.resource_key;

SELECT provider_code, adapter_key, implementation_status
FROM public.ttl_acquisition_adapters_v2
WHERE engine_key = 'desktop_trading'
ORDER BY adapter_key;

SELECT
    to_regprocedure('public.ttl_mt5_connection_bridge_authenticate_v1(integer,character varying,character varying)')
        IS NOT NULL AS mt5_auth_verifier_present,
    CASE
      WHEN to_regprocedure('public.ttl_mt5_connection_bridge_authenticate_v1(integer,character varying,character varying)') IS NULL
      THEN NULL
      ELSE has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_mt5_connection_bridge_authenticate_v1(integer,character varying,character varying)',
        'EXECUTE'
      )
    END AS runtime_can_execute_mt5_auth_verifier;
