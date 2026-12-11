from __future__ import annotations

"""IIS event-delivery seam reserved for transactional outbox integration.

IIS-01 persists the event ledger in the same transaction as the aggregate
change. Cross-domain outbound delivery is intentionally not dispatched here;
that will be introduced with explicit contracts and an outbox in a later gate.
"""


def delivery_is_enabled() -> bool:
    return False
