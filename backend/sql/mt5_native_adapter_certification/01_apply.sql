-- Additive, idempotent MT5 native Expert Advisor adapter certification.
-- Registers only the exact mt5_adapter implementation and its exact
-- Desktop Trading Engine commercial adapter mapping.
-- Does not modify engine validation, plan grants, existing adapters,
-- existing resource mappings, provider connections, account bindings,
-- pairing tokens, Source Contexts or evidence.
--
-- Source attestation pins the exact MT5 adapter source content. Live-domain
-- acceptance remains pending until a real terminal completes synchronization.
DO $mt5_certification$
DECLARE
    v_entitlement_id uuid;
    v_engine_status text;
    v_entitlement_status text;
    v_engine_mapping_status text;
    v_expected_source_reference text := $mt5_source$Source: https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/83aa845f81af1468897fa5657246c9204fb63bb0/backend/app/services/evidence_acquisition/desktop_trading_engine/adapters/mt5_adapter.py
SHA-256: a1137b8447020bd9c1a36f7bff0580088d9f91b1b60dfd4af985843cc577db74
Adapter: MT5Adapter; native connection-scoped outbound HTTPS MQL5 Expert Advisor.
Operational acceptance: pending. This source attestation does not imply live-terminal acceptance.$mt5_source$;
    v_adapter_id uuid;
BEGIN
    SELECT validation_status
      INTO v_engine_status
      FROM public.ttl_acquisition_engines_v2
     WHERE engine_key = 'desktop_trading';

    IF v_engine_status IS DISTINCT FROM 'validated' THEN
        RAISE EXCEPTION
            'MT5 certification blocked: desktop_trading engine is not validated (status=%).',
            v_engine_status;
    END IF;

    SELECT entitlement_id, lifecycle_status
      INTO v_entitlement_id, v_entitlement_status
      FROM public.ttl_entitlement_definitions_v2
     WHERE entitlement_key = 'feature.evidence.acquisition.engine.desktop_trading';

    IF v_entitlement_id IS NULL OR v_entitlement_status IS DISTINCT FROM 'active' THEN
        RAISE EXCEPTION
            'MT5 certification blocked: Desktop Trading Engine entitlement is missing or inactive (status=%).',
            v_entitlement_status;
    END IF;

    SELECT mapping_status
      INTO v_engine_mapping_status
      FROM public.ttl_entitlement_resource_mappings_v2
     WHERE entitlement_id = v_entitlement_id
       AND resource_type = 'engine'
       AND resource_key = 'desktop_trading';

    IF v_engine_mapping_status IS DISTINCT FROM 'validated' THEN
        RAISE EXCEPTION
            'MT5 certification blocked: existing desktop_trading engine resource mapping is not validated (status=%).',
            v_engine_mapping_status;
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.ttl_acquisition_adapters_v2
         WHERE engine_key = 'desktop_trading'
           AND provider_code = 'mt5'
           AND adapter_key <> 'mt5_adapter'
    ) THEN
        RAISE EXCEPTION
            'MT5 certification blocked: a different adapter key already claims provider_code=mt5. No existing row was changed.';
    END IF;

    SELECT adapter_id
      INTO v_adapter_id
      FROM public.ttl_acquisition_adapters_v2
     WHERE engine_key = 'desktop_trading'
       AND adapter_key = 'mt5_adapter';

    IF v_adapter_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
          FROM public.ttl_acquisition_adapters_v2
         WHERE adapter_id = v_adapter_id
           AND engine_key = 'desktop_trading'
           AND adapter_key = 'mt5_adapter'
           AND provider_code = 'mt5'
           AND display_name = 'MetaTrader 5 Native Expert Advisor Bridge'
           AND adapter_kind = 'native_http_bridge'
           AND implementation_status = 'validated'
           AND source_sha256 = 'a1137b8447020bd9c1a36f7bff0580088d9f91b1b60dfd4af985843cc577db74'
           AND source_reference = v_expected_source_reference
           AND verified_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION
            'MT5 certification blocked: desktop_trading:mt5_adapter already exists with conflicting metadata. No existing row was changed.';
    END IF;

    INSERT INTO public.ttl_acquisition_adapters_v2 (
        engine_key,
        adapter_key,
        provider_code,
        display_name,
        adapter_kind,
        implementation_status,
        supported_capabilities,
        source_reference,
        source_sha256,
        verified_at
    )
    VALUES (
        'desktop_trading',
        'mt5_adapter',
        'mt5',
        'MetaTrader 5 Native Expert Advisor Bridge',
        'native_http_bridge',
        'validated',
        jsonb_build_object(
            'account_snapshot', true,
            'financial_snapshot', true,
            'orders', true,
            'executions', true,
            'deals', true,
            'trades', true,
            'positions', true,
            'history', true,
            'symbols', true,
            'prices', true,
            'terminal_metadata', true,
            'broker_metadata', true,
            'server_metadata', true,
            'environments', jsonb_build_array('demo', 'live'),
            'read_only', true,
            'authenticated_connection_scoped_https_bridge', true,
            'broker_credentials_stay_inside_terminal', true,
            'evidence_path', jsonb_build_array(
                'MT5Adapter',
                'DesktopEvidencePackage',
                'RawEvidence',
                'UEA Registry',
                'Provenance',
                'Canonicalization',
                'Validation',
                'Publication'
            ),
            'completed_trade_reconstruction', 'closed_market_positions_from_deal_history',
            'live_domain_acceptance', 'pending'
        ),
        v_expected_source_reference,
        'a1137b8447020bd9c1a36f7bff0580088d9f91b1b60dfd4af985843cc577db74',
        now()
    )
    ON CONFLICT (engine_key, adapter_key) DO NOTHING;

    SELECT adapter_id
      INTO v_adapter_id
      FROM public.ttl_acquisition_adapters_v2
     WHERE engine_key = 'desktop_trading'
       AND adapter_key = 'mt5_adapter'
       AND provider_code = 'mt5'
       AND display_name = 'MetaTrader 5 Native Expert Advisor Bridge'
       AND adapter_kind = 'native_http_bridge'
       AND implementation_status = 'validated'
       AND source_sha256 = 'a1137b8447020bd9c1a36f7bff0580088d9f91b1b60dfd4af985843cc577db74'
       AND source_reference = v_expected_source_reference
       AND verified_at IS NOT NULL;

    IF v_adapter_id IS NULL THEN
        RAISE EXCEPTION
            'MT5 certification blocked: adapter post-insert validation failed.';
    END IF;

    INSERT INTO public.ttl_entitlement_resource_mappings_v2 (
        entitlement_id,
        resource_type,
        resource_key,
        mapping_status,
        source_reference
    )
    VALUES (
        v_entitlement_id,
        'adapter',
        'desktop_trading:mt5_adapter',
        'validated',
        v_expected_source_reference
    )
    ON CONFLICT (entitlement_id, resource_type, resource_key) DO NOTHING;

    IF NOT EXISTS (
        SELECT 1
          FROM public.ttl_entitlement_resource_mappings_v2
         WHERE entitlement_id = v_entitlement_id
           AND resource_type = 'adapter'
           AND resource_key = 'desktop_trading:mt5_adapter'
           AND mapping_status = 'validated'
           AND source_reference = v_expected_source_reference
    ) THEN
        RAISE EXCEPTION
            'MT5 certification blocked: exact adapter commercial mapping is missing or conflicts with an existing row.';
    END IF;
END
$mt5_certification$;
