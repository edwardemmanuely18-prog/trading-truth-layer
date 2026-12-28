-- Guarded, non-destructive rollback for MT5 native adapter certification.
-- Retires only the exact adapter mapping and adapter row introduced by
-- 01_apply.sql. It never deletes records and never touches evidence,
-- Provider Connections, account bindings, credentials, Source Contexts,
-- MT4, cTrader, engine validation, or workspace grants.
--
-- This rollback intentionally refuses to proceed after an MT5 connection
-- exists. A live-domain connection means the adapter has entered operational
-- use and requires a separate data-governance decision before retirement.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path TO public;

DO $mt5_certification_rollback$
DECLARE
    v_entitlement_id uuid;
BEGIN
    SELECT entitlement_id
      INTO v_entitlement_id
      FROM public.ttl_entitlement_definitions_v2
     WHERE entitlement_key = 'feature.evidence.acquisition.engine.desktop_trading';

    IF v_entitlement_id IS NULL THEN
        RAISE EXCEPTION 'Cannot locate Desktop Trading Engine entitlement; rollback stopped.';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.ttl_acquisition_adapters_v2
         WHERE engine_key = 'desktop_trading'
           AND adapter_key = 'mt5_adapter'
           AND (
                provider_code <> 'mt5'
                OR source_sha256 <> 'a1137b8447020bd9c1a36f7bff0580088d9f91b1b60dfd4af985843cc577db74'
                OR source_reference IS DISTINCT FROM $mt5_source$Source: https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/83aa845f81af1468897fa5657246c9204fb63bb0/backend/app/services/evidence_acquisition/desktop_trading_engine/adapters/mt5_adapter.py
SHA-256: a1137b8447020bd9c1a36f7bff0580088d9f91b1b60dfd4af985843cc577db74
Adapter: MT5Adapter; native connection-scoped outbound HTTPS MQL5 Expert Advisor.
Operational acceptance: pending. This source attestation does not imply live-terminal acceptance.$mt5_source$
           )
    ) THEN
        RAISE EXCEPTION 'Existing MT5 adapter metadata differs from this migration; rollback stopped without changes.';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.ttl_entitlement_resource_mappings_v2
         WHERE entitlement_id = v_entitlement_id
           AND resource_type = 'adapter'
           AND resource_key = 'desktop_trading:mt5_adapter'
           AND source_reference IS DISTINCT FROM $mt5_source$Source: https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/83aa845f81af1468897fa5657246c9204fb63bb0/backend/app/services/evidence_acquisition/desktop_trading_engine/adapters/mt5_adapter.py
SHA-256: a1137b8447020bd9c1a36f7bff0580088d9f91b1b60dfd4af985843cc577db74
Adapter: MT5Adapter; native connection-scoped outbound HTTPS MQL5 Expert Advisor.
Operational acceptance: pending. This source attestation does not imply live-terminal acceptance.$mt5_source$
    ) THEN
        RAISE EXCEPTION 'Existing MT5 adapter mapping source differs from this migration; rollback stopped without changes.';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.provider_connections
         WHERE lower(regexp_replace(btrim(provider), '[[:space:]]+', ' ', 'g'))
                IN ('metatrader 5', 'metatrader5', 'mt5')
           AND engine = 'desktop_trading_engine'
    ) THEN
        RAISE EXCEPTION 'MT5 Provider Connections exist; rollback requires separate operational and data-governance review.';
    END IF;

    UPDATE public.ttl_entitlement_resource_mappings_v2
       SET mapping_status = 'retired'
     WHERE entitlement_id = v_entitlement_id
       AND resource_type = 'adapter'
       AND resource_key = 'desktop_trading:mt5_adapter'
       AND mapping_status = 'validated';

    UPDATE public.ttl_acquisition_adapters_v2
       SET implementation_status = 'deprecated'
     WHERE engine_key = 'desktop_trading'
       AND adapter_key = 'mt5_adapter'
       AND implementation_status = 'validated';
END
$mt5_certification_rollback$;

COMMIT;
