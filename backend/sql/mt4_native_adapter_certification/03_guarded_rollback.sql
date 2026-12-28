-- Guarded, non-destructive rollback for MT4 adapter certification.
-- Retires only the exact MT4 adapter mapping and adapter record created by
-- 01_apply.sql. It never deletes records and never touches evidence,
-- connections, account bindings, credentials, Source Contexts or cTrader.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path TO public;

DO $mt4_certification_rollback$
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
           AND adapter_key = 'mt4_adapter'
           AND (
                provider_code <> 'mt4'
                OR source_sha256 <> '78aed16c1a7ec124cac46691584c90f82ce4031d14c8fbff8adde64d32ffcc5f'
                OR source_reference NOT LIKE '%78aed16c1a7ec124cac46691584c90f82ce4031d14c8fbff8adde64d32ffcc5f%'
           )
    ) THEN
        RAISE EXCEPTION 'Existing MT4 adapter metadata differs from this migration; rollback stopped without changes.';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM public.ttl_entitlement_resource_mappings_v2
         WHERE entitlement_id = v_entitlement_id
           AND resource_type = 'adapter'
           AND resource_key = 'desktop_trading:mt4_adapter'
           AND source_reference NOT LIKE '%78aed16c1a7ec124cac46691584c90f82ce4031d14c8fbff8adde64d32ffcc5f%'
    ) THEN
        RAISE EXCEPTION 'Existing MT4 adapter mapping source differs from this migration; rollback stopped without changes.';
    END IF;

    -- Fail closed if there is evidence that new synchronization has started.
    -- The adapter gate must first be reviewed; never retire the mapping while
    -- an MT4 synchronization is running or after canonical MT4 evidence was
    -- published. Such a rollback requires a separate data-governance decision.
    IF EXISTS (
        SELECT 1
          FROM public.provider_connections
         WHERE provider = 'MetaTrader 4'
           AND engine = 'desktop_trading_engine'
           AND configuration->>'acquisition_adapter_key' = 'mt4_adapter'
    ) THEN
        RAISE EXCEPTION 'MT4 connections have an explicit certified adapter assignment; rollback requires separate review.';
    END IF;

    UPDATE public.ttl_entitlement_resource_mappings_v2
       SET mapping_status = 'retired'
     WHERE entitlement_id = v_entitlement_id
       AND resource_type = 'adapter'
       AND resource_key = 'desktop_trading:mt4_adapter'
       AND mapping_status = 'validated';

    UPDATE public.ttl_acquisition_adapters_v2
       SET implementation_status = 'deprecated'
     WHERE engine_key = 'desktop_trading'
       AND adapter_key = 'mt4_adapter'
       AND implementation_status = 'validated';
END
$mt4_certification_rollback$;

COMMIT;
