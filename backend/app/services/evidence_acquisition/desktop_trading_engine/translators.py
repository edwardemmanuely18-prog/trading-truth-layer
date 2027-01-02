"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

Canonical Translation Layer
"""

from __future__ import annotations

from abc import ABC
from abc import abstractmethod
from datetime import datetime, timezone
import hashlib
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional

from .exceptions import TranslationError
from .models import DesktopEvidencePackage
from .models import Evidence
from .models import (
    AccountEvidence,
    AccountState,
    BrokerEvidence,
    ConnectionStatus,
    PlatformType,
    ServerEvidence,
    TerminalEvidence,
    UserEvidence,
    BalanceEvidence,
    MarginEvidence,
    EquityEvidence,
    BuyingPowerEvidence,
    SymbolEvidence,
    PriceEvidence,
    OrderEvidence,
    ExecutionEvidence,
    DealEvidence,
    TradeEvidence,
    PositionEvidence,
    HistoryEvidence,
    ActivityEvidence,
)


# ============================================================================
# Base Translator
# ============================================================================


class BaseTranslator(ABC):
    """
    Abstract translator for converting native provider
    objects into canonical UEA evidence.

    Every provider translator should inherit from this class.
    """

    provider_name: str = "unknown"

    provider_version: str = "unknown"

    @abstractmethod
    def translate(
        self,
        source: Any,
    ) -> DesktopEvidencePackage:
        """
        Translate a provider payload into a
        DesktopEvidencePackage.
        """
        raise NotImplementedError

    def translate_collection(
        self,
        collection: Iterable[Any],
    ) -> List[Evidence]:
        """
        Translate a collection of provider objects.
        """

        translated: List[Evidence] = []

        for item in collection:
            translated.append(
                self.translate_item(item)
            )

        return translated

    @abstractmethod
    def translate_item(
        self,
        item: Any,
    ) -> Evidence:
        """
        Translate a single provider object.
        """
        raise NotImplementedError


# ============================================================================
# Translation Helpers
# ============================================================================


class TranslationContext:
    """
    Shared translation context.

    Carries provider metadata and arbitrary state across a
    translation cycle.
    """

    def __init__(
        self,
        *,
        provider: str,
        version: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.provider = provider

        self.version = version

        self.metadata: Dict[str, Any] = metadata or {}


class TranslationHelper:
    """
    Common helper utilities for translators.

    These helpers intentionally remain provider-neutral.
    """

    @staticmethod
    def require(
        value: Any,
        field_name: str,
    ) -> Any:
        """
        Ensure a required value exists.
        """

        if value is None:
            raise TranslationError(
                f"Missing required field: {field_name}"
            )

        return value

    @staticmethod
    def optional(
        value: Any,
        default: Any = None,
    ) -> Any:
        """
        Return a default value when the source value is None.
        """

        return default if value is None else value

    @staticmethod
    def as_string(
        value: Any,
    ) -> Optional[str]:
        """
        Convert a value to a string.
        """

        if value is None:
            return None

        return str(value)

    @staticmethod
    def as_identifier(
        value: Any,
    ) -> Optional[str]:
        """
        Normalize broker/provider identifiers.

        Empty values and numeric/string zero sentinels are treated
        as absent identifiers. Genuine identifier values are preserved.
        """

        if value is None:
            return None

        if isinstance(value, str):
            normalized = value.strip()

            if not normalized or normalized == "0":
                return None

            return normalized

        if isinstance(value, (int, float)):
            if value == 0:
                return None

            return str(value)

        normalized = str(value).strip()

        if not normalized or normalized == "0":
            return None

        return normalized

    @staticmethod
    def as_float(
        value: Any,
    ) -> Optional[float]:
        """
        Convert a value to a float.
        """

        if value is None:
            return None

        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            raise TranslationError(
                f"Unable to convert '{value}' to float."
            ) from exc

    @staticmethod
    def as_int(
        value: Any,
    ) -> Optional[int]:
        """
        Convert a value to an integer.
        """

        if value is None:
            return None

        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise TranslationError(
                f"Unable to convert '{value}' to int."
            ) from exc

    @classmethod
    def as_datetime(
        cls,
        source: Any,
        attribute: str,
        default: Any = None,
    ) -> Any:
        """
        Return a canonical datetime value from the acquisition contract.

        Provider-specific adapters are responsible for normalizing native
        timestamp representations before the shared translation layer.
        """

        value = cls.get(
            source,
            attribute,
            default,
        )

        return value

    @staticmethod
    def as_bool(
        value: Any,
    ) -> Optional[bool]:
        """
        Convert a value to a boolean.
        """

        if value is None:
            return None

        if isinstance(value, bool):
            return value

        if isinstance(value, (int, float)):
            return bool(value)

        if isinstance(value, str):
            value = value.strip().lower()

            if value in {"true", "1", "yes", "y"}:
                return True

            if value in {"false", "0", "no", "n"}:
                return False

        raise TranslationError(
            f"Unable to convert '{value}' to bool."
        )


    @staticmethod
    def as_dict(
        value: Any,
    ) -> Dict[str, Any]:
        """
        Convert a mapping-like object into a dictionary.
        """

        if value is None:
            return {}

        if isinstance(value, dict):
            return value

        raise TranslationError(
            "Expected a dictionary-compatible object."
        )


# ============================================================================
# Translation Accessor
# ============================================================================


class TranslationAccessor:
    """
    Provider-neutral object accessor.

    This class hides differences between SDK objects,
    dataclasses, dictionaries and future provider-native
    objects.

    DesktopTranslator should never access provider
    objects directly.
    """

    @staticmethod
    def get(
        source: Any,
        attribute: str,
        default: Any = None,
    ) -> Any:

        if source is None:
            return default

        if isinstance(source, dict):
            return source.get(attribute, default)

        return getattr(
            source,
            attribute,
            default,
        )

    @classmethod
    def as_string(
        cls,
        source: Any,
        attribute: str,
        default: str | None = None,
    ) -> str | None:

        value = cls.get(
            source,
            attribute,
            default,
        )

        return TranslationHelper.as_string(value)

    @classmethod
    def as_identifier(
        cls,
        source: Any,
        attribute: str,
        default: str | None = None,
    ) -> str | None:

        value = cls.get(
            source,
            attribute,
            default,
        )

        return TranslationHelper.as_identifier(value)

    @classmethod
    def as_float(
        cls,
        source: Any,
        attribute: str,
        default: float | None = None,
    ) -> float | None:

        value = cls.get(
            source,
            attribute,
            default,
        )

        return TranslationHelper.as_float(value)

    @classmethod
    def as_int(
        cls,
        source: Any,
        attribute: str,
        default: int | None = None,
    ) -> int | None:

        value = cls.get(
            source,
            attribute,
            default,
        )

        return TranslationHelper.as_int(value)

    @classmethod
    def as_datetime(
        cls,
        source: Any,
        attribute: str,
        default: Any = None,
    ) -> Any:
        """
        Return a canonical datetime value from the acquisition contract.

        Provider-specific adapters are responsible for normalizing native
        timestamp representations before the shared translation layer.
        """

        value = cls.get(
            source,
            attribute,
            default,
        )

        return value

    @classmethod
    def as_bool(
        cls,
        source: Any,
        attribute: str,
        default: bool | None = None,
    ) -> bool | None:

        value = cls.get(
            source,
            attribute,
            default,
        )

        return TranslationHelper.as_bool(value)


# ============================================================================
# Translation Pipeline
# ============================================================================


class TranslationPipeline:
    """
    Canonical translation pipeline.

    Coordinates translation without containing any
    provider-specific mapping logic.
    """

    def __init__(
        self,
        translator: BaseTranslator,
    ) -> None:
        self.translator = translator

    def run(
        self,
        source: Any,
    ) -> DesktopEvidencePackage:
        """
        Execute a complete translation cycle.
        """

        package = self.translator.translate(source)

        if not isinstance(package, DesktopEvidencePackage):
            raise TranslationError(
                "Translator did not return a DesktopEvidencePackage."
            )

        return package

    def run_many(
        self,
        sources: Iterable[Any],
    ) -> List[DesktopEvidencePackage]:
        """
        Translate multiple provider payloads.
        """

        packages: List[DesktopEvidencePackage] = []

        for source in sources:
            packages.append(
                self.run(source)
            )

        return packages


# ============================================================================
# Translation Registry
# ============================================================================


class TranslatorRegistry:
    """
    Registry of available translators.

    Provider implementations register themselves here so
    higher layers remain provider-independent.
    """

    def __init__(self) -> None:
        self._translators: Dict[str, BaseTranslator] = {}

    def register(
        self,
        translator: BaseTranslator,
    ) -> None:
        provider = translator.provider_name.lower()

        if provider in self._translators:
            raise TranslationError(
                f"Translator already registered for provider '{provider}'."
            )

        self._translators[provider] = translator

    def get(
        self,
        provider: str,
    ) -> BaseTranslator:
        provider = provider.lower()

        try:
            return self._translators[provider]
        except KeyError as exc:
            raise TranslationError(
                f"No translator registered for provider '{provider}'."
            ) from exc

    def registered_providers(self) -> List[str]:
        """
        Return registered provider names.
        """

        return sorted(self._translators.keys())


# ============================================================================
# Desktop Translator
# ============================================================================


class DesktopTranslator(BaseTranslator):
    """
    Canonical Desktop Trading Engine translator.

    Converts the canonical desktop acquisition contract into a
    DesktopEvidencePackage.

    The translator is completely provider-independent.

    Every desktop adapter must emit the canonical acquisition
    contract expected by this translator.
    """

    provider_name = "desktop"

    provider_version = "1.0"

    @staticmethod
    def _resolve_platform(
        *,
        provider_name: str | None,
        terminal: dict[str, Any],
    ) -> PlatformType:
        """
        Resolve the canonical desktop platform from the normalized
        acquisition contract.

        Provider-specific acquisition remains outside the translator.
        This method only interprets canonical connector/platform identity.
        """

        values = [
            provider_name or "",
            terminal.get("terminal_name") or "",
            terminal.get("platform_build") or "",
        ]

        normalized = " ".join(
            str(value).strip().lower()
            for value in values
            if value
        )

        if (
            "metatrader 5" in normalized
            or "meta trader 5" in normalized
            or "mt5" in normalized
        ):
            return PlatformType.MT5

        if (
            "metatrader 4" in normalized
            or "meta trader 4" in normalized
            or "mt4" in normalized
        ):
            return PlatformType.MT4

        if "ctrader" in normalized or "c trader" in normalized:
            return PlatformType.CTRADER

        if "ninjatrader" in normalized:
            return PlatformType.NINJATRADER

        if "tradestation" in normalized:
            return PlatformType.TRADESTATION

        if "sierra chart" in normalized:
            return PlatformType.SIERRA_CHART

        if "multicharts" in normalized:
            return PlatformType.MULTICHARTS

        if "quantower" in normalized:
            return PlatformType.QUANTOWER

        if "cqg" in normalized:
            return PlatformType.CQG

        if "dxtrade" in normalized:
            return PlatformType.DXTRADE

        if "matchtrader" in normalized:
            return PlatformType.MATCHTRADER

        if "motivewave" in normalized:
            return PlatformType.MOTIVEWAVE

        return PlatformType.UNKNOWN

    def _apply_identity_context(
        self,
        package: DesktopEvidencePackage,
        payload: Dict[str, Any],
    ) -> None:
        """
        Populate the canonical EvidenceIdentity for every evidence
        object produced during this translation cycle.

        Identity is derived from the canonical desktop acquisition
        contract and applied once at the package boundary.

        This does not create synchronization IDs. Synchronization
        identity is owned by DesktopEvidencePackage.
        """

        account = TranslationHelper.as_dict(
            payload.get("account"),
        )

        terminal = TranslationHelper.as_dict(
            payload.get("terminal"),
        )

        provider_name = (
            TranslationAccessor.as_string(
                payload,
                "connector_name",
            )
            or self.provider_name
        )

        provider_version = (
            TranslationAccessor.as_string(
                payload,
                "connector_version",
            )
            or self.provider_version
        )

        account_id = TranslationAccessor.as_string(
            account,
            "broker_account_id",
        )

        account_number = (
            TranslationAccessor.as_string(
                account,
                "broker_account_id",
            )
            or account_id
        )

        server = TranslationHelper.as_dict(
            payload.get("server"),
        )

        server_name = TranslationAccessor.as_string(
            server,
            "server_name",
        )

        platform_name = self._resolve_platform(
            provider_name=provider_name,
            terminal=terminal,
        )

        account_state = AccountState.UNKNOWN

        explicit_account_state = TranslationAccessor.as_string(
            account,
            "account_state",
        )

        if explicit_account_state:
            normalized_state = (
                explicit_account_state.strip().lower()
            )

            if normalized_state in {
                "live",
                "real",
                "production",
            }:
                account_state = AccountState.LIVE

            elif normalized_state in {
                "demo",
                "paper",
                "simulation",
            }:
                account_state = AccountState.DEMO

        else:
            trade_mode = TranslationAccessor.as_int(
                account,
                "account_type",
            )

            if trade_mode == 2:
                account_state = AccountState.LIVE

            elif trade_mode in {0, 1}:
                account_state = AccountState.DEMO

        # --------------------------------------------------------------
        # Provider connection-context fallback
        #
        # MotiveWave does not currently expose a native account-state
        # value through the acquisition surface. Therefore, when the
        # native account does not provide an explicit state, use the
        # canonical TTL connection environment supplied by the adapter.
        #
        # This is derived connection context, not fabricated native
        # account evidence.
        # --------------------------------------------------------------

        if account_state == AccountState.UNKNOWN:
            connection_context = TranslationHelper.as_dict(
                payload.get("connection_context"),
            )

            environment_value = connection_context.get("environment")

            # Provider connections may expose the environment as an Enum
            # (for example ConnectionEnvironment.DEMO). Prefer the Enum
            # semantic value before falling back to string conversion.
            if environment_value is not None and hasattr(
                environment_value,
                "value",
            ):
                environment_value = environment_value.value

            connection_environment = (
                str(environment_value or "")
                .strip()
                .lower()
            )

            if connection_environment in {
                "production",
                "prod",
                "live",
            }:
                account_state = AccountState.LIVE

            elif connection_environment in {
                "development",
                "dev",
                "demo",
                "sandbox",
                "paper",
            }:
                account_state = AccountState.DEMO

        for evidence in package.iter_evidence():

            evidence.identity.provider_name = provider_name

            evidence.identity.platform_name = platform_name

            evidence.identity.platform_version = provider_version

            evidence.identity.account_id = account_id

            evidence.identity.account_number = account_number

            evidence.identity.account_state = account_state

            evidence.identity.server_name = server_name

    def translate(
        self,
        source: Any,
    ) -> DesktopEvidencePackage:
        """
        Translate the canonical desktop acquisition contract
        into a DesktopEvidencePackage.
        """

        payload = TranslationHelper.as_dict(source)

        # The connector has just returned this provider snapshot. Capture its
        # observation time here when the source has not supplied its own
        # timestamp. This is separate from synchronization/registration time.
        acquisition_observed_at = datetime.now(timezone.utc)
        for snapshot_key in ("user", "account"):
            snapshot = payload.get(snapshot_key)
            if isinstance(snapshot, dict) and snapshot:
                explicit_observed_at = self._first_datetime_value(
                    snapshot, "observed_at", "source_observed_at", "snapshot_time"
                )
                if explicit_observed_at is None:
                    payload[snapshot_key] = {
                        **snapshot,
                        "observed_at": acquisition_observed_at,
                        "source_observation_basis": "CONNECTOR_ACQUISITION_RESULT_CAPTURE",
                    }
                else:
                    payload[snapshot_key] = {
                        **snapshot,
                        "observed_at": explicit_observed_at,
                        "source_observation_basis": (
                            snapshot.get("source_observation_basis")
                            or "PROVIDER_SUPPLIED_OBSERVATION_TIME"
                        ),
                    }

        package = DesktopEvidencePackage()

        package.connector_name = TranslationHelper.as_string(
            payload.get("connector_name")
        )

        package.connector_version = TranslationHelper.as_string(
            payload.get("connector_version")
        )

        package.terminal = self._translate_terminal(
            payload.get("terminal")
        )

        package.user = self._translate_user(
            payload.get("user")
        )

        package.broker = self._translate_broker(
            payload.get("broker")
        )

        package.server = self._translate_server(
            payload.get("server")
        )

        financial = TranslationHelper.as_dict(
            payload.get("financial"),
        )

        connection_context = TranslationHelper.as_dict(
            payload.get("connection_context"),
        )

        connection_environment = (
            TranslationAccessor.as_string(
                connection_context,
                "environment",
            )
        )

        package.account = self._translate_account(
            payload.get("account"),
            connection_environment=connection_environment,
            financial_currency=TranslationAccessor.as_string(
                financial,
                "currency",
            ),
        )

        package.balance = self._translate_balance(
            financial,
        )

        package.margin = self._translate_margin(
            financial,
        )

        package.equity = self._translate_equity(
            financial,
        )

        package.buying_power = self._translate_buying_power(
            financial,
        )

        package.symbols = self._translate_symbols(
            payload.get("symbols", [])
        )

        package.prices = self._translate_prices(
            payload.get("prices", [])
        )

        package.orders = self._translate_orders(
            payload.get("orders", [])
        )

        package.executions = self._translate_executions(
            payload.get("executions", [])
        )

        package.deals = self._translate_deals(
            payload.get("deals", [])
        )

        native_trade_values = payload.get("trades", [])
        package.trades = self._translate_trades(
            native_trade_values
        )

        # A provider may expose orders/executions/deals but no native
        # completed-trade collection. In that case, derive completed
        # TradeEvidence from the already-normalized execution/deal lifecycle.
        # Native trades remain authoritative and are never duplicated.
        derived_trades = self._reconstruct_missing_trades(
            executions=payload.get("executions", []),
            orders=payload.get("orders", []),
            deals=payload.get("deals", []),
            native_trades=package.trades,
            symbols=package.symbols,
        )
        if derived_trades:
            package.trades.extend(derived_trades)

        package.positions = self._translate_positions(
            payload.get("positions", [])
        )

        package.history = self._translate_history(
            payload.get("history")
        )

        package.activities = self._translate_activities(
            payload.get("activity", [])
        )

        # --------------------------------------------------------------
        # Canonical Evidence Identity
        # --------------------------------------------------------------

        self._apply_identity_context(
            package,
            payload,
        )

        return package

    def translate_item(
        self,
        item: Any,
    ) -> Evidence:
        """
        Item translation is handled by the dedicated
        DesktopEvidence builders.
        """

        raise NotImplementedError(
            "DesktopTranslator.translate_item() is not used."
        )

    # ------------------------------------------------------------------
    # Infrastructure
    # ------------------------------------------------------------------

    def _translate_terminal(
        self,
        terminal: Any,
    ) -> TerminalEvidence | None:
        """
        Translate canonical terminal information.

        This translator is provider-independent.

        Every desktop adapter is responsible for exposing a
        canonical terminal object before translation.
        """

        if terminal is None:
            return None

        return TerminalEvidence(

            terminal_id=TranslationAccessor.as_string(
                terminal,
                "terminal_id",
            ),

            terminal_name=(
                TranslationAccessor.as_string(
                    terminal,
                    "terminal_name",
                )
                or
                ""
            ),

            platform_build=TranslationAccessor.as_string(
                terminal,
                "platform_build",
            ),

            executable_path=TranslationAccessor.as_string(
                terminal,
                "executable_path",
            ),

            installation_directory=TranslationAccessor.as_string(
                terminal,
                "installation_directory",
            ),

            operating_system=None,

            architecture=None,

            language=TranslationAccessor.as_string(
                terminal,
                "language",
            ),

            timezone=None,

            connection_status=(
                ConnectionStatus.CONNECTED
                if TranslationAccessor.as_bool(
                    terminal,
                    "connected",
                    False,
                )
                else ConnectionStatus.DISCONNECTED
            ),

            connected_at=None,

            disconnected_at=None,

            last_heartbeat=None,

            last_synchronization=None,

            session_id=None,

            session_active=TranslationAccessor.as_bool(
                terminal,
                "session_active",
                False,
            ),
        )


    def _translate_user(
        self,
        user: dict | None,
    ) -> UserEvidence | None:
        """
        Translate an explicitly acquired normalized USER object.

        USER is a first-class identity evidence type. This method never
        derives a user from ACCOUNT, authentication metadata, or any other
        evidence type. Missing source fields remain unavailable rather than
        being fabricated.
        """

        if not user:
            return None

        permissions = TranslationAccessor.get(
            user,
            "permissions",
            [],
        )
        if permissions is None:
            permissions = []
        elif isinstance(permissions, str):
            permissions = [permissions]
        else:
            try:
                permissions = list(permissions)
            except TypeError:
                permissions = [str(permissions)]

        authenticated = TranslationAccessor.as_bool(
            user,
            "authenticated",
            None,
        )

        return UserEvidence(
            user_id=TranslationAccessor.as_string(
                user,
                "user_id",
            ),
            login=(
                TranslationAccessor.as_string(
                    user,
                    "user_name",
                )
                or TranslationAccessor.as_string(user, "login")
            ),
            display_name=(
                TranslationAccessor.as_string(
                    user,
                    "full_name",
                )
                or TranslationAccessor.as_string(user, "display_name")
            ),
            first_name=TranslationAccessor.as_string(
                user,
                "first_name",
            ),
            last_name=TranslationAccessor.as_string(
                user,
                "last_name",
            ),
            email=TranslationAccessor.as_string(
                user,
                "email",
            ),
            company=TranslationAccessor.as_string(
                user,
                "company",
            ),
            permissions=[str(item) for item in permissions if item is not None],
            authentication_method=TranslationAccessor.as_string(
                user,
                "authentication_method",
            ),
            authenticated=(
                authenticated
                if authenticated is not None
                else False
            ),
            login_time=TranslationAccessor.get(
                user,
                "login_time",
            ),
            last_activity=TranslationAccessor.get(
                user,
                "last_activity",
            ),
            observed_at=self._first_datetime_value(user, "observed_at", "source_observed_at", "snapshot_time"),
            source_observation_basis=TranslationAccessor.as_string(user, "source_observation_basis"),
            locale=(
                TranslationAccessor.as_string(user, "locale")
                or TranslationAccessor.as_string(user, "timezone")
            ),
        )


    def _translate_broker(
        self,
        broker: dict | None,
    ) -> BrokerEvidence | None:

        if not broker:
            return None

        return BrokerEvidence(

            broker_id=TranslationAccessor.as_string(
                broker,
                "broker_id",
            ),

            broker_name=(
                TranslationAccessor.as_string(
                    broker,
                    "broker_name",
                )
                or
                ""
            ),

            legal_name=TranslationAccessor.as_string(
                broker,
                "broker_company",
            ),

            broker_type=TranslationAccessor.as_string(
                broker,
                "broker_type",
            ),

            country=TranslationAccessor.as_string(
                broker,
                "broker_country",
            ),
        )


    def _translate_server(
        self,
        server: dict | None,
    ) -> ServerEvidence | None:

        if not server:
            return None

        return ServerEvidence(
            server_id=TranslationAccessor.as_string(
                server,
                "server_id",
            ),

            server_name=(
                TranslationAccessor.as_string(
                    server,
                    "server_name",
                )
                or
                ""
            ),

            server_region=TranslationAccessor.as_string(
                server,
                "server_region",
            ),

            server_timezone=TranslationAccessor.as_string(
                server,
                "server_timezone",
            ),

            server_address=(
                TranslationAccessor.as_string(
                    server,
                    "server_location",
                )
                or
                TranslationAccessor.as_string(
                    server,
                    "server_address",
                )
            ),

            server_version=TranslationAccessor.as_string(
                server,
                "server_version",
            ),

            environment=TranslationAccessor.as_string(
                server,
                "environment",
            ),
        )


    def _translate_account(
        self,
        account: dict | None,
        *,
        connection_environment: str | None = None,
        financial_currency: str | None = None,
    ) -> AccountEvidence | None:

        if not account:
            return None

        account_type = TranslationAccessor.as_string(
            account,
            "account_type",
        )

        explicit_account_state = TranslationAccessor.as_string(
            account,
            "account_state",
        )

        account_state = AccountState.UNKNOWN

        if explicit_account_state:
            normalized_state = (
                explicit_account_state.strip().lower()
            )

            if normalized_state in {
                "live",
                "real",
                "production",
            }:
                account_state = AccountState.LIVE

            elif normalized_state in {
                "demo",
                "paper",
                "simulation",
            }:
                account_state = AccountState.DEMO

        else:
            trade_mode = TranslationAccessor.as_int(
                account,
                "account_type",
            )

            if trade_mode == 2:
                account_state = AccountState.LIVE

            elif trade_mode in {0, 1}:
                account_state = AccountState.DEMO

            if account_state == AccountState.UNKNOWN:
                normalized_environment = (
                    connection_environment or ""
                ).strip().lower()

                if normalized_environment in {
                    "production",
                    "prod",
                    "live",
                }:
                    account_state = AccountState.LIVE

                elif normalized_environment in {
                    "development",
                    "dev",
                    "demo",
                    "sandbox",
                    "paper",
                }:
                    account_state = AccountState.DEMO

        return AccountEvidence(
            broker_account_id=TranslationAccessor.as_string(
                account,
                "broker_account_id",
            ),

            account_name=TranslationAccessor.as_string(
                account,
                "account_name",
            ),

            account_type=account_type,

            account_state=account_state,

            currency=(
                TranslationAccessor.as_string(
                    account,
                    "currency",
                )
                or financial_currency
            ),

            leverage=TranslationAccessor.as_int(
                account,
                "leverage",
            ),
            observed_at=self._first_datetime_value(account, "observed_at", "source_observed_at", "snapshot_time"),
            source_observation_basis=TranslationAccessor.as_string(account, "source_observation_basis"),
        )


    # ------------------------------------------------------------------
    # Financial
    # ------------------------------------------------------------------

    @staticmethod
    def _financial_snapshot_time(
        financial: Any,
    ) -> Any:
        """Return the provider observation time for a financial snapshot."""
        return (
            TranslationAccessor.get(financial, "snapshot_time")
            or TranslationAccessor.get(financial, "observed_at")
            or TranslationAccessor.get(financial, "timestamp")
            or TranslationAccessor.get(financial, "captured_at")
            or TranslationAccessor.get(financial, "as_of")
        )

    def _translate_balance(
        self,
        financial: dict | None,
    ) -> BalanceEvidence | None:

        if not financial:
            return None

        balance = TranslationAccessor.as_float(
            financial,
            "balance",
        )

        equity = TranslationAccessor.as_float(
            financial,
            "equity",
        )

        buying_power = TranslationAccessor.as_float(
            financial,
            "buying_power",
        )

        return BalanceEvidence(
            currency=TranslationAccessor.as_string(
                financial,
                "currency",
            ),
            snapshot_time=self._financial_snapshot_time(financial),
            balance=balance,
            equity=equity,
            buying_power=buying_power,
            available_funds=buying_power,
            cash=balance,
            account_value=equity,
        )

    def _translate_margin(
        self,
        financial: dict | None,
    ) -> MarginEvidence | None:

        if not financial:
            return None

        margin_used = TranslationAccessor.as_float(
            financial,
            "margin",
        )

        free_margin = TranslationAccessor.as_float(
            financial,
            "buying_power",
        )

        return MarginEvidence(
            currency=TranslationAccessor.as_string(
                financial,
                "currency",
            ),
            snapshot_time=self._financial_snapshot_time(financial),
            margin_used=margin_used,
            free_margin=free_margin,
            available_margin=free_margin,
        )

    def _translate_equity(
        self,
        financial: dict | None,
    ) -> EquityEvidence | None:

        if not financial:
            return None

        balance = TranslationAccessor.as_float(
            financial,
            "balance",
        )

        equity = TranslationAccessor.as_float(
            financial,
            "equity",
        )

        return EquityEvidence(
            currency=TranslationAccessor.as_string(
                financial,
                "currency",
            ),
            snapshot_time=self._financial_snapshot_time(financial),
            opening_balance=balance,
            current_balance=balance,
            current_equity=equity,
        )

    def _translate_buying_power(
        self,
        financial: dict | None,
    ) -> BuyingPowerEvidence | None:

        if not financial:
            return None

        buying_power = TranslationAccessor.as_float(
            financial,
            "buying_power",
        )

        equity = TranslationAccessor.as_float(
            financial,
            "equity",
        )

        return BuyingPowerEvidence(
            currency=TranslationAccessor.as_string(
                financial,
                "currency",
            ),
            snapshot_time=self._financial_snapshot_time(financial),
            buying_power=buying_power,
            available_margin=buying_power,
            available_equity=equity,
        )

    # ------------------------------------------------------------------
    # Market
    # ------------------------------------------------------------------

    def _translate_symbols(
        self,
        values,
    ) -> list[SymbolEvidence]:

        values = values or []

        symbols: list[SymbolEvidence] = []

        for value in values:

            symbol = (
                TranslationAccessor.as_string(
                    value,
                    "name",
                )
                or TranslationAccessor.as_string(
                    value,
                    "symbol",
                )
                or TranslationAccessor.as_string(
                    value,
                    "symbol_name",
                )
                or TranslationAccessor.as_string(
                    value,
                    "code",
                )
            )

            symbols.append(
                SymbolEvidence(
                    symbol=symbol,

                    symbol_id=symbol,

                    display_name=symbol,

                    description=TranslationAccessor.as_string(
                        value,
                        "description",
                    ),

                    base_currency=TranslationAccessor.as_string(
                        value,
                        "currency_base",
                    ),

                    quote_currency=TranslationAccessor.as_string(
                        value,
                        "currency_profit",
                    ),

                    margin_currency=TranslationAccessor.as_string(
                        value,
                        "currency_margin",
                    ),

                    contract_size=TranslationAccessor.as_float(
                        value,
                        "trade_contract_size",
                    ),

                    point_size=TranslationAccessor.as_float(
                        value,
                        "point",
                    ),

                    tick_size=TranslationAccessor.as_float(
                        value,
                        "trade_tick_size",
                    ),

                    tick_value=TranslationAccessor.as_float(
                        value,
                        "trade_tick_value",
                    ),

                    minimum_volume=TranslationAccessor.as_float(
                        value,
                        "volume_min",
                    ),

                    maximum_volume=TranslationAccessor.as_float(
                        value,
                        "volume_max",
                    ),

                    volume_step=TranslationAccessor.as_float(
                        value,
                        "volume_step",
                    ),

                    trading_enabled=bool(
                        TranslationAccessor.as_int(
                            value,
                            "trade_mode",
                            0,
                        )
                    ),
                )
            )

        return symbols


    def _translate_prices(
        self,
        values,
    ) -> list[PriceEvidence]:

        values = values or []

        prices: list[PriceEvidence] = []

        for value in values:

            bid = TranslationAccessor.as_float(
                value,
                "bid",
            )

            ask = TranslationAccessor.as_float(
                value,
                "ask",
            )

            midpoint = None

            if bid is not None and ask is not None:
                midpoint = (bid + ask) / 2.0

            prices.append(

                PriceEvidence(

                    price_id=TranslationAccessor.as_string(
                        value,
                        "name",
                    ),

                    bid=bid,

                    ask=ask,

                    last=TranslationAccessor.as_float(
                        value,
                        "last",
                    ),

                    open=TranslationAccessor.as_float(
                        value,
                        "open",
                    ),

                    high=TranslationAccessor.as_float(
                        value,
                        "high",
                    )
                    or TranslationAccessor.as_float(
                        value,
                        "askhigh",
                    ),

                    low=TranslationAccessor.as_float(
                        value,
                        "asklow",
                    ),

                    close=TranslationAccessor.as_float(
                        value,
                        "close",
                    ),

                    spread=TranslationAccessor.as_float(
                        value,
                        "spread",
                    ),

                    volume=TranslationAccessor.as_float(
                        value,
                        "volume_real",
                    ),

                    midpoint=midpoint,

                    timestamp=(
                        TranslationAccessor.get(value, "timestamp")
                        or TranslationAccessor.get(value, "time")
                    ),

                    market_status=TranslationAccessor.as_string(
                        value,
                        "market_status",
                    ),

                    trading_session=TranslationAccessor.as_string(
                        value,
                        "trading_session",
                    ),

                    quote_source=TranslationAccessor.as_string(
                        value,
                        "quote_source",
                    ),
                )
            )

        return prices

    # ------------------------------------------------------------------
    # Trading
    # ------------------------------------------------------------------

    def _translate_orders(
        self,
        values,
    ) -> list[OrderEvidence]:

        values = values or []

        orders: list[OrderEvidence] = []

        for value in values:

            volume = TranslationAccessor.as_float(
                value,
                "volume_initial",
            )

            current_volume = TranslationAccessor.as_float(
                value,
                "volume_current",
            )

            filled = (
                volume - current_volume
                if volume is not None and current_volume is not None
                else None
            )

            orders.append(
                OrderEvidence(
                    order_id=TranslationAccessor.as_identifier(
                        value,
                        "order_id",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "ticket",
                    ),

                    client_order_id=TranslationAccessor.as_identifier(
                        value,
                        "client_order_id",
                    ),

                    parent_order_id=TranslationAccessor.as_identifier(
                        value,
                        "parent_order_id",
                    ),

                    order_type=TranslationAccessor.as_string(
                        value,
                        "order_type",
                    )
                    or TranslationAccessor.as_string(
                        value,
                        "type",
                    ),

                    side=self._normalized_side(value),

                    status=TranslationAccessor.as_string(
                        value,
                        "status",
                    )
                    or TranslationAccessor.as_string(
                        value,
                        "state",
                    ),

                    time_in_force=TranslationAccessor.as_string(
                        value,
                        "time_in_force",
                    ),

                    symbol=TranslationAccessor.as_string(
                        value,
                        "symbol",
                    ),

                    quantity=volume,

                    filled_quantity=filled,

                    remaining_quantity=current_volume,

                    limit_price=self._first_present_numeric(
                        value,
                        "limit_price",
                        "price_open",
                    ),

                    stop_price=self._first_present_numeric(
                        value,
                        "stop_price",
                        "price_stoplimit",
                    ),

                    average_fill_price=TranslationAccessor.as_float(
                        value,
                        "average_fill_price",
                    ),

                    commission=TranslationAccessor.as_float(
                        value,
                        "commission",
                    ),

                    swap=TranslationAccessor.as_float(
                        value,
                        "swap",
                    ),

                    comment=TranslationAccessor.as_string(
                        value,
                        "comment",
                    ),

                    strategy_id=TranslationAccessor.as_string(
                        value,
                        "strategy_id",
                    ),

                    created_at=self._first_datetime_value(
                        value,
                        "created_at",
                        "order_time",
                        "submitted_at",
                        "time",
                        "timestamp",
                    ),

                    updated_at=self._first_datetime_value(
                        value,
                        "updated_at",
                        "modified_at",
                        "update_time",
                        "time_update",
                        "last_update",
                    ),

                    closed_at=self._first_datetime_value(
                        value,
                        "closed_at",
                        "cancelled_at",
                        "completed_at",
                    ),
                )
            )

        return orders


    def _translate_executions(
        self,
        values,
    ) -> list[ExecutionEvidence]:

        values = values or []

        executions: list[ExecutionEvidence] = []

        for value in values:

            executions.append(
                ExecutionEvidence(
                    execution_id=TranslationAccessor.as_identifier(
                        value,
                        "execution_id",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "ticket",
                    ),

                    order_id=TranslationAccessor.as_identifier(
                        value,
                        "order_id",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "order",
                    ),

                    side=self._normalized_side(value),

                    symbol=(
                        TranslationAccessor.as_string(value, "symbol")
                        or TranslationAccessor.as_string(value, "instrument")
                    ),

                    execution_type=TranslationAccessor.as_string(
                        value,
                        "execution_type",
                    ),

                    execution_price=self._first_present_numeric(
                        value,
                        "execution_price",
                        "price",
                    ),

                    execution_quantity=self._first_present_numeric(
                        value,
                        "execution_quantity",
                        "volume",
                    ),

                    quantity=self._first_present_numeric(
                        value,
                        "execution_quantity",
                        "volume",
                    ),

                    price=self._first_present_numeric(
                        value,
                        "execution_price",
                        "price",
                    ),

                    execution_time=(
                        TranslationAccessor.get(
                            value,
                            "execution_time",
                        )
                        or TranslationAccessor.get(
                            value,
                            "time",
                        )
                    ),

                    liquidity=TranslationAccessor.as_string(
                        value,
                        "liquidity",
                    ),

                    venue=TranslationAccessor.as_string(
                        value,
                        "venue",
                    ),

                    execution_reference=TranslationAccessor.as_identifier(
                        value,
                        "execution_reference",
                    ),

                    commission=TranslationAccessor.as_float(
                        value,
                        "commission",
                    ),

                    fees=TranslationAccessor.as_float(
                        value,
                        "fees",
                    )
                    if TranslationAccessor.get(value, "fees") is not None
                    else TranslationAccessor.as_float(
                        value,
                        "fee",
                    ),

                    slippage=TranslationAccessor.as_float(
                        value,
                        "slippage",
                    ),
                )
            )

        return executions


    def _translate_deals(
        self,
        values,
    ) -> list[DealEvidence]:

        values = values or []

        deals: list[DealEvidence] = []

        for value in values:

            deals.append(
                DealEvidence(
                    deal_id=TranslationAccessor.as_identifier(
                        value,
                        "deal_id",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "ticket",
                    ),

                    execution_id=TranslationAccessor.as_identifier(
                        value,
                        "execution_id",
                    ),

                    order_id=TranslationAccessor.as_identifier(
                        value,
                        "order_id",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "order",
                    ),

                    position_id=TranslationAccessor.as_identifier(
                        value,
                        "position_id",
                        "positionId",
                    ),

                    deal_type=TranslationAccessor.as_string(
                        value,
                        "deal_type",
                    ),

                    side=self._normalized_side(value),

                    symbol=TranslationAccessor.as_string(
                        value,
                        "symbol",
                    ),

                    quantity=TranslationAccessor.as_float(
                        value,
                        "volume",
                    ),

                    price=TranslationAccessor.as_float(
                        value,
                        "price",
                    ),

                    realized_pnl=self._first_present_numeric(
                        value,
                        "realized_pnl",
                        "profit",
                    ),

                    commission=TranslationAccessor.as_float(
                        value,
                        "commission",
                    ),

                    swap=TranslationAccessor.as_float(
                        value,
                        "swap",
                    ),

                    fee=TranslationAccessor.as_float(
                        value,
                        "fee",
                    )
                    if TranslationAccessor.get(value, "fee") is not None
                    else TranslationAccessor.as_float(
                        value,
                        "fees",
                    ),

                    deal_time=(
                        TranslationAccessor.get(
                            value,
                            "deal_time",
                        )
                        or TranslationAccessor.get(
                            value,
                            "time",
                        )
                    ),

                    external_reference=TranslationAccessor.as_identifier(
                        value,
                        "external_reference",
                    ),
                )
            )

        return deals


    # ------------------------------------------------------------------
    # Common completed-trade reconstruction
    # ------------------------------------------------------------------

    @staticmethod
    def _normalized_side(value: Any) -> str | None:
        """
        Normalize provider-neutral BUY/SELL execution direction.

        Supports canonical side, provider action values, and NinjaTrader
        market_position. For NinjaTrader market_position, Long means the
        execution direction was BUY and Short means SELL.
        """
        candidates = (
            TranslationAccessor.as_string(value, "side"),
            TranslationAccessor.as_string(value, "action"),
            TranslationAccessor.as_string(value, "order_action"),
            TranslationAccessor.as_string(value, "market_position"),
            # MT5 DEAL records carry the transaction direction in deal_type.
            # Treat only BUY/SELL-like values as trade lifecycle directions;
            # non-trading deal types (BALANCE, CREDIT, etc.) will not match.
            TranslationAccessor.as_string(value, "deal_type"),
        )
        aliases = {
            "B": "BUY", "BUY": "BUY", "BUYTOCOVER": "BUY",
            "BUY_TO_COVER": "BUY", "BUY TO COVER": "BUY",
            "BUYTOOPEN": "BUY", "BUY_TO_OPEN": "BUY",
            "LONG": "BUY", "OPEN_LONG": "BUY",
            "S": "SELL", "SELL": "SELL", "SELLSHORT": "SELL",
            "SELL_SHORT": "SELL", "SELL SHORT": "SELL",
            "SELLTOCLOSE": "SELL", "SELL_TO_CLOSE": "SELL",
            "SHORT": "SELL", "OPEN_SHORT": "SELL",
        }
        for candidate in candidates:
            if candidate is None:
                continue
            text = candidate.strip().upper().replace("-", "_")
            compact = text.replace(" ", "").replace("_", "")
            if text in aliases:
                return aliases[text]
            if compact in aliases:
                return aliases[compact]
            if text in {"BUY", "SELL"}:
                return text
        return None

    @staticmethod
    def _first_datetime_value(
        value: Any,
        *names: str,
    ) -> Any:
        """Return the first usable timestamp from a normalized provider object."""
        for name in names:
            candidate = TranslationAccessor.get(value, name)
            if candidate is not None:
                return candidate
        return None

    @staticmethod
    def _numeric(
        value: Any,
        *names: str,
    ) -> float | None:
        """Return the first numeric value found among aliases."""
        for name in names:
            candidate = TranslationAccessor.as_float(value, name)
            if candidate is not None:
                return candidate
        return None

    @staticmethod
    def _first_present_numeric(
        value: Any,
        *names: str,
    ) -> float | None:
        """
        Return the first numeric field whose source value is explicitly
        present. Numeric zero is a valid provider-supplied value.
        """
        return DesktopTranslator._numeric(value, *names)

    @staticmethod
    def _first_present_string(
        value: Any,
        *names: str,
    ) -> str | None:
        """Return the first explicitly present string field."""
        for name in names:
            candidate = TranslationAccessor.as_string(value, name)
            if candidate is not None:
                return candidate
        return None

    @staticmethod
    def _identifier(
        value: Any,
        *names: str,
    ) -> str | None:
        """Return the first stable identifier found among aliases."""
        for name in names:
            candidate = TranslationAccessor.as_identifier(value, name)
            if candidate:
                return candidate
        return None

    @classmethod
    def _execution_time(
        cls,
        value: Any,
    ) -> Any:
        return cls._first_datetime_value(
            value,
            "execution_time",
            "deal_time",
            "executed_at",
            "execution_time_utc",
            "time",
            "timestamp",
            "created_at",
            "trade_time",
        )

    @classmethod
    def _execution_quantity(
        cls,
        value: Any,
    ) -> float:
        quantity = cls._numeric(
            value,
            "execution_quantity",
            "quantity",
            "volume",
            "filled_quantity",
            "fill_quantity",
        )
        return abs(quantity or 0.0)

    @classmethod
    def _execution_price(
        cls,
        value: Any,
    ) -> float | None:
        return cls._numeric(
            value,
            "execution_price",
            "fill_price",
            "price",
            "average_fill_price",
        )

    @classmethod
    def _instrument_key(
        cls,
        value: Any,
    ) -> str:
        symbol = (
            TranslationAccessor.as_string(value, "symbol")
            or TranslationAccessor.as_string(value, "instrument")
            or TranslationAccessor.as_string(value, "ticker")
            or ""
        )
        return symbol.strip().upper()

    @classmethod
    def _position_key(
        cls,
        value: Any,
    ) -> str | None:
        return cls._identifier(
            value,
            "position_id",
            "broker_position_id",
            "position_identifier",
            "position_key",
        )

    @classmethod
    def _account_key(
        cls,
        value: Any,
    ) -> str | None:
        return cls._identifier(
            value,
            "account_id",
            "broker_account_id",
            "account",
            "login",
        )

    @classmethod
    def _stable_trade_id(
        cls,
        *,
        provider_name: str,
        account_key: str | None,
        symbol: str,
        entry_execution_id: str | None,
        exit_execution_id: str | None,
        entry_deal_id: str | None = None,
        exit_deal_id: str | None = None,
        entry_order_id: str | None = None,
        exit_order_id: str | None = None,
        position_id: str | None,
    ) -> str:
        """
        Deterministic identifier for a reconstructed trade.

        Stability is required so repeated synchronization does not create a
        new canonical trade identity every cycle.
        """
        material = "|".join(
            (
                provider_name or "",
                account_key or "",
                symbol or "",
                entry_execution_id or "",
                exit_execution_id or "",
                entry_deal_id or "",
                exit_deal_id or "",
                entry_order_id or "",
                exit_order_id or "",
                position_id or "",
            )
        )
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]
        return f"DERIVED-TRADE-{digest.upper()}"

    @staticmethod
    def _opposite_side(left: str, right: str) -> bool:
        return {left, right} == {"BUY", "SELL"}

    @classmethod
    def _deal_matches_execution(
        cls,
        deal: Any,
        execution: dict[str, Any],
    ) -> bool:
        """
        Match a deal to an execution using strong provider identifiers.

        Weak matches by symbol/time are intentionally not used here to avoid
        attributing P&L or fees to the wrong completed trade.
        """
        execution_ids = {
            cls._identifier(
                execution,
                "execution_id",
                "execution",
            )
        }
        order_ids = {
            cls._identifier(
                execution,
                "order_id",
                "order",
            )
        }
        position_ids = {
            cls._position_key(execution)
        }

        execution_ids.discard(None)
        order_ids.discard(None)
        position_ids.discard(None)

        deal_execution = cls._identifier(
            deal,
            "execution_id",
            "execution",
        )
        if deal_execution and deal_execution in execution_ids:
            return True

        deal_order = cls._identifier(
            deal,
            "order_id",
            "order",
        )
        if deal_order and deal_order in order_ids:
            return True

        deal_position = cls._position_key(deal)
        if deal_position and deal_position in position_ids:
            return True

        return False

    @classmethod
    def _aggregate_trade_financials(
        cls,
        deals: list[Any],
        *,
        matched_execution_values: list[dict[str, Any]],
        matched_execution_ids: set[str],
        matched_order_ids: set[str],
    ) -> dict[str, float | None]:
        """Aggregate only financial facts actually supplied by source evidence."""
        total_realized: float | None = None
        total_gross: float | None = None
        total_net: float | None = None
        total_commission: float | None = None
        total_swap: float | None = None
        total_fees: float | None = None
        matched_deals: set[int] = set()

        for index, deal in enumerate(deals):
            deal_execution_id = cls._identifier(
                deal,
                "execution_id",
                "execution",
            )
            deal_order_id = cls._identifier(
                deal,
                "order_id",
                "order",
            )

            if (
                deal_execution_id not in matched_execution_ids
                and deal_order_id not in matched_order_ids
            ):
                # Fall back to exact execution-object matching when identifiers
                # are absent from one side but a position reference exists.
                if not any(
                    cls._deal_matches_execution(
                        deal,
                        execution,
                    )
                    for execution in matched_execution_values
                ):
                    continue

            matched_deals.add(index)

            realized = cls._numeric(deal, "realized_pnl", "profit")
            gross = cls._numeric(deal, "gross_pnl", "gross_profit")
            net = cls._numeric(deal, "net_pnl", "net_profit")
            commission = cls._numeric(deal, "commission")
            swap = cls._numeric(deal, "swap")
            fees = cls._numeric(deal, "fees", "fee")

            if realized is not None:
                total_realized = (total_realized or 0.0) + realized
            if gross is not None:
                total_gross = (total_gross or 0.0) + gross
            if net is not None:
                total_net = (total_net or 0.0) + net
            if commission is not None:
                total_commission = (total_commission or 0.0) + commission
            if swap is not None:
                total_swap = (total_swap or 0.0) + swap
            if fees is not None:
                total_fees = (total_fees or 0.0) + fees

        # Some providers expose financial fields directly on executions.
        if not matched_deals:
            for execution in matched_execution_values:
                realized = cls._numeric(execution, "realized_pnl", "profit")
                gross = cls._numeric(execution, "gross_pnl", "gross_profit")
                net = cls._numeric(execution, "net_pnl", "net_profit")
                commission = cls._numeric(execution, "commission")
                swap = cls._numeric(execution, "swap")
                fees = cls._numeric(execution, "fees", "fee")

                if realized is not None:
                    total_realized = (total_realized or 0.0) + realized
                if gross is not None:
                    total_gross = (total_gross or 0.0) + gross
                if net is not None:
                    total_net = (total_net or 0.0) + net
                if commission is not None:
                    total_commission = (total_commission or 0.0) + commission
                if swap is not None:
                    total_swap = (total_swap or 0.0) + swap
                if fees is not None:
                    total_fees = (total_fees or 0.0) + fees

        if total_gross is None and total_realized is not None:
            total_gross = total_realized

        if total_net is None and total_realized is not None:
            total_net = (
                total_realized
                + (total_commission or 0.0)
                + (total_swap or 0.0)
                + (total_fees or 0.0)
            )

        return {
            "realized_pnl": total_realized,
            "gross_pnl": total_gross,
            "net_pnl": total_net,
            "net_profit": total_net,
            "commission": total_commission,
            "swap": total_swap,
            "fees": total_fees,
        }

    @classmethod
    def _reconstruct_missing_trades(
        cls,
        *,
        executions: Any,
        orders: Any = None,
        deals: Any,
        native_trades: list[TradeEvidence],
        symbols: Any = None,
    ) -> list[TradeEvidence]:
        """
        Reconstruct completed TradeEvidence from execution/deal lifecycles.

        Rules:
        • Native provider trades are authoritative and preserved.
        • Only completed entry/exit pairs are emitted.
        • Matching is chronological FIFO within account/instrument scope.
        • Strong position identifiers are respected when present.
        • Partial fills are supported.
        • No trade is emitted from an order or open position alone.
        • P&L/fees come from authoritative deal/execution fields when present.
        """
        if native_trades:
            # Native trades already provide the provider's authoritative
            # completed-trade representation. Do not synthesize duplicates.
            return []

        raw_executions = list(executions or [])
        raw_orders = list(orders or [])
        raw_deals = list(deals or [])

        # Some providers (notably MT5 in the current adapter) expose genuine
        # financial DEAL evidence but no separate EXECUTION collection.
        # Promote only lifecycle-compatible deal records into an internal
        # reconstruction event stream. The resulting TradeEvidence remains
        # DERIVED; the original DEAL evidence is never replaced.
        lifecycle_events = raw_executions

        if len(lifecycle_events) < 2 and raw_deals:
            lifecycle_events = [
                deal
                for deal in raw_deals
                if (
                    cls._normalized_side(deal) is not None
                    and cls._instrument_key(deal)
                    and cls._numeric(deal, "volume") not in (None, 0.0)
                    and cls._numeric(deal, "price") is not None
                    and cls._first_datetime_value(
                        deal,
                        "deal_time",
                        "time",
                        "timestamp",
                    ) is not None
                )
            ]

        # We need two or more lifecycle events to establish a completed
        # opening/closing pair. A single deal cannot safely become a trade.
        if len(lifecycle_events) < 2:
            return []

        symbol_index: dict[str, Any] = {}
        for symbol_value in list(symbols or []):
            symbol_key = cls._instrument_key(symbol_value)
            if symbol_key:
                symbol_index[symbol_key] = symbol_value

        order_index: dict[str, Any] = {}
        for order in raw_orders:
            order_id = cls._identifier(order, "order_id", "order", "ticket")
            if order_id:
                order_index[order_id] = order

        normalized: list[dict[str, Any]] = []

        for value in lifecycle_events:
            execution_order_id = cls._identifier(value, "order_id", "order")
            matched_order = order_index.get(execution_order_id) if execution_order_id else None

            side = cls._normalized_side(value)
            if side is None and matched_order is not None:
                side = cls._normalized_side(matched_order)

            symbol = cls._instrument_key(value)
            if not symbol and matched_order is not None:
                symbol = cls._instrument_key(matched_order)

            quantity = cls._execution_quantity(value)
            if quantity <= 0 and matched_order is not None:
                quantity = (
                    cls._numeric(
                        matched_order,
                        "filled",
                        "filled_quantity",
                        "quantity",
                        "volume",
                    )
                    or 0.0
                )

            price = cls._execution_price(value)
            if price is None and matched_order is not None:
                price = cls._numeric(matched_order, "average_fill_price", "price")

            timestamp = cls._execution_time(value)
            if timestamp is None and matched_order is not None:
                timestamp = cls._first_datetime_value(matched_order, "time", "created_at", "updated_at")

            if not side or not symbol or quantity <= 0 or price is None:
                continue
            if timestamp is None:
                # A completed trade without execution timing cannot be safely
                # bounded for claim scope; leave it unresolved upstream.
                continue

            execution_id = cls._identifier(
                value,
                "execution_id",
                "execution",
            )
            deal_id = cls._identifier(
                value,
                "deal_id",
                "ticket",
            )
            symbol_info = symbol_index.get(symbol)

            direct_contract_size = cls._numeric(
                value,
                "contract_size",
            )
            direct_point_size = cls._numeric(
                value,
                "point_size",
            )

            contract_size = (
                direct_contract_size
                if direct_contract_size is not None
                else cls._numeric(
                    symbol_info,
                    "contract_size",
                    "trade_contract_size",
                )
            )
            point_size = (
                direct_point_size
                if direct_point_size is not None
                else cls._numeric(
                    symbol_info,
                    "point_size",
                    "point",
                )
            )

            normalized.append(
                {
                    "raw": value,
                    "source_kind": (
                        "execution"
                        if execution_id
                        else "deal"
                    ),
                    "source_id": execution_id or deal_id,
                    "execution_id": execution_id,
                    "deal_id": deal_id,
                    "side": side,
                    "symbol": symbol,
                    "quantity": quantity,
                    "price": price,
                    "timestamp": timestamp,
                    "order_id": cls._identifier(
                        value,
                        "order_id",
                        "order",
                    ),
                    "position_id": cls._position_key(value),
                    "account_key": (
                        cls._account_key(value)
                        or (
                            cls._account_key(matched_order)
                            if matched_order is not None
                            else None
                        )
                    ),
                    "asset_class": (
                        TranslationAccessor.as_string(
                            value,
                            "asset_class",
                        )
                        or TranslationAccessor.as_string(
                            symbol_info,
                            "asset_class",
                        )
                    ),
                    "exchange": (
                        TranslationAccessor.as_string(
                            value,
                            "exchange",
                        )
                        or TranslationAccessor.as_string(
                            symbol_info,
                            "exchange",
                        )
                    ),
                    "market": (
                        TranslationAccessor.as_string(
                            value,
                            "market",
                        )
                        or TranslationAccessor.as_string(
                            symbol_info,
                            "market",
                        )
                    ),
                    "contract_size": contract_size,
                    "point_size": point_size,
                }
            )

        normalized.sort(
            key=lambda item: (
                item["timestamp"],
                item["execution_id"] or "",
            )
        )

        # Open lots keyed by account + symbol + optional position identifier.
        open_lots: dict[
            tuple[str, str, str | None],
            list[dict[str, Any]],
        ] = {}

        reconstructed: list[TradeEvidence] = []
        provider_name = cls.provider_name or "unknown"

        for execution in normalized:
            base_key = (
                execution["account_key"] or "",
                execution["symbol"],
                execution["position_id"],
            )

            # For providers without position identifiers, symbol/account
            # matching is used. For providers with identifiers, require the
            # same position identity whenever possible.
            candidate_keys = [base_key]
            if execution["position_id"] is not None:
                candidate_keys.append(
                    (
                        execution["account_key"] or "",
                        execution["symbol"],
                        None,
                    )
                )

            remaining = execution["quantity"]

            while remaining > 0:
                matched_key = None
                matched_lot = None

                for key in candidate_keys:
                    lots = open_lots.get(key, [])
                    if not lots:
                        continue

                    # Only match the earliest opposite-side open lot.
                    for lot in lots:
                        if cls._opposite_side(
                            lot["side"],
                            execution["side"],
                        ):
                            matched_key = key
                            matched_lot = lot
                            break

                    if matched_lot is not None:
                        break

                if matched_lot is None:
                    open_lots.setdefault(base_key, []).append(
                        {
                            "side": execution["side"],
                            "remaining": remaining,
                            "entry_price": execution["price"],
                            "opened_at": execution["timestamp"],
                            "entry_execution_id": execution["execution_id"],
                            "entry_deal_id": execution["deal_id"],
                            "entry_order_id": execution["order_id"],
                            "position_id": execution["position_id"],
                            "account_key": execution["account_key"],
                            "symbol": execution["symbol"],
                            "asset_class": execution["asset_class"],
                            "exchange": execution["exchange"],
                            "market": execution["market"],
                            "contract_size": execution["contract_size"],
                            "point_size": execution["point_size"],
                            "entry_raw": execution["raw"],
                        }
                    )
                    remaining = 0.0
                    break

                matched_quantity = min(
                    matched_lot["remaining"],
                    remaining,
                )

                # The canonical trade side is the opening side.
                entry = matched_lot
                exit_execution = execution

                entry_execution_ids = {
                    matched_lot["entry_execution_id"]
                }
                exit_execution_ids = {
                    execution["execution_id"]
                }
                entry_deal_ids = {
                    matched_lot.get("entry_deal_id")
                }
                exit_deal_ids = {
                    execution.get("deal_id")
                }
                entry_execution_ids.discard(None)
                exit_execution_ids.discard(None)
                entry_deal_ids.discard(None)
                exit_deal_ids.discard(None)

                matched_order_ids = {
                    matched_lot["entry_order_id"],
                    execution["order_id"],
                }
                matched_order_ids.discard(None)

                matched_execution_values = [
                    matched_lot["entry_raw"],
                    execution["raw"],
                ]

                financials = cls._aggregate_trade_financials(
                    raw_deals,
                    matched_execution_values=matched_execution_values,
                    matched_execution_ids=(
                        entry_execution_ids | exit_execution_ids
                    ),
                    matched_order_ids=matched_order_ids,
                )

                trade_id = cls._stable_trade_id(
                    provider_name=provider_name,
                    account_key=execution["account_key"],
                    symbol=execution["symbol"],
                    entry_execution_id=matched_lot["entry_execution_id"],
                    exit_execution_id=execution["execution_id"],
                    entry_deal_id=matched_lot.get("entry_deal_id"),
                    exit_deal_id=execution.get("deal_id"),
                    entry_order_id=matched_lot["entry_order_id"],
                    exit_order_id=execution["order_id"],
                    position_id=matched_lot["position_id"]
                    or execution["position_id"],
                )

                reconstructed.append(
                    TradeEvidence(
                        trade_id=trade_id,
                        broker_trade_id=None,
                        order_id=(
                            matched_lot["entry_order_id"]
                            or execution["order_id"]
                        ),
                        execution_id=(
                            matched_lot["entry_execution_id"]
                            or execution["execution_id"]
                            or None
                        ),
                        deal_id=(
                            execution.get("deal_id")
                            or matched_lot.get("entry_deal_id")
                            or None
                        ),
                        position_id=(
                            matched_lot["position_id"]
                            or execution["position_id"]
                        ),

                        # Explicit lifecycle relationships.
                        entry_order_id=matched_lot.get("entry_order_id"),
                        exit_order_id=execution.get("order_id"),
                        entry_execution_id=matched_lot.get(
                            "entry_execution_id"
                        ),
                        exit_execution_id=execution.get(
                            "execution_id"
                        ),
                        entry_deal_id=matched_lot.get(
                            "entry_deal_id"
                        ),
                        exit_deal_id=execution.get(
                            "deal_id"
                        ),

                        parent_trade_id=None,
                        symbol=execution["symbol"],
                        asset_class=execution["asset_class"],
                        exchange=execution["exchange"],
                        market=execution["market"],
                        contract_size=(
                            matched_lot["contract_size"]
                            if matched_lot["contract_size"] is not None
                            else execution["contract_size"]
                        ),
                        point_size=(
                            matched_lot["point_size"]
                            if matched_lot["point_size"] is not None
                            else execution["point_size"]
                        ),
                        side=matched_lot["side"],
                        trade_status="COMPLETED_DERIVED",
                        opened_at=matched_lot["opened_at"],
                        closed_at=execution["timestamp"],
                        volume=matched_quantity,
                        quantity=matched_quantity,
                        entry_price=matched_lot["entry_price"],
                        exit_price=execution["price"],
                        average_entry_price=matched_lot["entry_price"],
                        average_exit_price=execution["price"],
                        realized_pnl=financials["realized_pnl"],
                        unrealized_pnl=None,
                        gross_pnl=financials["gross_pnl"],
                        net_pnl=financials["net_pnl"],
                        net_profit=financials["net_pnl"],
                        commission=financials["commission"],
                        swap=financials["swap"],
                        fees=financials["fees"],
                        slippage=(
                            cls._numeric(matched_lot["entry_raw"], "slippage")
                            if cls._numeric(matched_lot["entry_raw"], "slippage") is not None
                            else cls._numeric(execution["raw"], "slippage")
                        ),
                        strategy_id=cls._identifier(
                            matched_lot["entry_raw"],
                            "strategy_id",
                        ),
                        strategy_name=TranslationAccessor.as_string(
                            matched_lot["entry_raw"],
                            "strategy_name",
                        ),
                        broker_ticket=(
                            matched_lot["entry_order_id"]
                            or execution["order_id"]
                        ),
                        trade_reference=trade_id,
                    )
                )

                matched_lot["remaining"] -= matched_quantity
                remaining -= matched_quantity

                if matched_lot["remaining"] <= 1e-12:
                    open_lots[matched_key].remove(matched_lot)

        return reconstructed

    def _translate_trades(
        self,
        values,
    ) -> list[TradeEvidence]:

        values = values or []

        trades: list[TradeEvidence] = []

        for value in values:

            trades.append(
                TradeEvidence(
                    trade_id=TranslationAccessor.as_identifier(
                        value,
                        "trade_id",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "ticket",
                    ),

                    broker_trade_id=TranslationAccessor.as_identifier(
                        value,
                        "broker_trade_id",
                    ),

                    order_id=TranslationAccessor.as_identifier(
                        value,
                        "order_id",
                    ),

                    execution_id=TranslationAccessor.as_identifier(
                        value,
                        "execution_id",
                    ),

                    deal_id=TranslationAccessor.as_identifier(
                        value,
                        "deal_id",
                    ),

                    entry_order_id=TranslationAccessor.as_identifier(
                        value,
                        "entry_order_id",
                    ),
                    exit_order_id=TranslationAccessor.as_identifier(
                        value,
                        "exit_order_id",
                    ),
                    entry_execution_id=TranslationAccessor.as_identifier(
                        value,
                        "entry_execution_id",
                    ),
                    exit_execution_id=TranslationAccessor.as_identifier(
                        value,
                        "exit_execution_id",
                    ),
                    entry_deal_id=TranslationAccessor.as_identifier(
                        value,
                        "entry_deal_id",
                    ),
                    exit_deal_id=TranslationAccessor.as_identifier(
                        value,
                        "exit_deal_id",
                    ),

                    broker_ticket=TranslationAccessor.as_identifier(
                        value,
                        "broker_ticket",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "ticket",
                    ),

                    symbol=TranslationAccessor.as_string(
                        value,
                        "symbol",
                    ),

                    side=self._normalized_side(value),

                    position_id=TranslationAccessor.as_identifier(
                        value,
                        "position_id",
                    ),

                    parent_trade_id=TranslationAccessor.as_identifier(
                        value,
                        "parent_trade_id",
                    ),

                    trade_status=TranslationAccessor.as_string(
                        value,
                        "trade_status",
                    ),

                    volume=TranslationAccessor.as_float(
                        value,
                        "volume",
                    )
                    or TranslationAccessor.as_float(
                        value,
                        "quantity",
                    ),

                    quantity=TranslationAccessor.as_float(
                        value,
                        "volume",
                    )
                    or TranslationAccessor.as_float(
                        value,
                        "quantity",
                    ),

                    entry_price=self._first_present_numeric(
                        value,
                        "entry_price",
                        "price",
                    ),

                    exit_price=TranslationAccessor.as_float(
                        value,
                        "exit_price",
                    ),

                    average_entry_price=TranslationAccessor.as_float(
                        value,
                        "average_entry_price",
                    ),

                    average_exit_price=TranslationAccessor.as_float(
                        value,
                        "average_exit_price",
                    ),

                    contract_size=TranslationAccessor.as_float(
                        value,
                        "contract_size",
                    ),

                    point_size=TranslationAccessor.as_float(
                        value,
                        "point_size",
                    ),

                    stop_loss=TranslationAccessor.as_float(
                        value,
                        "stop_loss",
                    ),

                    take_profit=TranslationAccessor.as_float(
                        value,
                        "take_profit",
                    ),

                    realized_pnl=self._first_present_numeric(
                        value,
                        "realized_pnl",
                        "profit",
                    ),

                    unrealized_pnl=TranslationAccessor.as_float(
                        value,
                        "unrealized_pnl",
                    ),

                    gross_pnl=TranslationAccessor.as_float(
                        value,
                        "gross_pnl",
                    ),

                    net_pnl=TranslationAccessor.as_float(
                        value,
                        "net_pnl",
                    ),

                    net_profit=TranslationAccessor.as_float(
                        value,
                        "net_profit",
                    )
                    if TranslationAccessor.get(value, "net_profit") is not None
                    else TranslationAccessor.as_float(
                        value,
                        "net_pnl",
                    ),

                    commission=TranslationAccessor.as_float(
                        value,
                        "commission",
                    ),

                    swap=TranslationAccessor.as_float(
                        value,
                        "swap",
                    ),

                    fees=TranslationAccessor.as_float(
                        value,
                        "fees",
                    )
                    if TranslationAccessor.get(value, "fees") is not None
                    else TranslationAccessor.as_float(
                        value,
                        "fee",
                    ),

                    slippage=TranslationAccessor.as_float(
                        value,
                        "slippage",
                    ),

                    strategy_id=TranslationAccessor.as_identifier(
                        value,
                        "strategy_id",
                    ),

                    strategy_name=TranslationAccessor.as_string(
                        value,
                        "strategy_name",
                    ),

                    trade_reference=TranslationAccessor.as_identifier(
                        value,
                        "trade_reference",
                    ),

                    opened_at=(
                        self._first_datetime_value(
                            value,
                            "opened_at",
                            "open_time",
                            "entry_time",
                            "created_at",
                            "trade_time",
                            "timestamp",
                            "time",
                        )
                    ),

                    closed_at=(
                        self._first_datetime_value(
                            value,
                            "closed_at",
                            "close_time",
                            "exit_time",
                            "completed_at",
                        )
                    ),
                )
            )

        return trades


    def _translate_positions(
        self,
        values,
    ) -> list[PositionEvidence]:

        values = values or []

        positions: list[PositionEvidence] = []

        for value in values:

            positions.append(
                PositionEvidence(
                    position_id=TranslationAccessor.as_identifier(
                        value,
                        "position_id",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "ticket",
                    ),

                    broker_position_id=TranslationAccessor.as_identifier(
                        value,
                        "broker_position_id",
                    )
                    or TranslationAccessor.as_identifier(
                        value,
                        "identifier",
                    ),

                    trade_id=TranslationAccessor.as_identifier(
                        value,
                        "trade_id",
                    ),

                    side=self._normalized_side(value),

                    position_status=TranslationAccessor.as_string(
                        value,
                        "position_status",
                    ),

                    symbol=TranslationAccessor.as_string(
                        value,
                        "symbol",
                    ),

                    quantity=TranslationAccessor.as_float(
                        value,
                        "volume",
                    ),

                    created_at=(
                        TranslationAccessor.get(value, "created_at")
                        or TranslationAccessor.get(value, "open_time")
                        or TranslationAccessor.get(value, "time")
                    ),

                    updated_at=(
                        TranslationAccessor.get(value, "updated_at")
                        or TranslationAccessor.get(value, "time_update")
                    ),

                    closed_at=TranslationAccessor.get(
                        value,
                        "closed_at",
                    ),

                    open_price=TranslationAccessor.as_float(
                        value,
                        "open_price",
                    )
                    or TranslationAccessor.as_float(
                        value,
                        "price_open",
                    ),

                    current_price=TranslationAccessor.as_float(
                        value,
                        "current_price",
                    )
                    or TranslationAccessor.as_float(
                        value,
                        "price_current",
                    ),

                    average_price=TranslationAccessor.as_float(
                        value,
                        "average_price",
                    ),

                    stop_loss=self._first_present_numeric(
                        value,
                        "stop_loss",
                        "sl",
                    ),

                    take_profit=self._first_present_numeric(
                        value,
                        "take_profit",
                        "tp",
                    ),

                    unrealized_pnl=self._first_present_numeric(
                        value,
                        "unrealized_pnl",
                        "profit",
                    ),

                    realized_pnl=TranslationAccessor.as_float(
                        value,
                        "realized_pnl",
                    ),

                    gross_pnl=TranslationAccessor.as_float(
                        value,
                        "gross_pnl",
                    ),

                    net_pnl=TranslationAccessor.as_float(
                        value,
                        "net_pnl",
                    ),

                    margin_used=TranslationAccessor.as_float(
                        value,
                        "margin_used",
                    ),

                    exposure=TranslationAccessor.as_float(
                        value,
                        "exposure",
                    ),

                    overnight_swap=TranslationAccessor.as_float(
                        value,
                        "overnight_swap",
                    )
                    if TranslationAccessor.get(
                        value,
                        "overnight_swap",
                    ) is not None
                    else TranslationAccessor.as_float(
                        value,
                        "swap",
                    ),

                    liquidation_price=TranslationAccessor.as_float(
                        value,
                        "liquidation_price",
                    ),

                    risk_percentage=TranslationAccessor.as_float(
                        value,
                        "risk_percentage",
                    ),

                    account_exposure_pct=TranslationAccessor.as_float(
                        value,
                        "account_exposure_pct",
                    ),

                    floating_drawdown=TranslationAccessor.as_float(
                        value,
                        "floating_drawdown",
                    ),

                    highest_profit=TranslationAccessor.as_float(
                        value,
                        "highest_profit",
                    ),

                    maximum_drawdown=TranslationAccessor.as_float(
                        value,
                        "maximum_drawdown",
                    ),

                    hedge_group=TranslationAccessor.as_string(
                        value,
                        "hedge_group",
                    ),
                )
            )

        return positions


    def _translate_history(
        self,
        values,
    ) -> HistoryEvidence | None:
        envelope = values if isinstance(values, dict) else {}
        records = (
            envelope.get("records", envelope.get("items", ()))
            if envelope else (values or [])
        )
        records = list(records or [])
        completeness_diagnostics = envelope.get("source_collection_completeness")
        # A provider may have an empty order archive but still return a
        # completed order/deal collection query. Preserve that diagnostic
        # HISTORY object without treating its query interval as evidence
        # reporting coverage or synthesizing trading records.
        if not records and not completeness_diagnostics:
            return None

        # Only provider-declared coverage/reporting bounds become temporal
        # evidence. A from_time/to_time pair commonly describes the query
        # window and is retained separately below.
        period_start = (
            envelope.get("evidence_period_start")
            or envelope.get("coverage_period_start")
            or envelope.get("period_start")
        )
        period_end = (
            envelope.get("evidence_period_end")
            or envelope.get("coverage_period_end")
            or envelope.get("period_end")
        )
        period_basis = envelope.get("period_basis")

        # Some providers declare the full archive interval on each returned
        # record. Aggregate only when every returned record carries both bounds;
        # a partial subset is not evidence that the whole collection is covered.
        if period_start is None and period_end is None and records:
            coverage_pairs = []
            for item in records:
                start_candidate = self._first_datetime_value(
                    item, "from_time", "period_start", "coverage_period_start", "history_from"
                )
                end_candidate = self._first_datetime_value(
                    item, "to_time", "period_end", "coverage_period_end", "history_to"
                )
                if start_candidate is None or end_candidate is None:
                    coverage_pairs = []
                    break
                coverage_pairs.append((start_candidate, end_candidate))

            def coverage_instant(value: Any) -> datetime:
                if isinstance(value, datetime):
                    return value
                if isinstance(value, str):
                    return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
                raise TypeError("Unsupported provider coverage bound")

            if coverage_pairs:
                try:
                    starts = [coverage_instant(pair[0]) for pair in coverage_pairs]
                    ends = [coverage_instant(pair[1]) for pair in coverage_pairs]
                    period_start = min(starts)
                    period_end = max(ends)
                    period_basis = "PROVIDER_DECLARED_RECORD_COVERAGE"
                except (TypeError, ValueError):
                    period_start = period_end = None

        order_ids: list[str] = []
        for item in records:
            identifier = (
                TranslationAccessor.as_identifier(item, "order_id")
                or TranslationAccessor.as_identifier(item, "ticket")
            )
            if identifier:
                order_ids.append(identifier)

        has_complete_period = period_start is not None and period_end is not None
        if has_complete_period and not period_basis:
            period_basis = "PROVIDER_DECLARED_COVERAGE"

        return HistoryEvidence(
            orders=order_ids,
            total_orders=len(order_ids),
            history_status="synchronized",
            from_time=period_start if has_complete_period else None,
            to_time=period_end if has_complete_period else None,
            period_basis=period_basis if has_complete_period else None,
            query_start=(
                envelope.get("query_from_time")
                or envelope.get("from_time")
            ),
            query_end=(
                envelope.get("query_to_time")
                or envelope.get("to_time")
            ),
            query_interval_basis=(
                envelope.get("query_interval_basis")
                or ("PROVIDER_QUERY_INTERVAL" if (
                    envelope.get("query_from_time") is not None
                    or envelope.get("from_time") is not None
                ) else None)
            ),
            summary={
                **(
                    dict(envelope.get("summary") or {})
                    if isinstance(envelope.get("summary"), dict)
                    else {}
                ),
                # Provider order/deal query completeness is retained as
                # diagnostic metadata only. It is not promoted to historical
                # reporting-period coverage or position/trade evidence.
                "source_collection_completeness": dict(
                    envelope.get("source_collection_completeness") or {}
                ),
            },
        )


    def _translate_activities(
        self,
        values,
    ) -> list[ActivityEvidence]:

        values = values or []

        activities: list[ActivityEvidence] = []

        for value in values:

            activities.append(

                ActivityEvidence(

                    activity_type="desktop",

                    category="platform",

                    message=TranslationAccessor.as_string(
                        value,
                        "comment",
                    ),

                    details={},
                )
            )

        return activities


# ============================================================================
# Public Exports
# ============================================================================

__all__ = [
    "BaseTranslator",
    "TranslationContext",
    "TranslationHelper",
    "TranslationAccessor",
    "TranslationPipeline",
    "DesktopTranslator",
]