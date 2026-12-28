-- MT5 native Expert Advisor adapter certification preflight (read-only).
-- Expected production state: the Desktop Trading Engine and entitlement are
-- already validated; mt5_adapter and its exact mapping are absent, or match
-- the exact source attestation recorded in 01_apply.sql.
-- This script makes no changes.

SELECT engine_key, engine_label, validation_status
FROM public.ttl_acquisition_engines_v2
WHERE engine_key = 'desktop_trading';

SELECT entitlement_id, entitlement_key, lifecycle_status, enforcement_class
FROM public.ttl_entitlement_definitions_v2
WHERE entitlement_key = 'feature.evidence.acquisition.engine.desktop_trading';

SELECT m.mapping_id, m.resource_type, m.resource_key, m.mapping_status,
       m.source_reference
FROM public.ttl_entitlement_resource_mappings_v2 m
JOIN public.ttl_entitlement_definitions_v2 d
  ON d.entitlement_id = m.entitlement_id
WHERE d.entitlement_key = 'feature.evidence.acquisition.engine.desktop_trading'
  AND m.resource_type IN ('engine', 'adapter')
ORDER BY m.resource_type, m.resource_key;

SELECT adapter_id, engine_key, adapter_key, provider_code, display_name,
       adapter_kind, implementation_status, source_sha256, verified_at
FROM public.ttl_acquisition_adapters_v2
WHERE engine_key = 'desktop_trading'
  AND provider_code = 'mt5';

SELECT mapping_id, resource_type, resource_key, mapping_status, source_reference
FROM public.ttl_entitlement_resource_mappings_v2
WHERE resource_type = 'adapter'
  AND resource_key = 'desktop_trading:mt5_adapter';
