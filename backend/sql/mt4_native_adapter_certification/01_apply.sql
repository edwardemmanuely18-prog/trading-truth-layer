-- Additive, idempotent MT4 adapter certification and commercial mapping.
-- Does not modify engine validation, plan grants, existing adapters,
-- existing resource mappings, provider connections, account bindings,
-- pairing tokens, Source Contexts or evidence records.
--
-- Source attestation is pinned to the exact MT4 adapter source revision.
-- The adapter is operationally validated by the deterministic end-to-end
-- pipeline regression. Live production ingestion is recorded as pending.

DO $mt4_certification$
DECLARE
    v_entitlement_id uuid;
    v_engine_status text;
    v_entitlement_status text;
    v_engine_mapping_status text;
    v_expected_source_reference text := $mt4_source$Source: https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/185b5c94c0610f4c7ef553f34bd200faa972879e/backend/app/services/evidence_acquisition/desktop_trading_engine/adapters/mt4_adapter.py
SHA-256: 78aed16c1a7ec124cac46691584c90f82ce4031d14c8fbff8adde64d32ffcc5f
CI: https://github.com/edwardemmanuely18-prog/trading-truth-layer/actions/runs/52249146890
Evidence: 232/232 Provider Connections regression tests passed, including test_mt4_adapter_completes_desktop_to_uea_pipeline_without_persisting. The deterministic MT4 bridge fixture traversed MT4Adapter, DesktopEvidencePackage validation, RawEvidence adaptation, UEA registry, provenance, canonicalization, validation and publication. Fixture persistence was disabled (persist=False).
Owner authorization: formal MT4 adapter certification and additive Desktop Trading Engine commercial adapter mapping approved 2026-12-28.
Live-domain acceptance: pending; first production synchronization remains a separate operational acceptance check.$mt4_source$;
    v_adapter_id uuid;
BEGIN
    SELECT validation_status
      INTO v_engine_status
      FROM public.ttl_acquisition_engines_v2
     WHERE engine_key = 'desktop_trading';

    IF v_engine_status IS DISTINCT FROM 'validated' THEN
        RAISE EXCEPTION
            'MT4 certification blocked: desktop_trading engine is not validated (status=%).',
            v_engine_status;
    END IF;

    SELECT entitlement_id, lifecycle_status
      INTO v_entitlement_id, v_entitlement_status
      FROM public.ttl_entitlement_definitions_v2
     WHERE entitlement_key = 'feature.evidence.acquisition.engine.desktop_trading';

    IF v_entitlement_id IS NULL OR v_entitlement_status IS DISTINCT FROM 'active' THEN
        RAISE EXCEPTION
            'MT4 certification blocked: Desktop Trading Engine entitlement is missing or inactive (status=%).',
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
            'MT4 certification blocked: existing desktop_trading engine resource mapping is not validated (status=%).',
            v_engine_mapping_status;
    END IF;

    -- Refuse a second provider-code alias under this engine. This keeps
    -- automatic adapter resolution unambiguous and leaves existing rows alone.
    IF EXISTS (
        SELECT 1
          FROM public.ttl_acquisition_adapters_v2
         WHERE engine_key = 'desktop_trading'
           AND provider_code = 'mt4'
           AND adapter_key <> 'mt4_adapter'
    ) THEN
        RAISE EXCEPTION
            'MT4 certification blocked: a different adapter key already claims provider_code=mt4. No existing row was changed.';
    END IF;

    -- Refuse to overwrite any existing row with a different provider,
    -- source digest, display name, status or attestation.
    SELECT adapter_id
      INTO v_adapter_id
      FROM public.ttl_acquisition_adapters_v2
     WHERE engine_key = 'desktop_trading'
       AND adapter_key = 'mt4_adapter';

    IF v_adapter_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
          FROM public.ttl_acquisition_adapters_v2
         WHERE adapter_id = v_adapter_id
           AND engine_key = 'desktop_trading'
           AND adapter_key = 'mt4_adapter'
           AND provider_code = 'mt4'
           AND display_name = 'MetaTrader 4 Native Bridge'
           AND adapter_kind = 'native_http_bridge'
           AND implementation_status = 'validated'
           AND source_sha256 = '78aed16c1a7ec124cac46691584c90f82ce4031d14c8fbff8adde64d32ffcc5f'
           AND source_reference = v_expected_source_reference
           AND verified_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION
            'MT4 certification blocked: desktop_trading:mt4_adapter already exists with conflicting metadata. No existing row was changed.';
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
        'mt4_adapter',
        'mt4',
        'MetaTrader 4 Native Bridge',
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
            'activity', true,
            'environments', jsonb_build_array('demo', 'live'),
            'evidence_path', jsonb_build_array(
                'MT4Adapter',
                'DesktopEvidencePackage',
                'RawEvidence',
                'UEA Registry',
                'Provenance',
                'Canonicalization',
                'Validation',
                'Publication'
            ),
            'connection_verification', true,
            'authenticated_connection_scoped_https_bridge', true,
            'completed_trade_reconstruction', 'history_completed_market_orders_only',
            'excludes_balance_and_pending_history_rows', true,
            'live_domain_acceptance', 'pending'
        ),
        v_expected_source_reference,
        '78aed16c1a7ec124cac46691584c90f82ce4031d14c8fbff8adde64d32ffcc5f',
        now()
    )
    ON CONFLICT (engine_key, adapter_key) DO NOTHING;

    -- Verify the exact adapter row after the additive insert.
    SELECT adapter_id
      INTO v_adapter_id
      FROM public.ttl_acquisition_adapters_v2
     WHERE engine_key = 'desktop_trading'
       AND adapter_key = 'mt4_adapter'
       AND provider_code = 'mt4'
       AND display_name = 'MetaTrader 4 Native Bridge'
       AND adapter_kind = 'native_http_bridge'
       AND implementation_status = 'validated'
       AND source_sha256 = '78aed16c1a7ec124cac46691584c90f82ce4031d14c8fbff8adde64d32ffcc5f'
       AND source_reference = v_expected_source_reference
       AND verified_at IS NOT NULL;

    IF v_adapter_id IS NULL THEN
        RAISE EXCEPTION
            'MT4 certification blocked: adapter post-insert validation failed.';
    END IF;

    -- Add only the exact adapter resource mapping. Existing mappings and
    -- workspace plan grants are intentionally untouched.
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
        'desktop_trading:mt4_adapter',
        'validated',
        v_expected_source_reference
    )
    ON CONFLICT (entitlement_id, resource_type, resource_key) DO NOTHING;

    IF NOT EXISTS (
        SELECT 1
          FROM public.ttl_entitlement_resource_mappings_v2
         WHERE entitlement_id = v_entitlement_id
           AND resource_type = 'adapter'
           AND resource_key = 'desktop_trading:mt4_adapter'
           AND mapping_status = 'validated'
           AND source_reference = v_expected_source_reference
    ) THEN
        RAISE EXCEPTION
            'MT4 certification blocked: exact adapter commercial mapping is missing or conflicts with an existing row.';
    END IF;
END
$mt4_certification$;
