"""
Trading Truth Layer (TTL)

Gateway Engine

Canonical Translators

Provider-independent translation framework.

Native provider objects are translated into canonical Gateway Engine
evidence before entering the remainder of Trading Truth Layer.
"""

from __future__ import annotations

from abc import ABC
from abc import abstractmethod
from datetime import datetime
from typing import Any
from typing import Dict
from typing import Optional
from typing import Type

from .exceptions import MissingTranslatorError
from .exceptions import TranslationError

from .models import (
    AccountEvidence,
    BalanceEvidence,
    EquityEvidence,
    MarginEvidence,
    AuthenticationEvidence,
    ConnectionEvidence,
    EndpointEvidence,
    Evidence,
    EvidenceIdentity,
    EvidenceMetadata,
    EvidenceProvenance,
    EvidenceSource,
    GatewayEvidence,
    GatewayEvidencePackage,
    GatewayType,
    InstrumentEvidence,
    MarketDataEvidence,
    OrderEvidence,
    PositionEvidence,
    ProviderType,
    QuoteEvidence,
    SessionEvidence,
    SynchronizationStatus,
    TradeEvidence,
    ExecutionEvidence,
)

from .normalizer import NormalizationResult


# ============================================================================
# Base Translator
# ============================================================================


class BaseTranslator(ABC):
    """
    Base class for every canonical translator.
    """

    evidence_type: Optional[Type[Evidence]] = None

    @abstractmethod
    def translate(
        self,
        native_object: Any,
        *,
        context: Optional[Dict[str, Any]] = None,
    ) -> Evidence:
        """
        Translate a provider-native object into a canonical
        Gateway Engine evidence object.
        """
        raise NotImplementedError


# ============================================================================
# Translator Registry
# ============================================================================


class TranslatorRegistry:
    """
    Registry of canonical translators.
    """

    def __init__(self) -> None:
        self._translators: Dict[
            Type[Evidence],
            BaseTranslator,
        ] = {}

    def register(
        self,
        translator: BaseTranslator,
    ) -> None:
        evidence_type = translator.evidence_type

        if evidence_type is None:
            raise TranslationError(
                "Translator does not define evidence_type."
            )

        self._translators[evidence_type] = translator

    def unregister(
        self,
        evidence_type: Type[Evidence],
    ) -> None:
        self._translators.pop(
            evidence_type,
            None,
        )

    def get(
        self,
        evidence_type: Type[Evidence],
    ) -> BaseTranslator:
        translator = self._translators.get(
            evidence_type
        )

        if translator is None:
            raise MissingTranslatorError(
                f"No translator registered for "
                f"{evidence_type.__name__}"
            )

        return translator

    def registered_types(self):
        return tuple(
            self._translators.keys()
        )

    def clear(self) -> None:
        self._translators.clear()


# ============================================================================
# Translation Manager
# ============================================================================


class GatewayTranslatorManager:
    """
    Coordinates canonical translation.
    """

    def __init__(
        self,
        registry: Optional[
            TranslatorRegistry
        ] = None,
    ) -> None:
        self.registry = (
            registry
            or TranslatorRegistry()
        )

    def register(
        self,
        translator: BaseTranslator,
    ) -> None:
        self.registry.register(
            translator
        )

    def translate(
        self,
        evidence_type: Type[Evidence],
        native_object: Any,
        *,
        context: Optional[Dict[str, Any]] = None,
    ) -> Evidence:
        translator = self.registry.get(
            evidence_type
        )

        return translator.translate(
            native_object,
            context=context,
        )


# ============================================================================
# Base Dictionary Translator
# ============================================================================


class DictionaryTranslator(BaseTranslator):
    """
    Default translator for dictionary-like native objects.

    Provider adapters are expected to normalize native SDK/API objects
    into dictionaries before invoking these translators.
    """

    evidence_type = None

    def build(
        self,
        native_object: dict,
        *,
        context: Optional[Dict[str, Any]] = None,
    ) -> Evidence:
        raise NotImplementedError

    def translate(
        self,
        native_object: Any,
        *,
        context: Optional[Dict[str, Any]] = None,
    ) -> Evidence:

        if native_object is None:
            raise TranslationError(
                "Cannot translate None.",
            )

        if isinstance(
            native_object,
            NormalizationResult,
        ):
            if not native_object.successful:
                raise TranslationError(
                    "; ".join(
                        native_object.errors,
                    )
                )

            native_object = native_object.data

        if not isinstance(
            native_object,
            dict,
        ):
            raise TranslationError(
                f"Expected dict but received "
                f"{type(native_object).__name__}"
            )

        return self.build(
            native_object,
            context=context,
        )


# ============================================================================
# Canonical Context Helpers
# ============================================================================


class CanonicalEvidenceTranslator(
    DictionaryTranslator,
):
    """
    Institutional translator.

    Creates a canonical evidence object and explicitly propagates Gateway
    synchronization context into EvidenceIdentity, EvidenceMetadata and
    EvidenceProvenance.

    Individual translators only define the evidence class.
    """

    evidence_type = None

    CONTEXT_KEYS = frozenset(
        {
            "provider_name",
            "provider_version",
            "gateway_type",
            "gateway_version",
            "synchronization_id",
            "workspace_id",
            "session_id",
            "account_id",
            "organization_id",
            "workspace_slug",
            "provider_account_key",
            "endpoint",
            "source",
            "synchronization_status",
            "synchronized_at",
            "captured_at",
            "connector_name",
            "connector_version",
            "translator_name",
            "translator_version",
            "native_identifier",
            "native_object_type",
            "raw_identifier",
            "checksum",
            "provenance_level",
            "confidence",
        }
    )

    def build(
        self,
        data: dict,
        *,
        context: Optional[Dict[str, Any]] = None,
    ) -> Evidence:
        if self.evidence_type is None:
            raise TranslationError(
                "Canonical translator does not define evidence_type."
            )

        evidence = self.evidence_type()

        self.populate(
            evidence,
            data,
        )

        self.populate_context(
            evidence,
            data,
            context=context,
        )

        return evidence

    def populate(
        self,
        evidence: Evidence,
        data: dict,
    ) -> None:
        """
        Populate only fields that explicitly exist on the canonical model.

        Canonical context fields are handled separately so provider fields
        cannot overwrite transport identity or synchronization metadata.
        """

        for key, value in data.items():
            if key in {
                "_provider_fields",
                "_gateway_context",
                "_identity",
                "_metadata",
                "_provenance",
            }:
                continue

            if (
                key in self.CONTEXT_KEYS
                and not hasattr(
                    evidence,
                    key,
                )
            ):
                continue

            if hasattr(
                evidence,
                key,
            ):
                setattr(
                    evidence,
                    key,
                    value,
                )

        provider_reference = data.get(
            "provider_reference"
        ) or data.get(
            "native_identifier"
        )
        provider_reference_type = data.get(
            "provider_reference_type"
        )

        if provider_reference is not None:
            evidence.metadata.metadata["provider_reference"] = str(
                provider_reference
            ).strip()
            evidence.metadata.metadata["native_identifier"] = str(
                provider_reference
            ).strip()
            if provider_reference_type is not None:
                evidence.metadata.metadata["provider_reference_type"] = str(
                    provider_reference_type
                ).strip()

        provider_fields = data.get(
            "_provider_fields"
        )

        if provider_fields:
            evidence.metadata.metadata.setdefault(
                "provider_fields",
                provider_fields,
            )

            evidence.provenance.notes = (
                "Additional provider observations were preserved "
                "in evidence metadata because they do not map to "
                "the canonical Gateway model."
            )

    @staticmethod
    def _read_nested(
        data: dict,
        key: str,
    ) -> dict:
        value = data.get(
            key
        )

        if isinstance(
            value,
            dict,
        ):
            return dict(
                value
            )

        return {}

    @classmethod
    def _read_context(
        cls,
        data: dict,
    ) -> dict:
        context = data.get(
            "_gateway_context"
        )

        if isinstance(
            context,
            dict,
        ):
            return dict(
                context
            )

        return {
            key: data.get(key)
            for key in cls.CONTEXT_KEYS
            if key in data
        }

    @staticmethod
    def _coerce_gateway_type(
        value: Any,
    ) -> GatewayType:
        if isinstance(
            value,
            GatewayType,
        ):
            return value

        if value is None:
            return GatewayType.UNKNOWN

        raw = getattr(
            value,
            "value",
            value,
        )

        try:
            return GatewayType(
                str(raw).strip().lower()
            )
        except ValueError:
            return GatewayType.UNKNOWN

    @staticmethod
    def _coerce_source(
        value: Any,
    ) -> EvidenceSource:
        if isinstance(
            value,
            EvidenceSource,
        ):
            return value

        if value is None:
            return EvidenceSource.UNKNOWN

        raw = getattr(
            value,
            "value",
            value,
        )

        try:
            return EvidenceSource(
                str(raw).strip().lower()
            )
        except ValueError:
            return EvidenceSource.UNKNOWN

    @staticmethod
    def _coerce_sync_status(
        value: Any,
    ) -> SynchronizationStatus:
        if isinstance(
            value,
            SynchronizationStatus,
        ):
            return value

        if value is None:
            return SynchronizationStatus.PENDING

        raw = getattr(
            value,
            "value",
            value,
        )

        try:
            return SynchronizationStatus(
                str(raw).strip().lower()
            )
        except ValueError:
            return SynchronizationStatus.PENDING

    @staticmethod
    def _existing_value(
        value: Any,
        fallback: Any,
    ) -> Any:
        return (
            value
            if value is not None
            else fallback
        )

    def populate_context(
        self,
        evidence: Evidence,
        data: dict,
        *,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Populate the canonical evidence context.

        Precedence:

            explicit nested context
                >
            _gateway_context
                >
            normalized top-level context fields
                >
            model defaults
        """

        context_data = dict(
            context or {}
        )

        normalized_context = self._read_context(
            data
        )

        context_data.update(
            normalized_context
        )

        context = context_data

        nested_identity = self._read_nested(
            data,
            "_identity",
        )

        nested_metadata = self._read_nested(
            data,
            "_metadata",
        )

        nested_provenance = self._read_nested(
            data,
            "_provenance",
        )

        identity_data = {
            **context,
            **nested_identity,
        }

        metadata_data = {
            **context,
            **nested_metadata,
        }

        provenance_data = {
            **context,
            **nested_provenance,
        }

        existing_identity = evidence.identity
        existing_metadata = evidence.metadata
        existing_provenance = evidence.provenance

        provider_name = (
            identity_data.get(
                "provider_name"
            )
            or getattr(
                existing_identity,
                "provider_name",
                "",
            )
        )

        workspace_id = (
            identity_data.get(
                "workspace_id"
            )
            if identity_data.get(
                "workspace_id"
            ) is not None
            else getattr(
                existing_identity,
                "workspace_id",
                None,
            )
        )

        gateway_type = self._coerce_gateway_type(
            self._existing_value(
                identity_data.get(
                    "gateway_type"
                ),
                getattr(
                    existing_identity,
                    "gateway_type",
                    GatewayType.UNKNOWN,
                ),
            )
        )

        provider_type = getattr(
            existing_identity,
            "provider_type",
            ProviderType.GATEWAY,
        )

        endpoint = self._existing_value(
            identity_data.get(
                "endpoint"
            ),
            getattr(
                existing_identity,
                "endpoint",
                None,
            ),
        )

        session_id = self._existing_value(
            identity_data.get(
                "session_id"
            ),
            getattr(
                existing_identity,
                "session_id",
                None,
            ),
        )

        account_id = self._existing_value(
            identity_data.get(
                "account_id"
            ),
            getattr(
                existing_identity,
                "account_id",
                None,
            ),
        )

        gateway_version = (
            identity_data.get(
                "gateway_version"
            )
            or identity_data.get(
                "provider_version"
            )
            or getattr(
                existing_identity,
                "gateway_version",
                None,
            )
        )

        evidence.identity = EvidenceIdentity(
            evidence_id=existing_identity.evidence_id,
            workspace_id=workspace_id,
            provider_name=str(
                provider_name or ""
            ),
            provider_type=provider_type,
            gateway_type=gateway_type,
            gateway_version=gateway_version,
            endpoint=endpoint,
            session_id=session_id,
            account_id=account_id,
            organization_id=(
                identity_data.get(
                    "organization_id"
                )
                if identity_data.get(
                    "organization_id"
                ) is not None
                else getattr(
                    existing_identity,
                    "organization_id",
                    None,
                )
            ),
            workspace_slug=(
                identity_data.get(
                    "workspace_slug"
                )
                if identity_data.get(
                    "workspace_slug"
                ) is not None
                else getattr(
                    existing_identity,
                    "workspace_slug",
                    None,
                )
            ),
            provider_account_key=(
                identity_data.get(
                    "provider_account_key"
                )
                if identity_data.get(
                    "provider_account_key"
                ) is not None
                else getattr(
                    existing_identity,
                    "provider_account_key",
                    None,
                )
            ),
        )

        synchronization_id = self._existing_value(
            metadata_data.get(
                "synchronization_id"
            ),
            getattr(
                existing_metadata,
                "synchronization_id",
                None,
            ),
        )

        synchronized_at = self._existing_value(
            metadata_data.get(
                "synchronized_at"
            ),
            getattr(
                existing_metadata,
                "synchronized_at",
                None,
            ),
        )

        captured_at = (
            metadata_data.get(
                "captured_at"
            )
            or getattr(
                existing_metadata,
                "captured_at",
                None,
            )
            or datetime.utcnow()
        )

        source = self._coerce_source(
            metadata_data.get(
                "source"
            )
            or getattr(
                existing_metadata,
                "source",
                EvidenceSource.API,
            )
        )

        metadata = dict(
            getattr(
                existing_metadata,
                "metadata",
                {},
            )
            or {}
        )

        for key in (
            "provider_name",
            "provider_version",
            "gateway_type",
            "gateway_version",
            "synchronization_id",
            "workspace_id",
        ):
            value = context.get(
                key
            )

            if value is None:
                continue

            metadata.setdefault(
                key,
                getattr(
                    value,
                    "value",
                    value,
                ),
            )

        evidence.metadata = EvidenceMetadata(
            synchronization_id=synchronization_id,
            synchronization_status=(
                self._coerce_sync_status(
                    metadata_data.get(
                        "synchronization_status"
                    )
                    or getattr(
                        existing_metadata,
                        "synchronization_status",
                        SynchronizationStatus.PENDING,
                    )
                )
            ),
            synchronized_at=synchronized_at,
            captured_at=captured_at,
            evidence_version=(
                getattr(
                    existing_metadata,
                    "evidence_version",
                    "1.0",
                )
                or "1.0"
            ),
            source=source,
            metadata=metadata,
        )

        provenance_level = (
            provenance_data.get(
                "provenance_level"
            )
        )

        if provenance_level is None:
            provenance_level = getattr(
                existing_provenance,
                "provenance_level",
                None,
            )

        connector_name = provenance_data.get(
            "connector_name"
        )

        connector_version = provenance_data.get(
            "connector_version"
        )

        translator_name = (
            provenance_data.get(
                "translator_name"
            )
            or getattr(
                existing_provenance,
                "translator_name",
                None,
            )
            or self.__class__.__name__
        )

        translator_version = provenance_data.get(
            "translator_version"
        )

        native_identifier = provenance_data.get(
            "native_identifier"
        )

        native_object_type = provenance_data.get(
            "native_object_type"
        )

        raw_identifier = provenance_data.get(
            "raw_identifier"
        )

        checksum = provenance_data.get(
            "checksum"
        )

        confidence = provenance_data.get(
            "confidence"
        )

        if confidence is None:
            confidence = getattr(
                existing_provenance,
                "confidence",
                1.0,
            )

        try:
            confidence = float(
                confidence
            )
        except (
            TypeError,
            ValueError,
        ):
            confidence = 1.0

        notes = getattr(
            existing_provenance,
            "notes",
            None,
        )

        evidence.provenance = EvidenceProvenance(
            provenance_level=provenance_level,
            connector_name=connector_name,
            connector_version=connector_version,
            translator_name=translator_name,
            translator_version=translator_version,
            native_identifier=native_identifier,
            native_object_type=native_object_type,
            raw_identifier=raw_identifier,
            checksum=checksum,
            confidence=confidence,
            notes=notes,
        )


# ============================================================================
# Infrastructure Translators
# ============================================================================


class GatewayEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = GatewayEvidence


class SessionEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = SessionEvidence


class AuthenticationEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = AuthenticationEvidence

    def populate(
        self,
        evidence: Evidence,
        data: dict,
    ) -> None:
        """
        Preserve the provider-native authentication identity at the canonical
        Gateway Evidence boundary.

        The IBKR adapter supplies authentication_id directly, while some
        normalized/provider payloads may carry the same identity as
        provider_reference or native_identifier. Resolve all of those
        provider-supplied forms without changing the behavior of any other
        evidence translator.
        """

        authentication_id = (
            data.get("authentication_id")
            or data.get("provider_reference")
            or data.get("native_identifier")
        )

        # Also tolerate an explicitly nested provider identity without
        # inventing an identifier.
        if authentication_id is None:
            provider_identity = data.get("_identity")
            if isinstance(provider_identity, dict):
                authentication_id = (
                    provider_identity.get("authentication_id")
                    or provider_identity.get("provider_reference")
                    or provider_identity.get("native_identifier")
                )

        super().populate(
            evidence,
            data,
        )

        if authentication_id is not None:
            evidence.authentication_id = str(
                authentication_id
            ).strip() or None

            # Preserve the same native identity in metadata for downstream
            # registry/provenance consumers. This is additive and does not
            # replace the canonical authentication_id field.
            evidence.metadata.metadata.setdefault(
                "provider_reference",
                evidence.authentication_id,
            )
            evidence.metadata.metadata.setdefault(
                "native_identifier",
                evidence.authentication_id,
            )


class EndpointEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = EndpointEvidence


class ConnectionEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = ConnectionEvidence


class AccountEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = AccountEvidence


# ============================================================================
# Financial Translators
# ============================================================================


class BalanceEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = BalanceEvidence

    def populate(self, evidence: Evidence, data: dict) -> None:
        normalized = dict(data)
        normalized.setdefault(
            "balance",
            normalized.get("current_balance")
            or normalized.get("cash_balance"),
        )
        normalized.setdefault(
            "equity",
            normalized.get("current_equity")
            or normalized.get("account_value"),
        )
        normalized.setdefault(
            "floating_profit",
            normalized.get("unrealized_profit")
            or normalized.get("unrealized_pnl"),
        )
        normalized.setdefault(
            "unrealized_profit",
            normalized.get("unrealized_pnl"),
        )
        normalized.setdefault(
            "realized_profit",
            normalized.get("realized_pnl"),
        )
        super().populate(evidence, normalized)


class EquityEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = EquityEvidence

    def populate(self, evidence: Evidence, data: dict) -> None:
        normalized = dict(data)
        normalized.setdefault(
            "current_equity",
            normalized.get("equity")
            or normalized.get("account_value"),
        )
        normalized.setdefault(
            "current_balance",
            normalized.get("balance")
            or normalized.get("cash_balance"),
        )
        normalized.setdefault(
            "floating_profit",
            normalized.get("unrealized_profit")
            or normalized.get("unrealized_pnl"),
        )
        normalized.setdefault(
            "unrealized_profit",
            normalized.get("unrealized_pnl"),
        )
        normalized.setdefault(
            "realized_profit",
            normalized.get("realized_pnl"),
        )
        # Some canonical models inherit balance/equity fields from
        # FinancialEvidence. Keep those synchronized with the provider's
        # explicit current_* values.
        normalized.setdefault(
            "equity",
            normalized.get("current_equity"),
        )
        normalized.setdefault(
            "balance",
            normalized.get("current_balance"),
        )
        super().populate(evidence, normalized)


class MarginEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = MarginEvidence

    def populate(self, evidence: Evidence, data: dict) -> None:
        normalized = dict(data)
        normalized.setdefault(
            "margin_used",
            normalized.get("used_margin")
            or normalized.get("margin"),
        )
        normalized.setdefault(
            "free_margin",
            normalized.get("available_margin")
            or normalized.get("available_funds"),
        )
        super().populate(evidence, normalized)


# ============================================================================
# Market Translators
# ============================================================================


class InstrumentEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = InstrumentEvidence


class MarketDataEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = MarketDataEvidence


class QuoteEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = QuoteEvidence


class OrderEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = OrderEvidence


class ExecutionEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = ExecutionEvidence


class PositionEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = PositionEvidence

    def populate(self, evidence: Evidence, data: dict) -> None:
        normalized = dict(data)
        normalized.setdefault(
            "position_status",
            normalized.get("status"),
        )
        normalized.setdefault(
            "open_price",
            normalized.get("average_price")
            or normalized.get("price_open")
            or normalized.get("entry_price"),
        )
        normalized.setdefault(
            "current_price",
            normalized.get("price_current")
            or normalized.get("last_price"),
        )
        normalized.setdefault(
            "unrealized_pnl",
            normalized.get("unrealized_profit")
            or normalized.get("floating_profit")
            or normalized.get("profit"),
        )
        normalized.setdefault(
            "realized_pnl",
            normalized.get("realized_profit"),
        )
        normalized.setdefault(
            "exposure",
            normalized.get("market_value"),
        )
        normalized.setdefault(
            "modified_at",
            normalized.get("updated_at")
            or normalized.get("observed_at"),
        )
        super().populate(evidence, normalized)


class TradeEvidenceTranslator(
    CanonicalEvidenceTranslator,
):
    evidence_type = TradeEvidence


# ============================================================================
# Default Translator Registration
# ============================================================================


def register_default_translators(
    registry: TranslatorRegistry,
) -> TranslatorRegistry:
    """
    Register every canonical Gateway translator.

    This function should be called once during engine startup.
    """

    registry.register(
        GatewayEvidenceTranslator()
    )

    registry.register(
        SessionEvidenceTranslator()
    )

    registry.register(
        AuthenticationEvidenceTranslator()
    )

    registry.register(
        EndpointEvidenceTranslator()
    )

    registry.register(
        ConnectionEvidenceTranslator()
    )

    registry.register(
        AccountEvidenceTranslator()
    )

    registry.register(
        BalanceEvidenceTranslator()
    )

    registry.register(
        EquityEvidenceTranslator()
    )

    registry.register(
        MarginEvidenceTranslator()
    )

    registry.register(
        InstrumentEvidenceTranslator()
    )

    registry.register(
        MarketDataEvidenceTranslator()
    )

    registry.register(
        QuoteEvidenceTranslator()
    )

    registry.register(
        OrderEvidenceTranslator()
    )

    registry.register(
        ExecutionEvidenceTranslator()
    )

    registry.register(
        PositionEvidenceTranslator()
    )

    registry.register(
        TradeEvidenceTranslator()
    )

    return registry


# ============================================================================
# Package Translator
# ============================================================================


class GatewayEvidencePackageTranslator:
    """
    Constructs a canonical GatewayEvidencePackage from already-translated
    evidence objects.

    This class deliberately performs orchestration only.
    Individual evidence translation is delegated to the registered
    translators.
    """

    def build_package(
        self,
        *,
        gateway=None,
        session=None,
        authentication=None,
        endpoint=None,
        connection=None,
        account=None,
        balances=None,
        equities=None,
        margins=None,
        instruments=None,
        market_data=None,
        quotes=None,
        orders=None,
        executions=None,
        positions=None,
        trades=None,
        summary=None,
        metadata=None,
    ) -> GatewayEvidencePackage:

        if summary is None:
            raise TranslationError(
                "GatewayEvidencePackage requires a synchronization summary."
            )

        return GatewayEvidencePackage(
            summary=summary,
            gateway=gateway,
            session=session,
            authentication=authentication,
            endpoint=endpoint,
            connection=connection,
            account=account,
            balances=balances or [],
            equities=equities or [],
            margins=margins or [],
            instruments=instruments or [],
            market_data=market_data or [],
            quotes=quotes or [],
            orders=orders or [],
            executions=executions or [],
            positions=positions or [],
            trades=trades or [],
            metadata=metadata or {},
        )


# ============================================================================
# Factory
# ============================================================================


def create_translation_manager(
) -> GatewayTranslatorManager:
    """
    Create a fully configured translation manager.
    """

    registry = TranslatorRegistry()

    register_default_translators(
        registry
    )

    return GatewayTranslatorManager(
        registry
    )


# ============================================================================
# Public Exports
# ============================================================================


__all__ = [
    "BaseTranslator",
    "DictionaryTranslator",
    "CanonicalEvidenceTranslator",
    "TranslatorRegistry",
    "GatewayTranslatorManager",
    "create_translation_manager",
    "register_default_translators",
    "GatewayEvidencePackageTranslator",
    "GatewayEvidenceTranslator",
    "SessionEvidenceTranslator",
    "AuthenticationEvidenceTranslator",
    "EndpointEvidenceTranslator",
    "ConnectionEvidenceTranslator",
    "AccountEvidenceTranslator",
    "BalanceEvidenceTranslator",
    "EquityEvidenceTranslator",
    "MarginEvidenceTranslator",
    "InstrumentEvidenceTranslator",
    "MarketDataEvidenceTranslator",
    "QuoteEvidenceTranslator",
    "OrderEvidenceTranslator",
    "ExecutionEvidenceTranslator",
    "PositionEvidenceTranslator",
    "TradeEvidenceTranslator",
]
