from dataclasses import dataclass

@dataclass(frozen=True)
class ReconciliationSummary:
    received: int
    inserted: int
    revised: int
    unchanged: int
    rejected: int = 0

def reconcile_counts(received: int, inserted: int, revised: int, unchanged: int, rejected: int = 0) -> ReconciliationSummary:
    if min(received,inserted,revised,unchanged,rejected)<0: raise ValueError("Reconciliation counts cannot be negative.")
    if inserted+revised+unchanged+rejected != received:
        raise ValueError("Acquisition counts must reconcile exactly to received records.")
    return ReconciliationSummary(received,inserted,revised,unchanged,rejected)
