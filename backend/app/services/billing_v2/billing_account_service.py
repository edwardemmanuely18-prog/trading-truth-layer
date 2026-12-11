from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from .errors import BillingAccountMappingAmbiguous, BillingAccountNotProvisioned


ACTIVE_BILLING_ACCOUNT_SQL = text(
    """
    SELECT ba.billing_account_id, ba.account_type, ba.account_label, ba.account_status,
           m.account_workspace_id, m.workspace_id
    FROM public.ttl_billing_account_workspaces_v2 AS m
    JOIN public.ttl_billing_accounts_v2 AS ba
      ON ba.billing_account_id = m.billing_account_id
    WHERE m.workspace_id = :workspace_id
      AND m.mapping_status = 'active'
      AND m.effective_from <= now()
      AND (m.effective_until IS NULL OR m.effective_until > now())
      AND ba.account_status = 'active'
    ORDER BY m.effective_from DESC
    LIMIT 2
    """
)


def get_active_billing_account(db: Session, workspace_id: int) -> dict:
    rows = list(db.execute(ACTIVE_BILLING_ACCOUNT_SQL, {"workspace_id": workspace_id}).mappings())
    if not rows:
        raise BillingAccountNotProvisioned()
    if len(rows) != 1:
        # The partial unique index should make this impossible; fail closed if
        # historical/manual data has nevertheless become ambiguous.
        raise BillingAccountMappingAmbiguous()
    return dict(rows[0])
