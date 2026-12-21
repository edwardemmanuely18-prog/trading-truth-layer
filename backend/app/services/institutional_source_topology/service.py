"""
Institutional Source Topology — Workspace Account Registry.

This service converts account observations from Provider Connections, PSC and
the existing V2 Evidence Registry into durable workspace account identities.

The registry is canonical for account identity/scope. It does not become an
evidence store and it never persists provider credentials.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from .models import (
    AccountIdentityState,
    AccountObservation,
    AccountSourceBinding,
    AccountSourceType,
    WorkspaceAccount,
    build_account_key,
    build_workspace_account_id,
    normalize_account_id,
    normalize_environment,
    normalize_provider_id,
)
from .persistence import workspace_account_repository


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    rendered = str(value).strip()
    return rendered or None


class InstitutionalAccountTopologyService:
    """
    Account identity registry for a workspace.

    Provider connections and PSCs remain source/access context. Evidence
    Registry backfill is deliberately marked observational and cannot replace
    connection/PSC identity semantics.
    """

    def __init__(
        self,
        *,
        repository=workspace_account_repository,
        provider_connections_service: Any | None = None,
    ) -> None:
        self.repository = repository
        self._provider_connections_service = provider_connections_service

    def _provider_service(self):
        if self._provider_connections_service is not None:
            return self._provider_connections_service
        from app.services.provider_connections.service import (
            provider_connections_service,
        )
        return provider_connections_service

    @staticmethod
    def _account_observation(
        connection: Any,
        raw: Mapping[str, Any],
        *,
        provider_account_id: str,
        identity_state: AccountIdentityState,
        source_type: AccountSourceType,
        source_id: str,
        psc_id: str | None = None,
    ) -> AccountObservation:
        configuration = dict(getattr(connection, "configuration", {}) or {})
        provider = _clean(getattr(connection, "provider", None)) or "UNKNOWN"
        environment = getattr(getattr(connection, "environment", None), "value", None)
        environment = _clean(environment) or _clean(configuration.get("environment")) or "unknown"

        credentials = configuration.get("credentials")
        credentials = credentials if isinstance(credentials, Mapping) else {}

        return AccountObservation(
            workspace_id=int(connection.workspace_id),
            provider_id=provider,
            provider_name=provider,
            environment=environment,
            provider_account_id=provider_account_id,
            platform=(
                _clean(raw.get("platform"))
                or _clean(raw.get("provider_platform"))
                or _clean(raw.get("system_name"))
                or _clean(configuration.get("platform"))
            ),
            account_name=(
                _clean(raw.get("account_name"))
                or _clean(raw.get("name"))
                or _clean(credentials.get("account_name"))
            ),
            account_type=(
                _clean(raw.get("account_type"))
                or _clean(raw.get("type"))
                or _clean(credentials.get("account_type"))
            ),
            currency=(
                _clean(raw.get("currency"))
                or _clean(raw.get("account_currency"))
                or _clean(raw.get("currency_code"))
                or _clean(credentials.get("currency"))
            ),
            identity_state=identity_state,
            provider_connection_id=str(connection.id),
            psc_id=psc_id,
            source_type=source_type,
            source_id=source_id,
            metadata={
                "source": source_type.value,
                "provider_connection_id": str(connection.id),
            },
        )

    @staticmethod
    def _extract_account_records(connection: Any) -> list[dict[str, Any]]:
        """
        Extract explicit account records already present in persisted
        connection configuration.

        No provider credentials are returned or persisted by this method.
        """
        configuration = dict(getattr(connection, "configuration", {}) or {})
        credentials = configuration.get("credentials")
        credentials = credentials if isinstance(credentials, Mapping) else {}

        records: list[dict[str, Any]] = []

        def add(value: Any, inherited: Mapping[str, Any] | None = None) -> None:
            if isinstance(value, Mapping):
                row = dict(inherited or {})
                row.update(value)
                records.append(row)
                return
            account_id = normalize_account_id(value)
            if account_id:
                row = dict(inherited or {})
                row["account_id"] = account_id
                records.append(row)

        for container in (configuration, credentials):
            for key in (
                "accounts",
                "managed_accounts",
                "available_accounts",
                "provider_accounts",
                "discovered_accounts",
                "account_identities",
            ):
                values = container.get(key)
                if isinstance(values, (list, tuple)):
                    for item in values:
                        add(item)

            for key in ("account", "account_details", "selected_account"):
                value = container.get(key)
                if isinstance(value, Mapping):
                    add(value)
                elif value is not None:
                    add(value)

            for key in ("account_id", "account_number"):
                value = container.get(key)
                if value is not None:
                    add(value)

        deduped: dict[str, dict[str, Any]] = {}
        for row in records:
            account_id = (
                normalize_account_id(row.get("account_id"))
                or normalize_account_id(row.get("account_number"))
                or normalize_account_id(row.get("login"))
            )
            if not account_id:
                continue
            row["account_id"] = account_id
            deduped.setdefault(account_id, {}).update(row)

        return list(deduped.values())

    @staticmethod
    def _extract_psc_accounts(context: Any) -> list[str]:
        values: list[str] = []
        scope = getattr(context, "scope", None)
        representation = getattr(context, "representation", None)
        for holder in (scope, representation):
            for attr in ("account_ids",):
                for value in tuple(getattr(holder, attr, ()) or ()):
                    normalized = normalize_account_id(value)
                    if normalized:
                        values.append(normalized)
        return sorted(set(values))

    @staticmethod
    def _provider_context_fields(context: Any) -> tuple[str, str, str]:
        identity = getattr(context, "source_identity", None)
        provider = _clean(getattr(identity, "provider_id", None)) or "UNKNOWN"
        platform = (
            _clean(getattr(identity, "system_name", None))
            or _clean(getattr(identity, "provider_name", None))
        )
        environment = _clean(getattr(identity, "environment", None)) or "unknown"
        return provider, platform or "UNKNOWN", environment

    def observe(self, observation: AccountObservation) -> WorkspaceAccount:
        provider_id = normalize_provider_id(observation.provider_id)
        if provider_id is None:
            raise ValueError("provider_id is required for workspace account observation")
        environment = normalize_environment(observation.environment)
        provider_account_id = normalize_account_id(observation.provider_account_id)
        if provider_account_id is None:
            raise ValueError("provider_account_id is required for workspace account observation")

        # A connection marked verified cannot establish an account's canonical
        # environment when its own environment is unresolved. Preserve the
        # observation, but keep it outside the verified/capacity population.
        identity_state = observation.identity_state
        if environment == "unknown" and identity_state == AccountIdentityState.VERIFIED:
            identity_state = AccountIdentityState.UNKNOWN

        account_key = build_account_key(
            workspace_id=observation.workspace_id,
            provider_id=provider_id,
            environment=environment,
            provider_account_id=provider_account_id,
        )
        workspace_account_id = build_workspace_account_id(account_key)
        now = observation.observed_at
        metadata = dict(observation.metadata)
        observed_provider_label = _clean(observation.provider_id) or provider_id
        observed_environment_label = _clean(observation.environment) or "unknown"
        provider_aliases = set(metadata.get("provider_id_observed_aliases") or ())
        provider_aliases.add(observed_provider_label)
        environment_aliases = set(metadata.get("environment_observed_aliases") or ())
        environment_aliases.add(observed_environment_label)
        metadata["provider_id_observed_aliases"] = sorted(provider_aliases)
        metadata["provider_id_canonical"] = provider_id
        metadata["environment_observed_aliases"] = sorted(environment_aliases)
        metadata["environment_canonical"] = environment

        existing = self.repository.get_by_account_key(
            observation.workspace_id,
            account_key,
        )
        first_seen = existing.first_seen_at if existing else now
        created_at = existing.created_at if existing else now

        account = WorkspaceAccount(
            workspace_account_id=workspace_account_id,
            workspace_id=observation.workspace_id,
            account_key=account_key,
            provider_id=provider_id,
            provider_name=_clean(observation.provider_name) or str(observation.provider_id),
            platform=observation.platform,
            environment=environment,
            provider_account_id=provider_account_id,
            account_name=observation.account_name,
            account_type=observation.account_type,
            currency=observation.currency,
            identity_state=identity_state,
            first_seen_at=first_seen,
            last_seen_at=now,
            metadata=metadata,
            created_at=created_at,
            updated_at=now,
        )

        binding = AccountSourceBinding(
            binding_id=build_workspace_account_id(
                "|".join(
                    (
                        account_key,
                        observation.source_type.value,
                        observation.source_id or "unknown",
                    )
                )
            ),
            workspace_id=observation.workspace_id,
            workspace_account_id=workspace_account_id,
            source_type=observation.source_type,
            source_id=observation.source_id or "unknown",
            provider_connection_id=observation.provider_connection_id,
            psc_id=observation.psc_id,
            last_observed_at=now,
            metadata={
                **dict(observation.metadata),
                "provider_id_observed": observed_provider_label,
                "provider_id_canonical": provider_id,
                "environment_observed": observed_environment_label,
                "environment_canonical": environment,
                "platform_observed": observation.platform,
            },
        )
        return self.repository.upsert_observation(
            account=account,
            binding=binding,
        )

    def observe_connection(self, connection: Any) -> list[WorkspaceAccount]:
        raw_rows = self._extract_account_records(connection)
        state = (
            AccountIdentityState.VERIFIED
            if bool(getattr(connection, "verified", False))
            else AccountIdentityState.DISCOVERED
        )
        observed_at = getattr(connection, "updated_at", None) or utcnow()

        accounts: list[WorkspaceAccount] = []
        for raw in raw_rows:
            account_id = normalize_account_id(raw.get("account_id"))
            if not account_id:
                continue
            observation = self._account_observation(
                connection,
                raw,
                provider_account_id=account_id,
                identity_state=state,
                source_type=AccountSourceType.PROVIDER_CONNECTION,
                source_id=str(connection.id),
            )
            observation = AccountObservation(
                workspace_id=observation.workspace_id,
                provider_id=observation.provider_id,
                provider_name=observation.provider_name,
                environment=observation.environment,
                provider_account_id=observation.provider_account_id,
                platform=observation.platform,
                account_name=observation.account_name,
                account_type=observation.account_type,
                currency=observation.currency,
                identity_state=observation.identity_state,
                provider_connection_id=observation.provider_connection_id,
                psc_id=observation.psc_id,
                source_type=observation.source_type,
                source_id=observation.source_id,
                observed_at=observed_at,
                metadata=observation.metadata,
            )
            accounts.append(self.observe(observation))
        return accounts

    def observe_psc(self, connection: Any, context: Any) -> list[WorkspaceAccount]:
        provider, platform, environment = self._provider_context_fields(context)
        observed_at = (
            getattr(getattr(context, "health", None), "observed_at", None)
            or getattr(context, "updated_at", None)
            or utcnow()
        )
        accounts: list[WorkspaceAccount] = []
        for account_id in self._extract_psc_accounts(context):
            accounts.append(
                self.observe(
                    AccountObservation(
                        workspace_id=int(connection.workspace_id),
                        provider_id=provider,
                        provider_name=provider,
                        platform=platform,
                        environment=environment,
                        provider_account_id=account_id,
                        identity_state=(
                            AccountIdentityState.VERIFIED
                            if bool(getattr(connection, "verified", False))
                            else AccountIdentityState.DISCOVERED
                        ),
                        provider_connection_id=str(connection.id),
                        psc_id=str(context.psc_id),
                        source_type=AccountSourceType.PROVIDER_SOURCE_CONTEXT,
                        source_id=str(context.psc_id),
                        observed_at=observed_at,
                        metadata={
                            "source": "PROVIDER_SOURCE_CONTEXT",
                            "psc_id": str(context.psc_id),
                            "provider_connection_id": str(connection.id),
                        },
                    )
                )
            )
        return accounts

    def observe_evidence_backfill(self, workspace_id: int) -> list[WorkspaceAccount]:
        """
        One-way bootstrap from the existing V2 Evidence Registry.

        This is a discovery/backfill source, not the canonical account
        authority. Once persisted, Claim Builder reads the durable topology
        rather than the Evidence Registry.
        """
        from app.services.evidence_registry_v2_service import (
            get_v2_evidence_registry,
        )

        records = get_v2_evidence_registry(workspace_id)
        seen: set[tuple[str, str, str]] = set()
        accounts: list[WorkspaceAccount] = []

        # A synthetic connection object is avoided. Evidence records are
        # converted directly into AccountObservation so credentials cannot leak
        # through a compatibility object.
        for record in records:
            provider = record.get("provider") or {}
            metadata = record.get("metadata") or {}

            provider_name = (
                _clean(provider.get("provider_name"))
                or _clean(provider.get("provider_platform"))
                or "UNKNOWN"
            )
            provider_id = normalize_provider_id(provider_name)
            if provider_id is None:
                continue
            environment = normalize_environment(
                _clean(provider.get("account_environment"))
                or _clean(metadata.get("environment"))
            )
            platform = _clean(provider.get("provider_platform"))
            account_id = (
                _clean(provider.get("broker_account_id"))
                or _clean(metadata.get("account_id"))
            )
            if not account_id:
                continue

            dedupe = (provider_id, environment, account_id)
            if dedupe in seen:
                continue
            seen.add(dedupe)

            now = utcnow()
            accounts.append(
                self.observe(
                    AccountObservation(
                        workspace_id=workspace_id,
                        provider_id=provider_id,
                        provider_name=provider_name,
                        platform=platform,
                        environment=environment,
                        provider_account_id=account_id,
                        account_name=_clean(provider.get("broker_account_name")),
                        account_type=_clean(metadata.get("account_type")),
                        currency=_clean(provider.get("account_currency")),
                        identity_state=AccountIdentityState.DISCOVERED,
                        source_type=AccountSourceType.EVIDENCE_REGISTRY_BACKFILL,
                        source_id=f"workspace:{workspace_id}",
                        observed_at=now,
                        metadata={
                            "source": "EVIDENCE_REGISTRY_BACKFILL",
                            "canonical_evidence_id": record.get("canonical_evidence_id"),
                            "evidence_type": record.get("evidence_type"),
                        },
                    )
                )
            )
        return accounts

    def reconcile_workspace(
        self,
        workspace_id: int,
        *,
        include_evidence_backfill: bool = False,
    ) -> dict[str, Any]:
        """
        Reconcile canonical workspace account topology.

        Provider Connections own provider/account discovery; PSC mirrors the
        discovered account scope as source context; Evidence Registry remains
        a one-way bootstrap/backfill source.
        """
        provider_service = self._provider_service()

        discovery_results = []
        try:
            discovery_results = provider_service.discover_account_identities(
                workspace_id
            )
        except Exception:
            # Discovery is additive. Existing persisted snapshots and Evidence
            # Registry backfill remain usable even when one provider discovery
            # path is unavailable.
            discovery_results = []

        discovery_by_connection = {
            str(item.connection_id): item
            for item in discovery_results
        }

        discovered: dict[str, WorkspaceAccount] = {}
        connections = provider_service.persistence.workspace_connections(
            workspace_id
        )

        psc_service = None
        try:
            from app.services.provider_source_context.service import (
                provider_source_context_service,
            )
            psc_service = provider_source_context_service
        except Exception:
            psc_service = None

        account_discovery_connections = 0
        account_discovery_identities = 0
        psc_scope_updates = 0

        for connection in connections:
            connection_id = str(connection.id)
            discovery = discovery_by_connection.get(connection_id)
            discovered_ids = [
                account.account_id
                for account in (discovery.accounts if discovery is not None else [])
            ]

            if discovery is not None and discovery.accounts:
                account_discovery_connections += 1
                account_discovery_identities += len(discovery.accounts)

            # Persisted provider discovery snapshots and explicit connection
            # identities are folded into connection.configuration by Provider
            # Connections. observe_connection remains the single canonical
            # mapping from source observation to workspace identity.
            for account in self.observe_connection(connection):
                discovered[account.workspace_account_id] = account

            if psc_service is not None:
                context = psc_service.get_for_provider_connection(
                    workspace_id=workspace_id,
                    provider_connection_id=connection_id,
                )
                if context is not None and discovered_ids:
                    updated_context = psc_service.merge_account_ids(
                        workspace_id=workspace_id,
                        psc_id=str(context.psc_id),
                        account_ids=discovered_ids,
                        actor_id="institutional_account_topology",
                        reason=(
                            "Provider Connection account discovery synchronized "
                            "into Provider Source Context scope."
                        ),
                    )
                    if updated_context.scope.account_ids != context.scope.account_ids:
                        psc_scope_updates += 1

                    for account in self.observe_psc(
                        connection,
                        updated_context,
                    ):
                        discovered[account.workspace_account_id] = account
                elif context is not None:
                    for account in self.observe_psc(connection, context):
                        discovered[account.workspace_account_id] = account

        # Evidence Registry is explicitly retained as a backfill/bootstrap
        # source, never as the long-term source of truth for account existence.
        #
        # IMPORTANT: Evidence Registry backfill is intentionally NOT part of
        # the normal Claim Builder reconciliation hot path. The registry may
        # contain a large evidence volume, and querying the entire registry
        # during every account reconciliation makes account topology dependent
        # on an unrelated evidence read. Provider Connections + PSC are the
        # authoritative discovery inputs for this reconciliation.
        #
        # Use include_evidence_backfill=True only for an explicit bootstrap
        # operation when legacy evidence-only account identities need to be
        # migrated into the canonical topology.
        evidence_backfill_attempted = False
        evidence_backfill_succeeded = False
        evidence_backfill_accounts = 0
        evidence_backfill_error: str | None = None

        if include_evidence_backfill:
            evidence_backfill_attempted = True
            try:
                backfill_accounts = self.observe_evidence_backfill(workspace_id)
                for account in backfill_accounts:
                    discovered[account.workspace_account_id] = account
                evidence_backfill_succeeded = True
                evidence_backfill_accounts = len(backfill_accounts)
            except Exception as exc:
                # Backfill is optional bootstrap work. A failure here must not
                # invalidate provider/PSC account discovery or Claim Builder
                # reconciliation. Preserve the error as diagnostic metadata.
                evidence_backfill_error = str(exc)

        current = self.repository.list_workspace_accounts(workspace_id)
        current_ids = {item.workspace_account_id for item in current}
        persisted_ids = set(discovered)
        unchanged = current_ids - persisted_ids

        return {
            "workspace_id": workspace_id,
            "accounts": [
                item.to_dict()
                for item in self.repository.list_workspace_accounts(workspace_id)
            ],
            "reconciliation": {
                "connections_scanned": len(connections),
                "account_discovery_connections": account_discovery_connections,
                "account_discovery_identities": account_discovery_identities,
                "psc_scope_updates": psc_scope_updates,
                "accounts_observed_now": len(persisted_ids),
                "accounts_registered": len(persisted_ids),
                "existing_accounts_retained": len(unchanged),
                "source_of_truth": "INSTITUTIONAL_SOURCE_TOPOLOGY",
                "provider_account_discovery_role": "SOURCE_OBSERVATION",
                "evidence_registry_role": "BACKFILL_ONLY",
                "evidence_backfill": {
                    "attempted": evidence_backfill_attempted,
                    "succeeded": evidence_backfill_succeeded,
                    "accounts_observed": evidence_backfill_accounts,
                    "error": evidence_backfill_error,
                },
            },
        }

    def deactivate_connection_bindings(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
        db: Any | None = None,
        reason: str = "Provider Connection deleted.",
    ) -> dict[str, int]:
        """Deactivate only source bindings owned by an explicitly deleted connection."""
        return self.repository.deactivate_connection_bindings(
            workspace_id=int(workspace_id),
            provider_connection_id=str(provider_connection_id),
            db=db,
            reason=reason,
        )

    def list_workspace_account_profile_projections(
        self,
        workspace_id: int,
        *,
        page: int = 1,
        page_size: int = 50,
        workspace_account_id: str | None = None,
    ) -> dict[str, Any]:
        """Return a safe, bounded identity projection for PTL account profiles.

        Pagination and binding selection are applied in the owning repository.
        Native account identifiers and raw metadata never leave this method.
        """
        if page < 1 or page_size < 1 or page_size > 100:
            raise ValueError("Account projection page must be positive and page size must be between 1 and 100.")
        if workspace_account_id:
            accounts = self.repository.list_workspace_accounts(
                int(workspace_id), workspace_account_id=str(workspace_account_id)
            )
            total = len(accounts)
        else:
            total = self.repository.count_workspace_accounts(int(workspace_id))
            accounts = self.repository.list_workspace_accounts(
                int(workspace_id),
                offset=(page - 1) * page_size,
                limit=page_size,
            )
        account_ids = [str(account.workspace_account_id) for account in accounts]
        bindings = self.repository.list_bindings(
            int(workspace_id),
            workspace_account_ids=account_ids,
        ) if account_ids else []
        binding_rows: dict[str, list[AccountSourceBinding]] = {}
        for binding in bindings:
            if int(binding.workspace_id) != int(workspace_id):
                continue
            binding_rows.setdefault(str(binding.workspace_account_id), []).append(binding)

        items = []
        for account in accounts:
            if int(account.workspace_id) != int(workspace_id):
                continue
            rows = binding_rows.get(str(account.workspace_account_id), [])
            active = [
                item for item in rows
                if str(item.state.value if hasattr(item.state, "value") else item.state).upper() == "ACTIVE"
            ]
            active_connections = sum(
                1 for item in active
                if str(item.source_type.value if hasattr(item.source_type, "value") else item.source_type).upper()
                == AccountSourceType.PROVIDER_CONNECTION.value
            )
            active_psc = sum(
                1 for item in active
                if str(item.source_type.value if hasattr(item.source_type, "value") else item.source_type).upper()
                == AccountSourceType.PROVIDER_SOURCE_CONTEXT.value
            )
            native_id = str(account.provider_account_id or "")
            masked_native_id = (
                f"…{native_id[-4:]}" if len(native_id) > 4
                else ("Present" if native_id else "Not recorded")
            )
            items.append({
                "workspace_id": int(workspace_id),
                "workspace_account_id": str(account.workspace_account_id),
                "provider_id": str(account.provider_id),
                "provider_name": str(account.provider_name),
                "platform": account.platform,
                "environment": str(account.environment),
                "provider_account_id_masked": masked_native_id,
                "account_name": account.account_name,
                "account_type": account.account_type,
                "currency": account.currency,
                "identity_state": str(account.identity_state.value if hasattr(account.identity_state, "value") else account.identity_state).upper(),
                "first_seen_at": account.first_seen_at.isoformat() if account.first_seen_at else None,
                "last_seen_at": account.last_seen_at.isoformat() if account.last_seen_at else None,
                "source_count": len(rows),
                "active_source_count": len(active),
                "active_provider_connection_count": active_connections,
                "active_provider_source_context_count": active_psc,
                "active_authoritative_binding_count": active_connections + active_psc,
                "broker_account_reconciliation": {
                    "state": "NOT_RECONCILED",
                    "notice": "BrokerAccount identities remain separate until an explicit server/environment reconciliation contract is established.",
                },
            })
        return {
            "workspace_id": int(workspace_id),
            "items": items,
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": False if workspace_account_id else page * page_size < total,
            "source_of_truth": "INSTITUTIONAL_SOURCE_TOPOLOGY",
            "broker_account_reconciliation": "NOT_RECONCILED",
        }

    def list_workspace_accounts(self, workspace_id: int) -> dict[str, Any]:
        accounts = self.repository.list_workspace_accounts(workspace_id)
        bindings = self.repository.list_bindings(workspace_id)

        counts: dict[str, int] = {}
        for binding in bindings:
            counts[binding.workspace_account_id] = counts.get(binding.workspace_account_id, 0) + 1

        serialized = []
        for account in accounts:
            row = account.to_dict()
            row["source_count"] = counts.get(account.workspace_account_id, 0)
            serialized.append(row)

        return {
            "workspace_id": workspace_id,
            "accounts": serialized,
            "count": len(serialized),
            "source_of_truth": "INSTITUTIONAL_SOURCE_TOPOLOGY",
        }


institutional_account_topology_service = InstitutionalAccountTopologyService()


__all__ = [
    "InstitutionalAccountTopologyService",
    "institutional_account_topology_service",
]
