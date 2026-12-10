-- Additive Batch 4 lifecycle metadata. Idempotent. Already applied to the isolated Batch 4 branch.
ALTER TABLE public.ttl_subscriptions_v2
  ADD COLUMN IF NOT EXISTS past_due_since timestamptz NULL,
  ADD COLUMN IF NOT EXISTS grace_period_ends_at timestamptz NULL,
  ADD COLUMN IF NOT EXISTS grace_expiry_processed_at timestamptz NULL;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_ttl_subscription_grace_window_v2' AND conrelid='public.ttl_subscriptions_v2'::regclass) THEN
    ALTER TABLE public.ttl_subscriptions_v2 ADD CONSTRAINT ck_ttl_subscription_grace_window_v2
      CHECK (grace_period_ends_at IS NULL OR (past_due_since IS NOT NULL AND grace_period_ends_at >= past_due_since));
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_ttl_subscription_grace_expiry_v2
  ON public.ttl_subscriptions_v2 (grace_period_ends_at, subscription_id)
  WHERE subscription_status='past_due' AND grace_period_ends_at IS NOT NULL AND grace_expiry_processed_at IS NULL;
