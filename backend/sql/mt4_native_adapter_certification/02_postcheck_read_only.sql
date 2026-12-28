-- MT4 native adapter certification postcheck (read-only).
-- This must return exactly one validated MT4 adapter row and one validated
-- adapter mapping. Existing cTrader records and mappings remain present.

SELECT engine_key, adapter_key, provider_code, display_name, adapter_kind,
       implementation_status, supported_capabilities, source_reference,
       source_sha256, verified_at
FROM public.ttl_acquisition_adapters_v2
WHERE engine_key = 'desktop_trading'
  AND adapter_key = 'mt4_adapter';

SELECT d.entitlement_key, m.resource_type, m.resource_key,
       m.mapping_status, m.source_reference
FROM public.ttl_entitlement_resource_mappings_v2 m
JOIN public.ttl_entitlement_definitions_v2 d
  ON d.entitlement_id = m.entitlement_id
WHERE d.entitlement_key = 'feature.evidence.acquisition.engine.desktop_trading'
  AND m.resource_type = 'adapter'
  AND m.resource_key IN (
      'desktop_trading:mt4_adapter',
      'desktop_trading:ctrader_adapter'
  )
ORDER BY m.resource_key;

SELECT provider_code, adapter_key, implementation_status
FROM public.ttl_acquisition_adapters_v2
WHERE engine_key = 'desktop_trading'
ORDER BY adapter_key;
