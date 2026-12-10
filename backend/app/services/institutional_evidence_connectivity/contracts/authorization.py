"""Least-privilege, read-only authorization grant contract.

Credentials are represented only by secret-manager references. Credential material
must never be serialized into an IEC grant or included in an acquisition result.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import ContractValidationError, assert_no_secret_material, require_non_empty, require_utc_aware, validate_secret_reference, utc_now
from .request import TimeScope


@dataclass(frozen=True, slots=True)
class AuthorizationGrant:
    grant_id: str
    workspace_id: int
    institutional_profile_id: str
    source_node_ids: tuple[str, ...]
    psc_ids: tuple[str, ...]
    operations: tuple[str, ...]
    evidence_families: tuple[str, ...]
    record_types: tuple[str, ...] = ()
    fields: tuple[str, ...] = ()
    source_metric_keys: tuple[str, ...] = ()
    authorized_scope: dict[str, Any] = field(default_factory=dict)
    authorized_time_scope: TimeScope = field(default_factory=TimeScope)
    secret_reference: str | None = None
    credential_reference: str | None = None
    authorization_scope_ref: str | None = None
    read_only: bool = True
    state: str = "ACTIVE"
    effective_from: datetime = field(default_factory=utc_now)
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    license_reference: str | None = None
    license_state: str = "UNKNOWN"
    granted_by: str | None = None
    consent_reference: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("grant_id", "institutional_profile_id"):
            require_non_empty(getattr(self, name), name)
        if self.workspace_id <= 0:
            raise ContractValidationError("workspace_id must be positive")
        if not self.source_node_ids and not self.psc_ids:
            raise ContractValidationError("grant must be explicitly bound to source_node_ids or psc_ids")
        if not self.operations:
            raise ContractValidationError("grant operations cannot be empty")
        # Grants are read-only at the source boundary. Do not allow mutation-like
        # operations merely because a caller set read_only=True.
        for operation in self.operations:
            op = str(operation).strip().upper()
            if op != str(operation):
                raise ContractValidationError("grant operation tokens must use canonical uppercase values")
            if not (op.startswith("READ_") or op.startswith("DISCOVER_") or op.startswith("TEST_") or op in {"READ", "ACQUIRE_EVIDENCE"}):
                raise ContractValidationError(f"operation {operation!r} is not permitted on an IEC read-only grant")
        if not self.evidence_families:
            raise ContractValidationError("grant evidence_families cannot be empty")
        if not self.read_only:
            raise ContractValidationError("IEC acquisition grants must be read-only")
        validate_secret_reference(self.secret_reference, field_name="authorization.secret_reference")
        validate_secret_reference(self.credential_reference, field_name="authorization.credential_reference")
        for name in ("effective_from", "expires_at", "revoked_at"):
            require_utc_aware(getattr(self, name), name)
        if self.expires_at and self.expires_at <= self.effective_from:
            raise ContractValidationError("expires_at must be later than effective_from")
        # Credential material belongs in a secret manager, not grant metadata or scope.
        assert_no_secret_material(self.metadata, field_name="authorization.metadata")
        assert_no_secret_material(self.authorized_scope, field_name="authorization.authorized_scope")
