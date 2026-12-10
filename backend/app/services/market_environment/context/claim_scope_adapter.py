from dataclasses import dataclass
from datetime import date
from typing import Any

from app.services.market_environment.context.market_scope import scope_identity


@dataclass(frozen=True)
class CanonicalClaimContext:
    workspace_id: int
    claim_id: int
    version_number: int
    claim_type: str
    claim_name: str
    question: str
    decision_context: str | None
    period_start: date | None
    period_end: date | None
    asset_classes: tuple[str, ...]
    symbols: tuple[str, ...]
    currencies: tuple[str, ...]
    jurisdictions: tuple[str, ...]
    strategies: tuple[str, ...]

    @property
    def market_scope_identity(self) -> tuple[str, dict[str, Any]]:
        return scope_identity(self)


class ClaimScopeAdapter:
    @staticmethod
    def _date(value):
        if not value:
            return None
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value)[:10])

    def from_claim(self, claim: Any) -> CanonicalClaimContext:
        spec = claim.specification
        scope = spec.scope
        ident = spec.identity
        return CanonicalClaimContext(
            workspace_id=int(ident.workspace_id),
            claim_id=int(ident.claim_id),
            version_number=int(ident.version_number),
            claim_type=str(getattr(spec.claim_type, "value", spec.claim_type)),
            claim_name=str(spec.name),
            question=str(spec.institutional_question),
            decision_context=spec.decision_context,
            period_start=self._date(scope.period_start),
            period_end=self._date(scope.period_end),
            asset_classes=tuple(scope.asset_classes or ()),
            symbols=tuple(scope.symbols or ()),
            currencies=tuple(scope.currencies or ()),
            jurisdictions=tuple(scope.jurisdictions or ()),
            strategies=tuple(scope.strategies or ()),
        )
