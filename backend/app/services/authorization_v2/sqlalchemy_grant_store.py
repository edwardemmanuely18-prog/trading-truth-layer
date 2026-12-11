from __future__ import annotations

import json
from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.models.authorization_v2_grant import AuthorizationV2Grant

from .contracts import (
    AuthorizationGrant,
    GrantStatus,
    PrincipalKind,
    PrincipalRef,
    ResourceKind,
    ResourceRef,
    ResourceScope,
    ScopeKind,
)


class SQLAlchemyAuthorizationGrantStore:
    """Production V2 grant store backed by the application's SQLAlchemy session."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def put(self, grant: AuthorizationGrant) -> None:
        existing = (
            self.db.query(AuthorizationV2Grant)
            .filter(AuthorizationV2Grant.grant_id == grant.grant_id)
            .first()
        )

        row = existing or AuthorizationV2Grant(grant_id=grant.grant_id)

        row.workspace_id = grant.scope.workspace_id
        row.principal_kind = grant.principal.kind.value
        row.principal_id = grant.principal.principal_id
        row.capability = grant.capability

        row.resource_kind = grant.resource.kind.value
        row.resource_id = grant.resource.resource_id
        row.scope_kind = grant.scope.scope_kind.value

        row.claim_id = grant.scope.claim_id
        row.claim_version = grant.scope.claim_version
        row.evidence_class = grant.scope.evidence_class
        row.request_id = grant.scope.request_id
        row.submission_id = grant.scope.submission_id
        row.scope_resource_kind = grant.scope.scope_resource_kind
        row.scope_resource_id = grant.scope.scope_resource_id

        row.issued_at = grant.issued_at
        row.effective_at = grant.effective_at
        row.expires_at = grant.expires_at
        row.status = grant.status.value

        row.issued_by_kind = (
            grant.issued_by.kind.value if grant.issued_by else None
        )
        row.issued_by_id = (
            grant.issued_by.principal_id if grant.issued_by else None
        )

        row.reason = grant.reason
        row.metadata_json = json.dumps(dict(grant.metadata), default=str)

        if existing is None:
            self.db.add(row)

        self.db.commit()

    def get(self, grant_id: str) -> AuthorizationGrant | None:
        row = (
            self.db.query(AuthorizationV2Grant)
            .filter(AuthorizationV2Grant.grant_id == grant_id)
            .first()
        )
        return self._to_domain(row) if row is not None else None

    def list_active_for_principal(
        self,
        principal: PrincipalRef,
    ) -> Iterable[AuthorizationGrant]:
        rows = (
            self.db.query(AuthorizationV2Grant)
            .filter(
                AuthorizationV2Grant.principal_kind == principal.kind.value,
                AuthorizationV2Grant.principal_id == principal.principal_id,
                AuthorizationV2Grant.status == GrantStatus.ACTIVE.value,
            )
            .all()
        )

        return tuple(self._to_domain(row) for row in rows)

    def revoke(
        self,
        *,
        grant_id: str,
        actor: PrincipalRef,
        reason: str,
    ) -> None:
        row = (
            self.db.query(AuthorizationV2Grant)
            .filter(AuthorizationV2Grant.grant_id == grant_id)
            .first()
        )
        if row is None:
            raise KeyError(f"V2 authorization grant not found: {grant_id}")

        from datetime import datetime, timezone

        row.status = GrantStatus.REVOKED.value
        row.revoked_at = datetime.now(timezone.utc)
        row.revoked_by_kind = actor.kind.value
        row.revoked_by_id = actor.principal_id
        row.revocation_reason = reason
        self.db.commit()

    @staticmethod
    def _to_domain(row: AuthorizationV2Grant) -> AuthorizationGrant:
        metadata = {}
        if row.metadata_json:
            try:
                metadata = json.loads(row.metadata_json)
            except (TypeError, ValueError):
                metadata = {"raw_metadata": row.metadata_json}

        issued_by = None
        if row.issued_by_kind and row.issued_by_id:
            issued_by = PrincipalRef(
                kind=PrincipalKind(row.issued_by_kind),
                principal_id=row.issued_by_id,
                workspace_id=row.workspace_id,
            )

        return AuthorizationGrant(
            grant_id=row.grant_id,
            principal=PrincipalRef(
                kind=PrincipalKind(row.principal_kind),
                principal_id=row.principal_id,
                workspace_id=row.workspace_id,
            ),
            capability=row.capability,
            resource=ResourceRef(
                kind=ResourceKind(row.resource_kind),
                resource_id=row.resource_id,
                workspace_id=row.workspace_id,
            ),
            scope=ResourceScope(
                workspace_id=row.workspace_id,
                scope_kind=ScopeKind(row.scope_kind),
                claim_id=row.claim_id,
                claim_version=row.claim_version,
                evidence_class=row.evidence_class,
                request_id=row.request_id,
                submission_id=row.submission_id,
                scope_resource_kind=row.scope_resource_kind,
                scope_resource_id=row.scope_resource_id,
            ),
            issued_at=row.issued_at,
            effective_at=row.effective_at,
            expires_at=row.expires_at,
            status=GrantStatus(row.status),
            issued_by=issued_by,
            reason=row.reason,
            metadata=metadata,
        )
