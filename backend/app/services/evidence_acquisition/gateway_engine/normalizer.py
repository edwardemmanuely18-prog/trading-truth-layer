"""
Trading Truth Layer (TTL)

Gateway Evidence Acquisition Engine

Normalizer

Institutional normalization layer.

Every gateway adapter returns native provider objects.

Normalizers transform provider-specific objects into canonical
normalized dictionaries before translation into GatewayEvidence.
"""

from __future__ import annotations

from abc import ABC
from abc import abstractmethod

from dataclasses import dataclass
from dataclasses import field

from typing import Any
from typing import Dict
from collections.abc import Mapping


@dataclass(slots=True)
class NormalizationResult:
    normalized: bool

    data: Dict[str, Any] | None = None

    warnings: list[str] = field(
        default_factory=list,
    )

    errors: list[str] = field(
        default_factory=list,
    )

    metadata: Dict[str, Any] = field(
        default_factory=dict,
    )

    @property
    def successful(
        self,
    ) -> bool:
        return (
            self.normalized
            and not self.errors
        )


class BaseNormalizer(
    ABC,
):
    @property
    @abstractmethod
    def evidence_type(
        self,
    ) -> str:
        raise NotImplementedError

    @abstractmethod
    def normalize(
        self,
        *,
        evidence_type: str,
        obj: Any,
    ) -> NormalizationResult:
        raise NotImplementedError


class GatewayNormalizerRegistry:

    def __init__(
        self,
    ) -> None:
        self._normalizers: dict[
            str,
            BaseNormalizer,
        ] = {}

    def register(
        self,
        normalizer: BaseNormalizer,
    ) -> None:
        self._normalizers[
            str(
                normalizer.evidence_type
            ).strip().lower()
        ] = normalizer

    def unregister(
        self,
        evidence_type: str,
    ) -> None:
        self._normalizers.pop(
            str(
                evidence_type
            ).strip().lower(),
            None,
        )

    def get(
        self,
        evidence_type: str,
    ) -> BaseNormalizer | None:
        return self._normalizers.get(
            str(
                evidence_type
            ).strip().lower()
        )

    def supports(
        self,
        evidence_type: str,
    ) -> bool:
        return (
            str(
                evidence_type
            ).strip().lower()
            in self._normalizers
        )

    def registered_types(
        self,
    ) -> list[str]:
        return sorted(
            self._normalizers.keys()
        )


class GatewayNormalizationManager:

    def __init__(
        self,
        registry: GatewayNormalizerRegistry,
    ) -> None:
        self.registry = registry

    def normalize(
        self,
        *,
        evidence_type: str,
        obj: Any,
    ) -> NormalizationResult:

        normalizer = self.registry.get(
            evidence_type
        )

        if normalizer is None:
            return NormalizationResult(
                normalized=False,
                errors=[
                    (
                        "No Gateway normalizer registered "
                        f"for '{evidence_type}'."
                    )
                ],
            )

        return normalizer.normalize(
            evidence_type=evidence_type,
            obj=obj,
        )


class DictionaryNormalizer(
    BaseNormalizer,
):
    """
    Generic dictionary normalizer.

    Provider-specific aliases are expressed only when they represent
    a semantic mapping into the canonical Gateway vocabulary.
    """

    def normalize(
        self,
        *,
        obj: Any,
        evidence_type: str = "",
    ) -> NormalizationResult:

        if obj is None:
            return NormalizationResult(
                normalized=False,
                errors=[
                    "Cannot normalize a None object.",
                ],
            )

        try:
            data = self.build_dictionary(
                obj
            )

            if not isinstance(
                data,
                dict,
            ):
                return NormalizationResult(
                    normalized=False,
                    errors=[
                        "Normalizer did not return a dictionary.",
                    ],
                )

            data = self.clean_dictionary(
                data
            )

            return NormalizationResult(
                normalized=True,
                data=data,
            )

        except Exception as exc:
            return NormalizationResult(
                normalized=False,
                errors=[
                    str(exc),
                ],
            )

    @abstractmethod
    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    @staticmethod
    def _nested_value(
        obj: Any,
        *path: str,
    ) -> Any:
        """Safely resolve a nested mapping/object path."""
        current = obj
        for key in path:
            if current is None:
                return None
            if isinstance(current, Mapping):
                current = current.get(key)
            else:
                current = getattr(current, key, None)
        return current

    @classmethod
    def _first_non_empty(
        cls,
        *values: Any,
    ) -> Any:
        for value in values:
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            return value
        return None

    @classmethod
    def _provider_reference(
        cls,
        obj: Any,
        *identifiers: str,
    ) -> str | None:
        """Resolve an explicit provider-native reference without synthesis."""
        candidates = [
            cls.as_string_from(obj, "provider_reference"),
            cls.as_string_from(obj, "native_identifier"),
            *[cls.as_string_from(obj, name) for name in identifiers],
        ]
        for candidate in candidates:
            if candidate:
                return candidate
        return None

    @classmethod
    def _account_currency(
        cls,
        obj: Any,
    ) -> str | None:
        """
        Resolve account currency from direct fields first, then common
        broker-summary representations such as IBKR accountSummary.
        """
        direct = cls._first_non_empty(
            cls.as_string_from(obj, "currency"),
            cls.as_string_from(obj, "account_currency"),
            cls.as_string_from(obj, "base_currency"),
        )
        if direct is not None:
            return direct

        summary = cls._first_non_empty(
            cls._nested_value(obj, "account_summary"),
            cls._nested_value(obj, "summary"),
        )

        if isinstance(summary, Mapping):
            # IBKR account summary entries typically contain a currency on
            # individual tag records rather than at the summary root.
            for value in summary.values():
                if isinstance(value, Mapping):
                    currency = cls._first_non_empty(
                        value.get("currency"),
                        value.get("Currency"),
                    )
                    if currency is not None:
                        return str(currency).strip()

            currency = cls._first_non_empty(
                summary.get("currency"),
                summary.get("Currency"),
            )
            if currency is not None:
                return str(currency).strip()

        return None

    def _environment(
        self,
        obj: Any,
    ) -> str | None:
        """
        Resolve provider environment without conflating it with lifecycle
        state such as ``active``, ``connected`` or ``ready``.

        Only explicit environment fields or a known environment vocabulary
        are accepted from broader broker-account fields.
        """
        known = {
            "live",
            "production",
            "prod",
            "paper",
            "demo",
            "sandbox",
            "simulation",
            "simulated",
            "test",
            "practice",
        }

        def normalize_candidate(value: Any) -> str | None:
            if value is None:
                return None
            text = str(value).strip()
            if not text:
                return None
            lowered = text.lower()
            if lowered in known:
                return lowered
            return None

        for value in (
            self.value(obj, "environment"),
            self.value(obj, "account_environment"),
            self.value(obj, "gateway_environment"),
            self.value(obj, "connection_environment"),
        ):
            normalized = normalize_candidate(value)
            if normalized is not None:
                return normalized

        context = self._nested_value(
            obj,
            "_gateway_context",
        )
        if isinstance(context, Mapping):
            for value in (
                context.get("environment"),
                context.get("account_environment"),
                context.get("gateway_environment"),
            ):
                normalized = normalize_candidate(value)
                if normalized is not None:
                    return normalized

        # ``account_type`` is accepted only when it explicitly denotes a
        # known environment value; strings such as "active" are rejected.
        normalized = normalize_candidate(
            self.value(obj, "account_type")
        )
        if normalized is not None:
            return normalized

        return None

    @staticmethod
    def as_string_from(
        obj: Any,
        *keys: str,
    ) -> str | None:
        for key in keys:
            if isinstance(obj, Mapping):
                value = obj.get(key)
            else:
                value = getattr(obj, key, None)

            if value is not None:
                text = str(value).strip()
                if text:
                    return text
        return None

    def project_fields(
        self,
        obj: Any,
        *,
        target_fields: tuple[str, ...],
        aliases: Dict[
            str,
            tuple[str, ...],
        ] | None = None,
    ) -> Dict[str, Any]:

        aliases = aliases or {}

        available = self._object_mapping(
            obj
        )

        result: Dict[str, Any] = {}

        consumed: set[str] = set()

        lowered = {
            str(key).strip().lower(): key
            for key in available
        }

        for target in target_fields:
            candidates = (
                target,
                *aliases.get(
                    target,
                    (),
                ),
            )

            source_key = None

            for candidate in candidates:

                if candidate in available:
                    source_key = candidate
                    break

                actual = lowered.get(
                    str(candidate)
                    .strip()
                    .lower()
                )

                if actual is not None:
                    source_key = actual
                    break

            if source_key is not None:
                result[target] = available[
                    source_key
                ]

                consumed.add(
                    source_key
                )

        extras = {
            str(key): value
            for key, value in available.items()
            if key not in consumed
            and key != "_provider_fields"
            and value is not None
        }

        if extras:
            result[
                "_provider_fields"
            ] = extras

        return result

    @staticmethod
    def _object_mapping(
        obj: Any,
    ) -> Dict[str, Any]:

        if isinstance(
            obj,
            dict,
        ):
            return dict(obj)

        if hasattr(
            obj,
            "_asdict",
        ):
            return dict(
                obj._asdict()
            )

        try:
            from dataclasses import (
                asdict,
                is_dataclass,
            )

            if is_dataclass(obj):
                return dict(
                    asdict(obj)
                )

        except Exception:
            pass

        if hasattr(
            obj,
            "__dict__",
        ):
            return dict(
                vars(obj)
            )

        return {
            "value": obj
        }

    def clean_dictionary(
        self,
        data: Dict[str, Any],
    ) -> Dict[str, Any]:

        cleaned: Dict[str, Any] = {}

        for key, value in data.items():

            if value is None:
                continue

            if isinstance(
                value,
                str,
            ):
                value = value.strip()

            cleaned[key] = value

        return cleaned

    def as_string(
        self,
        obj: Any,
        key: str,
    ) -> str | None:

        value = self.value(
            obj,
            key,
        )

        if value is None:
            return None

        return str(
            value
        ).strip()

    def value(
        self,
        obj: Any,
        key: str,
    ) -> Any:

        if isinstance(
            obj,
            dict,
        ):
            return obj.get(key)

        return getattr(
            obj,
            key,
            None,
        )

    def value_alias(
        self,
        obj: Any,
        *keys: str,
    ) -> Any:

        for key in keys:
            value = self.value(
                obj,
                key,
            )

            if value is not None:
                return value

        return None

    def as_float(
        self,
        obj: Any,
        key: str,
    ) -> float | None:

        value = self.value(
            obj,
            key,
        )

        if value is None:
            return None

        return float(value)

    def as_integer(
        self,
        obj: Any,
        key: str,
    ) -> int | None:

        value = self.value(
            obj,
            key,
        )

        if value is None:
            return None

        return int(value)

    def as_boolean(
        self,
        obj: Any,
        key: str,
    ) -> bool | None:

        value = self.value(
            obj,
            key,
        )

        if value is None:
            return None

        return bool(value)


# ============================================================================
# Infrastructure
# ============================================================================


class GatewayNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "gateways"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        return {
            "gateway_id":
                self.as_string(
                    obj,
                    "gateway_id",
                ),

            "gateway_name":
                self.as_string(
                    obj,
                    "gateway_name",
                ),

            "gateway_type":
                self.as_string(
                    obj,
                    "gateway_type",
                ),

            "environment":
                self._environment(obj),

            "provider_reference":
                self.as_string_from(
                    obj,
                    "provider_reference",
                    "gateway_id",
                ),

            "provider_reference_type":
                (
                    "gateway_id"
                    if self.as_string_from(obj, "gateway_id")
                    else None
                ),

            "gateway_version":
                self.as_string(
                    obj,
                    "gateway_version",
                )
                or self.as_string(
                    obj,
                    "version",
                ),

            "vendor":
                self.as_string(
                    obj,
                    "vendor",
                ),

            "host":
                self.as_string(
                    obj,
                    "host",
                ),

            "port":
                self.as_integer(
                    obj,
                    "port",
                ),

            "protocol":
                self.as_string(
                    obj,
                    "protocol",
                ),

            "transport":
                self.as_string(
                    obj,
                    "transport",
                ),

            "connected_at":
                self.value(
                    obj,
                    "connected_at",
                ),

            "disconnected_at":
                self.value(
                    obj,
                    "disconnected_at",
                ),
        }


class SessionNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "sessions"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        return {
            "session_id":
                self.as_string(
                    obj,
                    "session_id",
                ),

            "session_status":
                self.as_string(
                    obj,
                    "session_status",
                )
                or self.as_string(
                    obj,
                    "state",
                ),

            "environment":
                self._environment(obj),

            "active":
                self.value_alias(
                    obj,
                    "active",
                    "connected",
                ),

            "authenticated":
                self.as_boolean(
                    obj,
                    "authenticated",
                ),

            "login_time":
                self.value(
                    obj,
                    "login_time",
                ),

            "logout_time":
                self.value(
                    obj,
                    "logout_time",
                ),

            "last_heartbeat":
                self.value(
                    obj,
                    "last_heartbeat",
                ),
        }


class AuthenticationNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "authentications"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        authentication_id = self.as_string_from(
            obj,
            "authentication_id",
        )

        provider_reference = self.as_string_from(
            obj,
            "provider_reference",
        )

        native_identifier = self.as_string_from(
            obj,
            "native_identifier",
        )

        # Authentication identity is provider-native infrastructure identity.
        # Preserve the identifier fields so they survive normalization and
        # remain available to the canonical registry/UI.
        return {
            "environment":
                self._environment(obj),

            "authentication_id":
                authentication_id,

            "provider_reference":
                provider_reference
                or authentication_id
                or native_identifier,

            "native_identifier":
                native_identifier
                or authentication_id,

            "provider_reference_type": (
                "authentication_id"
                if authentication_id
                else "native_identifier"
                if native_identifier
                else None
            ),

            "username":
                self.as_string(
                    obj,
                    "username",
                )
                or self.as_string(
                    obj,
                    "user",
                ),

            "account_id":
                self.as_string(
                    obj,
                    "account_id",
                )
                or self.as_string(
                    obj,
                    "account",
                ),

            "authenticated":
                self.as_boolean(
                    obj,
                    "authenticated",
                ),

            "authentication_method":
                self.as_string(
                    obj,
                    "authentication_method",
                ),

            "permissions":
                self.value(
                    obj,
                    "permissions",
                ),

            "observed_at": self.value_alias(
                obj,
                "observed_at",
                "source_observed_at",
                "snapshot_time",
            ),
        }


class EndpointNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "endpoints"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        return {
            "environment":
                self._environment(obj),

            "endpoint_id":
                self.as_string(
                    obj,
                    "endpoint_id",
                ),

            "endpoint_name":
                self.as_string(
                    obj,
                    "endpoint_name",
                ),

            "host":
                self.as_string(
                    obj,
                    "host",
                ),

            "port":
                self.as_integer(
                    obj,
                    "port",
                ),

            "protocol":
                self.as_string(
                    obj,
                    "protocol",
                ),

            "transport":
                self.as_string(
                    obj,
                    "transport",
                ),

            "secure":
                self.as_boolean(
                    obj,
                    "secure",
                ),

            "available":
                self.as_boolean(
                    obj,
                    "available",
                ),

            "latency_ms":
                self.as_float(
                    obj,
                    "latency_ms",
                ),
        }


class ConnectionNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "connections"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        return {
            "environment":
                self._environment(obj),

            "connection_id":
                self.as_string(
                    obj,
                    "connection_id",
                ),

            "provider_connection_id":
                self.as_string(
                    obj,
                    "provider_connection_id",
                ),

            "connection_status":
                self.as_string(
                    obj,
                    "connection_status",
                )
                or self.as_string(
                    obj,
                    "status",
                ),

            "latency_ms":
                self.as_float(
                    obj,
                    "latency_ms",
                ),

            "last_heartbeat":
                self.value(
                    obj,
                    "last_heartbeat",
                ),

            "established_at":
                self.value(
                    obj,
                    "established_at",
                ),

            "closed_at":
                self.value(
                    obj,
                    "closed_at",
                ),

            "encrypted":
                self.as_boolean(
                    obj,
                    "encrypted",
                ),

            "compression_enabled":
                self.as_boolean(
                    obj,
                    "compression_enabled",
                ),
        }


class AccountNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "accounts"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        account_id = self.as_string_from(
            obj,
            "account_id",
            "gateway_account_id",
            "account",
            "acctNumber",
            "account_number",
        )

        gateway_account_id = self.as_string_from(
            obj,
            "gateway_account_id",
            "account_id",
            "account",
            "acctNumber",
            "account_number",
        )

        account_name = self.as_string_from(
            obj,
            "account_name",
            "name",
        ) or account_id

        currency = self._account_currency(obj)

        return {
            "gateway_account_id": gateway_account_id,
            "account_id": account_id,
            "account_name": account_name,
            "account_alias": self.as_string_from(
                obj,
                "account_alias",
                "alias",
            ),
            "organization_id": self.as_string_from(
                obj,
                "organization_id",
            ),
            "organization_name": self.as_string_from(
                obj,
                "organization_name",
            ),
            "broker_name": (
                self.as_string_from(obj, "broker_name")
                or self.as_string_from(obj, "broker")
                or self.as_string_from(obj, "vendor")
            ),
            "environment": (
                self.as_string_from(obj, "environment")
                or self.as_string_from(obj, "account_type")
            ),
            "currency": currency,
            "account_currency": currency,
            "timezone": self.as_string_from(
                obj,
                "timezone",
            ),
            "active": self.value_alias(
                obj,
                "active",
                "connected",
            ),
            "read_only": self.as_boolean(
                obj,
                "read_only",
            ),
            "permissions": self.value(
                obj,
                "permissions",
            ),
            "provider_reference": (
                account_id
                or gateway_account_id
            ),
            "provider_reference_type": (
                "account_id"
                if account_id
                else "gateway_account_id"
            ) if (account_id or gateway_account_id) else None,
            "account_summary": self.value_alias(
                obj,
                "account_summary",
                "summary",
            ),

            "observed_at": self.value_alias(
                obj,
                "observed_at",
                "source_observed_at",
                "snapshot_time",
            ),
        }




# ============================================================================
# Financial
# ============================================================================


class BalanceNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "balances"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:
        financial = self.value(obj, "financial") or {}
        account_id = self.as_string_from(
            obj,
            "account_id",
            "gateway_account_id",
            "account",
            "acctNumber",
            "account_number",
        ) or self.as_string_from(
            financial,
            "account_id",
            "gateway_account_id",
            "account",
        )
        currency = self._account_currency(obj) or self._account_currency(financial)
        return {
            "balance_id": self.as_string_from(obj, "balance_id"),
            "account_id": account_id,
            "currency": currency,
            "balance": self.as_float(obj, "balance") if self.value(obj, "balance") is not None else self.as_float(financial, "balance"),
            "equity": self.as_float(obj, "equity") if self.value(obj, "equity") is not None else self.as_float(financial, "equity"),
            "credit": self.as_float(obj, "credit"),
            "floating_profit": self.as_float(obj, "floating_profit"),
            "realized_profit": self.as_float(obj, "realized_profit"),
            "unrealized_profit": self.as_float(obj, "unrealized_profit"),
            "cash": self.as_float(obj, "cash"),
            "available_funds": self.as_float(obj, "available_funds"),
            "withdrawable_funds": self.as_float(obj, "withdrawable_funds"),
            "buying_power": self.as_float(obj, "buying_power"),
            "reserved_funds": self.as_float(obj, "reserved_funds"),
            "bonus": self.as_float(obj, "bonus"),
            "account_value": self.as_float(obj, "account_value"),
            "snapshot_time": self.value_alias(obj, "snapshot_time", "observed_at", "timestamp"),
            "observed_at": self.value_alias(obj, "observed_at", "source_observed_at", "snapshot_time", "timestamp"),
            "environment": self._environment(obj),
            "provider_reference": self.as_string_from(
                obj, "provider_reference", "native_identifier", "balance_id"
            ) or account_id,
            "provider_reference_type": (
                self.as_string_from(obj, "provider_reference_type")
                or ("balance_id" if self.as_string_from(obj, "balance_id") else "account_id" if account_id else None)
            ),
        }


class MarginNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "margins"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:
        financial = self.value(obj, "financial") or {}
        account_id = self.as_string_from(
            obj,
            "account_id",
            "gateway_account_id",
            "account",
            "acctNumber",
            "account_number",
        ) or self.as_string_from(financial, "account_id", "gateway_account_id", "account")
        currency = self._account_currency(obj) or self._account_currency(financial)
        return {
            "margin_id": self.as_string_from(obj, "margin_id"),
            "account_id": account_id,
            "currency": currency,
            "margin_used": self.as_float(obj, "margin_used") if self.value(obj, "margin_used") is not None else self.as_float(financial, "margin_used"),
            "free_margin": self.as_float(obj, "free_margin") if self.value(obj, "free_margin") is not None else self.as_float(financial, "free_margin"),
            "margin_level": self.as_float(obj, "margin_level") if self.value(obj, "margin_level") is not None else self.as_float(financial, "margin_level"),
            "initial_margin": self.as_float(obj, "initial_margin"),
            "maintenance_margin": self.as_float(obj, "maintenance_margin"),
            "required_margin": self.as_float(obj, "required_margin"),
            "available_margin": self.as_float(obj, "available_margin"),
            "stop_out_level": self.as_float(obj, "stop_out_level"),
            "margin_call_level": self.as_float(obj, "margin_call_level"),
            "leverage": self.as_float(obj, "leverage"),
            "risk_exposure": self.as_float(obj, "risk_exposure"),
            "margin_utilization": self.as_float(obj, "margin_utilization"),
            "snapshot_time": self.value_alias(obj, "snapshot_time", "observed_at", "timestamp"),
            "observed_at": self.value_alias(obj, "observed_at", "source_observed_at", "snapshot_time", "timestamp"),
            "environment": self._environment(obj),
            "provider_reference": self.as_string_from(
                obj, "provider_reference", "native_identifier", "margin_id"
            ) or account_id,
            "provider_reference_type": (
                self.as_string_from(obj, "provider_reference_type")
                or ("margin_id" if self.as_string_from(obj, "margin_id") else "account_id" if account_id else None)
            ),
        }


class EquityNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "equities"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:
        financial = self.value(obj, "financial") or {}
        account_id = self.as_string_from(
            obj,
            "account_id",
            "gateway_account_id",
            "account",
            "acctNumber",
            "account_number",
        ) or self.as_string_from(financial, "account_id", "gateway_account_id", "account")
        currency = self._account_currency(obj) or self._account_currency(financial)
        return {
            "equity_id": self.as_string_from(obj, "equity_id"),
            "account_id": account_id,
            "currency": currency,
            "opening_balance": self.as_float(obj, "opening_balance"),
            "current_balance": self.as_float(obj, "current_balance") if self.value(obj, "current_balance") is not None else self.as_float(financial, "balance"),
            "current_equity": self.as_float(obj, "current_equity") if self.value(obj, "current_equity") is not None else self.as_float(financial, "equity"),
            "peak_equity": self.as_float(obj, "peak_equity"),
            "minimum_equity": self.as_float(obj, "minimum_equity"),
            "floating_profit": self.as_float(obj, "floating_profit"),
            "realized_profit": self.as_float(obj, "realized_profit"),
            "unrealized_profit": self.as_float(obj, "unrealized_profit"),
            "daily_profit": self.as_float(obj, "daily_profit"),
            "weekly_profit": self.as_float(obj, "weekly_profit"),
            "monthly_profit": self.as_float(obj, "monthly_profit"),
            "account_return_pct": self.as_float(obj, "account_return_pct"),
            "snapshot_time": self.value_alias(obj, "snapshot_time", "observed_at", "timestamp"),
            "observed_at": self.value_alias(obj, "observed_at", "source_observed_at", "snapshot_time", "timestamp"),
            "environment": self._environment(obj),
            "provider_reference": self.as_string_from(
                obj, "provider_reference", "native_identifier", "equity_id"
            ) or account_id,
            "provider_reference_type": (
                self.as_string_from(obj, "provider_reference_type")
                or ("equity_id" if self.as_string_from(obj, "equity_id") else "account_id" if account_id else None)
            ),
        }


# ============================================================================
# Market
# ============================================================================


class InstrumentNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "instruments"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        instrument_id = self.as_string_from(
            obj,
            "instrument_id",
            "conId",
            "con_id",
        )
        security_id = self.as_string_from(
            obj,
            "security_id",
            "conId",
            "con_id",
        )
        symbol = self.as_string_from(
            obj,
            "symbol",
            "localSymbol",
            "local_symbol",
        )

        currency = self.as_string_from(
            obj,
            "currency",
        )

        return {
            "instrument_id": instrument_id,
            "security_id": security_id,
            "symbol": symbol,
            "symbol_description": (
                self.as_string_from(obj, "symbol_description")
                or self.as_string_from(obj, "description")
            ),
            "security_type": self.as_string_from(
                obj,
                "security_type",
                "secType",
                "securityType",
            ),
            "asset_class": self.as_string_from(
                obj,
                "asset_class",
                "assetClass",
            ),
            "exchange": self.as_string_from(
                obj,
                "exchange",
                "primary_exchange",
                "primaryExchange",
            ),
            "market": self.as_string_from(
                obj,
                "market",
            ),
            "currency": currency,
            "environment": self._environment(obj),
            "base_currency": self.as_string_from(
                obj,
                "base_currency",
                "baseCurrency",
            ),
            "quote_currency": self.as_string_from(
                obj,
                "quote_currency",
                "quoteCurrency",
            ),
            "trading_enabled": self.value_alias(
                obj,
                "trading_enabled",
                "tradable",
            ),
            "provider_reference": self._provider_reference(
                obj,
                "instrument_id",
                "security_id",
                "symbol",
            ),
            "provider_reference_type": (
                "instrument_id"
                if instrument_id
                else "security_id"
                if security_id
                else "symbol"
            ),
        }




class MarketDataNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "market_data"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        market_data_id = self.as_string_from(
            obj,
            "market_data_id",
        )
        instrument_id = self.as_string_from(
            obj,
            "instrument_id",
            "security_id",
        )
        symbol = self.as_string_from(
            obj,
            "symbol",
        )

        return {
            "market_data_id": market_data_id,
            "instrument_id": instrument_id,
            "security_id": self.as_string_from(
                obj,
                "security_id",
                "instrument_id",
            ),
            "symbol": symbol,
            "security_type": self.as_string_from(
                obj,
                "security_type",
                "secType",
            ),
            "asset_class": self.as_string_from(
                obj,
                "asset_class",
            ),
            "exchange": self.as_string_from(
                obj,
                "exchange",
            ),
            "market": self.as_string_from(
                obj,
                "market",
                "primary_exchange",
                "primaryExchange",
            ),
            "currency": self.as_string_from(
                obj,
                "currency",
            ),
            "environment": self._environment(obj),
            "bid": self.as_float(
                obj,
                "bid",
            ),
            "ask": self.as_float(
                obj,
                "ask",
            ),
            "last": self.as_float(
                obj,
                "last",
            ),
            "open_price": self.as_float(
                obj,
                "open_price",
            ),
            "high_price": self.as_float(
                obj,
                "high_price",
            ),
            "low_price": self.as_float(
                obj,
                "low_price",
            ),
            "close_price": self.as_float(
                obj,
                "close_price",
            ),
            "volume": self.as_float(
                obj,
                "volume",
            ),
            "market_timestamp": self.value_alias(
                obj,
                "market_timestamp",
                "observed_at",
                "timestamp",
            ),
            "provider_reference": self._provider_reference(
                obj,
                "market_data_id",
                "instrument_id",
                "symbol",
            ),
            "provider_reference_type": (
                "market_data_id"
                if market_data_id
                else "instrument_id"
                if instrument_id
                else "symbol"
                if symbol
                else None
            ),
        }


class QuoteNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "quotes"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        quote_id = self.as_string_from(
            obj,
            "quote_id",
        )
        instrument_id = self.as_string_from(
            obj,
            "instrument_id",
            "security_id",
        )
        symbol = self.as_string_from(
            obj,
            "symbol",
        )
        bid_price = (
            self.as_float(obj, "bid_price")
            if self.value(obj, "bid_price") is not None
            else self.as_float(obj, "bid")
        )
        ask_price = (
            self.as_float(obj, "ask_price")
            if self.value(obj, "ask_price") is not None
            else self.as_float(obj, "ask")
        )
        spread = (
            self.as_float(obj, "spread")
            if self.value(obj, "spread") is not None
            else (
                ask_price - bid_price
                if bid_price is not None and ask_price is not None
                else None
            )
        )

        return {
            "quote_id": quote_id,
            "instrument_id": instrument_id,
            "security_id": self.as_string_from(
                obj,
                "security_id",
                "instrument_id",
            ),
            "symbol": symbol,
            "security_type": self.as_string_from(
                obj,
                "security_type",
                "secType",
            ),
            "asset_class": self.as_string_from(
                obj,
                "asset_class",
            ),
            "exchange": self.as_string_from(
                obj,
                "exchange",
            ),
            "market": self.as_string_from(
                obj,
                "market",
                "primary_exchange",
                "primaryExchange",
            ),
            "currency": self.as_string_from(
                obj,
                "currency",
            ),
            "environment": self._environment(obj),
            "bid_price": bid_price,
            "ask_price": ask_price,
            "bid_size": self.as_float(
                obj,
                "bid_size",
            ),
            "ask_size": self.as_float(
                obj,
                "ask_size",
            ),
            "spread": spread,
            "quote_timestamp": self.value_alias(
                obj,
                "quote_timestamp",
                "observed_at",
                "timestamp",
            ),
            "executable": self.value_alias(
                obj,
                "executable",
            ),
            "provider_reference": self._provider_reference(
                obj,
                "quote_id",
                "instrument_id",
                "symbol",
            ),
            "provider_reference_type": (
                "quote_id"
                if quote_id
                else "instrument_id"
                if instrument_id
                else "symbol"
                if symbol
                else None
            ),
        }


class OrderNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "orders"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        order_id = self.as_string_from(
            obj,
            "order_id",
            "orderId",
            "broker_order_id",
        )

        return {
            "order_id": order_id,
            "broker_order_id": self.as_string_from(
                obj,
                "broker_order_id",
                "order_id",
                "orderId",
            ),
            "client_order_id": self.as_string_from(
                obj,
                "client_order_id",
            ),
            "parent_order_id": self.as_string_from(
                obj,
                "parent_order_id",
            ),
            "account_id": self.as_string_from(
                obj,
                "account_id",
                "account",
                "acctNumber",
            ),
            "symbol": self.as_string_from(
                obj,
                "symbol",
            ),
            "side": (
                self.as_string_from(obj, "side")
                or self.as_string_from(obj, "action")
            ),
            "order_type": self.as_string_from(
                obj,
                "order_type",
                "orderType",
            ),
            "quantity": (
                self.as_float(obj, "quantity")
                if self.value(obj, "quantity") is not None
                else self.as_float(obj, "totalQuantity")
            ),
            "price": self.as_float(
                obj,
                "price",
            ),
            "limit_price": self.as_float(
                obj,
                "limit_price",
            ),
            "stop_price": (
                self.as_float(obj, "stop_price")
                if self.value(obj, "stop_price") is not None
                else self.as_float(obj, "auxPrice")
            ),
            "filled_quantity": self.as_float(
                obj,
                "filled_quantity",
            ),
            "remaining_quantity": self.as_float(
                obj,
                "remaining_quantity",
            ),
            "average_fill_price": self.as_float(
                obj,
                "average_fill_price",
            ),
            "status": self.as_string_from(
                obj,
                "status",
            ),
            "time_in_force": self.as_string_from(
                obj,
                "time_in_force",
                "tif",
            ),
            "routing_destination": self.as_string_from(
                obj,
                "routing_destination",
                "exchange",
            ),
            "currency": self.as_string_from(
                obj,
                "currency",
            ),
            "environment": self._environment(obj),
            "created_at": self.value_alias(
                obj,
                "created_at",
                "created",
                "timestamp",
            ),
            "updated_at": self.value_alias(
                obj,
                "updated_at",
                "modified_at",
            ),
            "provider_reference": (
                order_id
                or self.as_string_from(obj, "ticket_id")
            ),
            "provider_reference_type": (
                "order_id"
                if order_id
                else "ticket_id"
                if self.as_string_from(obj, "ticket_id")
                else None
            ),
        }




class ExecutionNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "executions"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        execution_id = self.as_string_from(
            obj,
            "execution_id",
            "broker_execution_id",
            "execId",
            "exec_id",
        )
        order_id = self.as_string_from(
            obj,
            "order_id",
            "orderId",
        )
        account_id = self.as_string_from(
            obj,
            "account_id",
            "acctNumber",
            "account",
        )

        return {
            "execution_id": execution_id,
            "broker_execution_id": (
                execution_id
                or self.as_string_from(obj, "broker_execution_id")
            ),
            "order_id": order_id,
            "account_id": account_id,
            "symbol": self.as_string_from(
                obj,
                "symbol",
            ),
            "side": self.as_string_from(
                obj,
                "side",
            ),
            "price": self.as_float(
                obj,
                "price",
            ),
            "quantity": (
                self.as_float(obj, "quantity")
                if self.value(obj, "quantity") is not None
                else self.as_float(obj, "shares")
            ),
            "shares": self.as_float(
                obj,
                "shares",
            ),
            "execution_time": self.value_alias(
                obj,
                "execution_time",
                "timestamp",
                "time",
            ),
            "exchange": self.as_string_from(
                obj,
                "exchange",
            ),
            "currency": self.as_string_from(
                obj,
                "currency",
            ),
            "environment": self._environment(obj),
            "provider_reference": (
                execution_id
                or order_id
            ),
            "provider_reference_type": (
                "execution_id"
                if execution_id
                else "order_id"
                if order_id
                else None
            ),
        }




class PositionNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "positions"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        position_id = self.as_string_from(
            obj,
            "position_id",
            "positionId",
        )
        account_id = self.as_string_from(
            obj,
            "account_id",
            "account",
            "acctNumber",
        )

        return {
            "position_id": position_id,
            "account_id": account_id,
            "symbol": self.as_string_from(
                obj,
                "symbol",
            ),
            "direction": (
                self.as_string_from(obj, "direction")
                or self.as_string_from(obj, "side")
            ),
            "position_status": self.as_string_from(
                obj,
                "position_status",
                "status",
            ),
            "quantity": self.as_float(
                obj,
                "quantity",
            ),
            "average_price": (
                self.as_float(obj, "average_price")
                if self.value(obj, "average_price") is not None
                else self.as_float(obj, "average_cost")
            ),
            "open_price": (
                self.as_float(obj, "open_price")
                if self.value(obj, "open_price") is not None
                else (
                    self.as_float(obj, "average_price")
                    if self.value(obj, "average_price") is not None
                    else self.as_float(obj, "average_cost")
                )
            ),
            "current_price": self.as_float(
                obj,
                "current_price",
            ),
            "market_value": self.as_float(
                obj,
                "market_value",
            ),
            "exposure": self.as_float(
                obj,
                "exposure",
            ),
            "unrealized_pnl": self.as_float(
                obj,
                "unrealized_pnl",
            ),
            "realized_pnl": self.as_float(
                obj,
                "realized_pnl",
            ),
            "margin_used": (
                self.as_float(obj, "margin_used")
                if self.value(obj, "margin_used") is not None
                else self.as_float(obj, "margin")
            ),
            "currency": self.as_string_from(
                obj,
                "currency",
            ),
            "environment": self._environment(obj),
            "observed_at": self.value_alias(
                obj,
                "observed_at",
                "timestamp",
            ),
            "opened_at": self.value_alias(
                obj,
                "opened_at",
                "timestamp",
            ),
            "modified_at": self.value(
                obj,
                "modified_at",
            ),
            "provider_reference": position_id,
            "provider_reference_type": (
                "position_id"
                if position_id
                else None
            ),
        }




class TradeNormalizer(
    DictionaryNormalizer,
):

    @property
    def evidence_type(
        self,
    ) -> str:
        return "trades"

    def build_dictionary(
        self,
        obj: Any,
    ) -> Dict[str, Any]:

        trade_id = self.as_string_from(
            obj,
            "trade_id",
            "broker_trade_id",
        )
        order_id = self.as_string_from(
            obj,
            "order_id",
            "orderId",
        )
        execution_id = self.as_string_from(
            obj,
            "execution_id",
            "execId",
            "exec_id",
        )

        return {
            "trade_id": trade_id,
            "broker_trade_id": self.as_string_from(
                obj,
                "broker_trade_id",
                "trade_id",
            ),
            "order_id": order_id,
            "execution_id": execution_id,
            "symbol": self.as_string_from(
                obj,
                "symbol",
            ),
            "side": self.as_string_from(
                obj,
                "side",
            ),
            "trade_status": self.as_string_from(
                obj,
                "trade_status",
                "status",
            ),
            "quantity": (
                self.as_float(obj, "quantity")
                if self.value(obj, "quantity") is not None
                else self.as_float(obj, "shares")
            ),
            "price": self.as_float(
                obj,
                "price",
            ),
            "entry_price": self.as_float(
                obj,
                "entry_price",
            ),
            "exit_price": self.as_float(
                obj,
                "exit_price",
            ),
            "average_entry_price": self.as_float(
                obj,
                "average_entry_price",
            ),
            "average_exit_price": self.as_float(
                obj,
                "average_exit_price",
            ),
            "commission": self.as_float(
                obj,
                "commission",
            ),
            "fees": self.as_float(
                obj,
                "fees",
            ),
            "gross_pnl": self.as_float(
                obj,
                "gross_pnl",
            ),
            "realized_pnl": self.as_float(
                obj,
                "realized_pnl",
            ),
            "net_pnl": self.as_float(
                obj,
                "net_pnl",
            ),
            "currency": self.as_string_from(
                obj,
                "currency",
            ),
            "environment": self._environment(obj),
            "trade_time": self.value_alias(
                obj,
                "trade_time",
                "timestamp",
            ),
            "opened_at": self.value(
                obj,
                "opened_at",
            ),
            "closed_at": self.value(
                obj,
                "closed_at",
            ),
            "provider_reference": (
                trade_id
                or order_id
                or execution_id
            ),
            "provider_reference_type": (
                "trade_id"
                if trade_id
                else "order_id"
                if order_id
                else "execution_id"
                if execution_id
                else None
            ),
        }




def register_default_normalizers(
    registry: GatewayNormalizerRegistry,
) -> GatewayNormalizerRegistry:

    registry.register(
        GatewayNormalizer()
    )

    registry.register(
        SessionNormalizer()
    )

    registry.register(
        AuthenticationNormalizer()
    )

    registry.register(
        EndpointNormalizer()
    )

    registry.register(
        ConnectionNormalizer()
    )

    registry.register(
        AccountNormalizer()
    )

    registry.register(
        BalanceNormalizer()
    )

    registry.register(
        EquityNormalizer()
    )

    registry.register(
        MarginNormalizer()
    )

    registry.register(
        InstrumentNormalizer()
    )

    registry.register(
        MarketDataNormalizer()
    )

    registry.register(
        QuoteNormalizer()
    )

    registry.register(
        OrderNormalizer()
    )

    registry.register(
        ExecutionNormalizer()
    )

    registry.register(
        PositionNormalizer()
    )

    registry.register(
        TradeNormalizer()
    )

    return registry


def create_normalization_manager(
) -> GatewayNormalizationManager:

    registry = GatewayNormalizerRegistry()

    register_default_normalizers(
        registry
    )

    return GatewayNormalizationManager(
        registry
    )


__all__ = [
    "NormalizationResult",
    "BaseNormalizer",
    "GatewayNormalizerRegistry",
    "GatewayNormalizationManager",
    "register_default_normalizers",
    "create_normalization_manager",
    "DictionaryNormalizer",
    "GatewayNormalizer",
    "SessionNormalizer",
    "AuthenticationNormalizer",
    "EndpointNormalizer",
    "ConnectionNormalizer",
    "AccountNormalizer",
    "BalanceNormalizer",
    "EquityNormalizer",
    "MarginNormalizer",
    "InstrumentNormalizer",
    "MarketDataNormalizer",
    "QuoteNormalizer",
    "OrderNormalizer",
    "ExecutionNormalizer",
    "PositionNormalizer",
    "TradeNormalizer",
]