from __future__ import annotations

"""Sierra Chart provider-report acquisition source.

This source is deliberately on the Provider Reporting side of TTL. It reads
provider-generated Sierra Chart Trade Activity Log report artifacts (the files
created through Trade Activity Log -> File -> Save Log As / Export) and does
not call the Desktop Trading Engine, DTC, or a second credential store.
"""

from dataclasses import dataclass
import os
import re
from pathlib import Path
import string
from typing import Any, Iterable, Mapping

from ...exceptions import ReportingAcquisitionError
from ...models import AcquisitionMethod, ArtifactFormat, ReportDefinition, ReportRequest


_REPORT_PATH_KEYS = (
    "report_artifact_path", "report_path", "sierra_report_path", "trade_activity_report_path"
)
_REPORT_DIR_KEYS = (
    "report_artifact_dir", "report_dir", "sierra_report_dir", "saved_trade_activity_dir",
)
_DATA_DIR_KEYS = (
    "data_files_folder", "data_files_path", "data_directory", "data_folder", "data_path",
    "sierra_data_folder", "sierra_data_path", "sierra_chart_data_folder", "sierra_chart_data_path",
)
_INSTALL_DIR_KEYS = (
    "installation_path", "install_path", "sierra_installation_path", "sierra_install_path",
    "sierra_chart_installation_path", "sierra_chart_install_path", "sierra_chart_path",
)
_TRADE_ACTIVITY_DIR_KEYS = (
    "trade_activity_logs_folder", "trade_activity_logs_path", "trade_activity_folder",
    "trade_activity_logs_folder_path", "sierra_trade_activity_logs_folder",
)

_SIERRA_ROOT_ENV_KEYS = (
    "TTL_SIERRA_DATA_FILES_FOLDER", "TTL_SIERRA_DATA_PATH", "SIERRA_CHART_DATA_FILES_FOLDER",
    "SIERRA_CHART_DATA_PATH", "SIERRA_CHART_DATA_FILES_FOLDER_PATH",
)
_SIERRA_INSTALL_ENV_KEYS = (
    "TTL_SIERRA_INSTALLATION_PATH", "TTL_SIERRA_INSTALL_PATH", "SIERRA_CHART_INSTALLATION_PATH",
    "SIERRA_CHART_INSTALL_PATH",
)
_DEFAULT_DIR_ENV = "TTL_SIERRA_SAVED_TRADE_ACTIVITY_DIR"
_DEFAULT_PATH_ENV = "TTL_SIERRA_REPORT_PATH"
_DEFAULT_LOG_DIR_ENV = "TTL_SIERRA_TRADE_ACTIVITY_LOGS_FOLDER"
_SUPPORTED_SUFFIXES = {".txt", ".csv", ".tsv"}
_MAX_DEFAULT_BYTES = 25 * 1024 * 1024
_PREVIEW_BYTES = 96 * 1024

# User-confirmed Sierra Chart Provider Reporting server routing. This is kept
# separate from the Desktop Trading Engine DTC endpoint.
_SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE = {
    "ORDER": "197.250.51.239",
    "POSITION": "197.250.226.172",
    "BALANCE": "197.250.226.172",
    "FEE_COMMISSION": "197.250.226.172",
    "ADJUSTMENT": "197.250.226.172",
    "EXECUTION": "127.0.0.1",
    "TRADE": "127.0.0.1",
    "CUSTOM": "127.0.0.1",
}


def _reporting_server_for_report_id(report_id: Any) -> str | None:
    """Return a single validated server only for homogeneous report surfaces."""
    report = str(report_id or "").strip().lower()
    if report == "sierra_order_fills":
        return _SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE["EXECUTION"]
    if report == "sierra_trades":
        return _SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE["TRADE"]
    if report in {
        "sierra_trade_statistics",
        "sierra_trade_statistics_charts",
        "sierra_period_trade_statistics",
        "sierra_account_statistics",
    }:
        return _SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE["CUSTOM"]
    return None


@dataclass(frozen=True, slots=True)
class SierraChartReportSourceConfig:
    report_path: str | None = None
    report_directory: str | None = None
    data_directory: str | None = None
    installation_directory: str | None = None
    trade_activity_logs_directory: str | None = None
    max_bytes: int = _MAX_DEFAULT_BYTES


class SierraChartReportSource:
    PROVIDER_ID = "sierra_chart"
    SOURCE_KIND = "AUTHENTICATED_SIERRA_PROVIDER_REPORT_EXPORT"
    SOURCE_AUTHORITY = "PROVIDER_REPORT"

    _REPORT_TOKENS = {
        "sierra_trade_activity_log": ("tradeactivity", "trade_activity", "activity"),
        "sierra_order_fills": ("orderfills", "order_fills", "fills", "fill"),
        "sierra_trade_statistics": ("tradestatistics", "trade_statistics", "statistics"),
        "sierra_trade_statistics_charts": (
            "tradestatisticsforcharts", "trade_statistics_for_charts", "chartstats", "chart_statistics"
        ),
        "sierra_account_statistics": ("accountstatistics", "account_statistics", "accountstats"),
        "sierra_trades": ("trades", "trade_log", "trade_results"),
        "sierra_period_trade_statistics": ("periodtradestatistics", "period_trade_statistics", "periodstats", "period_stats"),
    }

    _SURFACE_SIGNATURES = {
        "sierra_trade_activity_log": {
            "activity type", "date-time", "transdatetime", "symbol", "internal order id", "service order id",
            "order type", "quantity", "buy sell", "fill price", "filled quantity", "order status",
            "trade account", "position quantity", "fill execution service id", "account balance",
        },
        "sierra_order_fills": {
            "activity type", "symbol", "fill price", "filled quantity", "trade account",
            "fill execution service id", "internal order id", "service order id",
        },
        "sierra_trade_statistics": {
            "all trades", "long trades", "short trades", "daily trades", "total trades",
            "percent profitable", "total commissions", "highest price during positions",
            "lowest price during positions", "profit factor", "closed trades profit/loss",
        },
        "sierra_trade_statistics_charts": {
            "symbol", "chart", "daily p/l", "open p/l", "open quantity", "closed p/l",
            "daily net p/l", "last trade p/l", "last price used", "order fills start date-time",
        },
        "sierra_account_statistics": {
            "symbol", "account", "daily profit/loss", "open profit/loss", "net profit/loss",
            "profit/loss", "total trades", "total flattoflat trades", "total quantity filled",
        },
        "sierra_trades": {
            "symbol", "trade type", "entry date time", "exit date time", "entry price",
            "exit price", "trade quantity", "profit/loss", "commission", "duration",
            "open position quantity", "close position quantity", "maximum open profit",
            "maximum open loss", "entry efficiency", "exit efficiency", "total efficiency",
        },
        "sierra_period_trade_statistics": {
            "period", "net p/l", "running p/l", "total profit", "total loss", "num trades",
            "% winners", "avg trade", "avg winner", "avg loser", "largest winner",
            "largest loser", "drawdown", "runup", "equity peak", "equity valley",
        },
    }

    def __init__(self, config: SierraChartReportSourceConfig | None = None) -> None:
        self.config = config or SierraChartReportSourceConfig()

    @classmethod
    def from_connection(cls, connection: Any, request: ReportRequest | None = None) -> "SierraChartReportSource":
        configuration = getattr(connection, "configuration", {}) or {}
        if not isinstance(configuration, Mapping):
            configuration = {}
        credentials = configuration.get("credentials", {})
        if not isinstance(credentials, Mapping):
            credentials = {}
        parameters = getattr(request, "parameters", {}) if request is not None else {}
        if not isinstance(parameters, Mapping):
            parameters = {}

        report_path = cls._first_non_empty(
            parameters.get("artifact_path"), parameters.get("report_artifact_path"), parameters.get("report_path"),
            *(credentials.get(key) for key in _REPORT_PATH_KEYS),
            *(configuration.get(key) for key in _REPORT_PATH_KEYS),
            os.getenv(_DEFAULT_PATH_ENV),
        )
        report_directory = cls._first_non_empty(
            parameters.get("artifact_dir"), parameters.get("report_artifact_dir"), parameters.get("report_dir"),
            *(credentials.get(key) for key in _REPORT_DIR_KEYS),
            *(configuration.get(key) for key in _REPORT_DIR_KEYS),
            os.getenv(_DEFAULT_DIR_ENV),
        )
        data_directory = cls._first_non_empty(
            parameters.get("data_files_folder"), parameters.get("data_files_path"), parameters.get("data_directory"),
            *(credentials.get(key) for key in _DATA_DIR_KEYS),
            *(configuration.get(key) for key in _DATA_DIR_KEYS),
            *(os.getenv(key) for key in _SIERRA_ROOT_ENV_KEYS),
        )
        installation_directory = cls._first_non_empty(
            parameters.get("installation_path"), parameters.get("install_path"),
            *(credentials.get(key) for key in _INSTALL_DIR_KEYS),
            *(configuration.get(key) for key in _INSTALL_DIR_KEYS),
            *(os.getenv(key) for key in _SIERRA_INSTALL_ENV_KEYS),
        )
        trade_activity_logs_directory = cls._first_non_empty(
            parameters.get("trade_activity_logs_folder"), parameters.get("trade_activity_logs_path"),
            *(credentials.get(key) for key in _TRADE_ACTIVITY_DIR_KEYS),
            *(configuration.get(key) for key in _TRADE_ACTIVITY_DIR_KEYS),
            os.getenv(_DEFAULT_LOG_DIR_ENV),
        )
        try:
            max_bytes = int(parameters.get("max_report_bytes") or _MAX_DEFAULT_BYTES)
        except (TypeError, ValueError):
            max_bytes = _MAX_DEFAULT_BYTES
        if max_bytes <= 0:
            max_bytes = _MAX_DEFAULT_BYTES

        return cls(SierraChartReportSourceConfig(
            report_path=report_path,
            report_directory=report_directory,
            data_directory=data_directory,
            installation_directory=installation_directory,
            trade_activity_logs_directory=trade_activity_logs_directory,
            max_bytes=max_bytes,
        ))

    def acquire(self, *, request: ReportRequest, connection: Any, report: ReportDefinition) -> dict[str, Any]:
        if request.acquisition_method is not AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT:
            raise ReportingAcquisitionError(
                "Sierra Chart report source requires AUTHENTICATED_PROVIDER_REPORT."
            )

        path, resolution, detected_surface = self._resolve_artifact_path(request=request, report=report)
        content = self._read_artifact(path)
        configured_account = request.account_id or self._connection_account_id(connection)
        suffix = path.suffix.lower()
        mime_type = ArtifactFormat.CSV.value if suffix in {".csv", ".tsv"} else ArtifactFormat.TEXT.value
        environment = self._connection_environment(connection)
        connection_context = self._connection_report_context(connection)

        metadata = {
            "source_kind": self.SOURCE_KIND,
            "source_authority": self.SOURCE_AUTHORITY,
            "provider_generated_artifact": True,
            "direct_from_authenticated_account": True,
            "user_mediated": False,
            "report_id": request.report_id,
            "artifact_path": str(path),
            "artifact_resolution": resolution,
            "provider_report_format": "SIERRA_CHART_SAVED_TRADE_ACTIVITY_TEXT",
            "provider_report_tab": request.report_id,
            "detected_report_surface": detected_surface,
            "environment": environment,
            "account_environment": environment,
            "account_state": environment,
            "account_id_source": "canonical_provider_connection",
            # Preserve the validated Sierra reporting-server routing on the
            # immutable artifact. The adapter will apply the appropriate value
            # per evidence type for mixed Trade Activity exports.
            "reporting_broker_server_map": dict(_SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE),
            "reporting_server_context_source": "validated_sierra_reporting_context",
        }
        for key, value in connection_context.items():
            if metadata.get(key) in (None, "") and value not in (None, ""):
                metadata[key] = value

        # Do not let the Desktop/DTC connection endpoint become the report-level
        # broker/server for a mixed Trade Activity artifact. Homogeneous report
        # surfaces have a validated single server context; mixed Trade Activity
        # rows are resolved later by the provider report adapter per evidence type.
        report_server = _reporting_server_for_report_id(request.report_id)
        if report_server:
            metadata["broker_server"] = report_server
            metadata["server_name"] = report_server
            metadata["reporting_broker_server"] = report_server
        elif request.report_id == "sierra_trade_activity_log":
            metadata.pop("broker_server", None)
            metadata.pop("server_name", None)

        return {
            "content": content,
            "filename": path.name,
            "mime_type": mime_type,
            "provider_account_id": str(configured_account) if configured_account not in (None, "") else None,
            "metadata": metadata,
        }

    def _resolve_artifact_path(self, *, request: ReportRequest, report: ReportDefinition) -> tuple[Path, str, str]:
        if self.config.report_path:
            path = self._normalize_path(self.config.report_path)
            if not path.is_file():
                raise ReportingAcquisitionError(f"Configured Sierra Chart report artifact does not exist: {path}")
            self._validate_extension(path)
            detected = self._detect_report_surface(path)
            self._validate_surface(request.report_id, detected, path)
            return path, "explicit_report_path", detected or "unknown"

        # Explicitly configured directories first.
        explicit_dirs = self._unique_paths(self.config.report_directory)
        path, diagnostic, detected = self._find_in_directories(explicit_dirs, request=request, strict=True)
        if path is not None:
            return path, diagnostic, detected

        # Sierra's own SavedTradeActivity directory is rooted from the program
        # installation path for File -> Save Log As / Export.
        installation_roots = self._unique_paths(self.config.installation_directory)
        derived = self._derive_saved_trade_activity_dirs(installation_roots)
        path, diagnostic, detected = self._find_in_directories(derived, request=request, strict=True)
        if path is not None:
            return path, diagnostic, detected

        # Some environments expose a configured data directory. Search its
        # SavedTradeActivity child only when explicitly configured.
        configured_data_dirs = self._unique_paths(self.config.data_directory)
        data_derived = self._derive_saved_trade_activity_dirs(configured_data_dirs)
        path, diagnostic, detected = self._find_in_directories(data_derived, request=request, strict=True)
        if path is not None:
            return path, diagnostic, detected

        # Common Windows installations. We intentionally do not scan the entire
        # machine; only exact SierraChart roots are considered.
        default_roots = self._default_windows_installation_roots()
        default_dirs = self._derive_saved_trade_activity_dirs(default_roots)
        path, diagnostic, detected = self._find_in_directories(default_dirs, request=request, strict=False)
        if path is not None:
            return path, diagnostic, detected

        searched = []
        for item in (*explicit_dirs, *derived, *configured_data_dirs, *data_derived, *default_dirs):
            if str(item) not in searched:
                searched.append(str(item))
        searched_text = "\n  - ".join(searched) or "  (none)"
        raise ReportingAcquisitionError(
            "No Sierra Chart provider-generated report artifact was found.\n"
            f"Report: {request.report_id}\n"
            "Sierra's Trade Activity Log can save the selected tab as a tab-delimited text file.\n"
            "Searched directories:\n"
            f"  - {searched_text}\n"
            "Expected file types: .txt, .csv, or .tsv.\n"
            "Use Trade -> Trade Activity Log, select the required tab, then File -> Save Log As.\n"
            "The resolver also identifies the tab from report content, so the filename does not need to follow a TTL naming convention."
        )

    def _find_in_directories(self, directories: Iterable[Path], *, request: ReportRequest, strict: bool) -> tuple[Path | None, str, str]:
        existing = [p for p in self._unique_paths(*directories) if p.is_dir()]
        if not existing:
            return None, "", ""

        candidates: list[tuple[int, float, Path, str]] = []
        for directory in existing:
            for candidate in self._iter_report_files(directory):
                try:
                    stat = candidate.stat()
                    if stat.st_size <= 0 or stat.st_size > self.config.max_bytes:
                        continue
                except OSError:
                    continue
                detected = self._detect_report_surface(candidate)
                name_score = self._filename_score(request.report_id, candidate)
                surface_score = 100 if detected == request.report_id else 0
                if request.report_id == "sierra_order_fills" and detected == "sierra_trade_activity_log":
                    surface_score = 85
                if detected:
                    candidates.append((surface_score + name_score, stat.st_mtime, candidate, detected))

        if not candidates:
            return None, "", ""

        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        top = candidates[0]
        top_score = top[0]
        competing = [item for item in candidates[1:] if item[0] == top_score and abs(item[1] - top[1]) <= 2.0]
        if competing:
            # An explicit directory with multiple equally plausible artifacts is
            # ambiguous. Do not silently select a different account/tab.
            if strict or len(candidates) > 1:
                return None, "", ""
        return top[2], f"content_aware_scan:{top[2].parent}", top[3]

    @classmethod
    def _detect_report_surface(cls, path: Path) -> str | None:
        try:
            raw = path.read_bytes()[:_PREVIEW_BYTES]
        except OSError:
            return None
        text = raw.decode("utf-8-sig", errors="replace")
        lines = [line for line in text.splitlines() if line.strip()]
        if not lines:
            return None

        # Prefer the first strongly structured row. Sierra's saved files are
        # tab-delimited and their headers may be camel-case (TradeActivity) or
        # spaced (Trade Activity) depending on the report surface/version.
        def norm_tokens(line: str) -> set[str]:
            raw_line = line.replace("\ufeff", "")
            parts = re.split(r"\t+|\|+|,+", raw_line)
            tokens: set[str] = set()
            for part in parts:
                value = part.strip().lower()
                value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", value)
                value = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", value)
                value = " ".join(value.split())
                tokens.add(value)
                tokens.add(value.replace(" ", ""))
            return tokens

        scores: dict[str, int] = {}
        for line in lines[:80]:
            tokens = norm_tokens(line)
            for report_id, signatures in cls._SURFACE_SIGNATURES.items():
                score = sum(1 for sig in signatures if sig in tokens or sig.replace(" ", "") in tokens)
                if score:
                    scores[report_id] = max(scores.get(report_id, 0), score)

        if not scores:
            # Period Trade Stats is a provider-valid saved surface even when the
            # current filter selection yields a header-only artifact. Detect the
            # surface from its distinctive first header columns so acquisition is
            # not incorrectly reported as "artifact not found".
            joined = " ".join(
                token
                for line in lines[:3]
                for token in norm_tokens(line)
            )
            period_hints = {
                "period",
                "net p/l",
                "running p/l",
                "num trades",
                "% winners",
                "equity peak",
                "equity valley",
            }
            if sum(1 for hint in period_hints if hint in joined) >= 4:
                return "sierra_period_trade_statistics"
            return None

        # Trade Activity and Order Fills are intentionally one source surface;
        # Order Fills is the provider activity export filtered to Fills.
        if scores.get("sierra_trade_activity_log", 0) >= 4:
            return "sierra_trade_activity_log"
        return max(scores.items(), key=lambda item: item[1])[0]

    @classmethod
    def _normalize_header_line(cls, line: str) -> str:
        line = line.replace("\ufeff", "").replace("\r", "")
        line = line.lower()
        line = line.replace("–", "-").replace("—", "-")
        return " ".join(line.split())

    @classmethod
    def _filename_score(cls, report_id: str, path: Path) -> int:
        name = cls._normalize_filename(path.stem)
        return sum(1 for token in cls._REPORT_TOKENS.get(report_id, ()) if cls._normalize_filename(token) in name)

    @classmethod
    def _validate_surface(cls, requested: str, detected: str | None, path: Path) -> None:
        if detected is None:
            return
        if detected == requested:
            return
        if requested == "sierra_order_fills" and detected == "sierra_trade_activity_log":
            return
        raise ReportingAcquisitionError(
            f"Sierra Chart report surface mismatch for {path}: requested={requested}, detected={detected}."
        )

    @classmethod
    def _derive_saved_trade_activity_dirs(cls, roots: Iterable[Path]) -> list[Path]:
        result: list[Path] = []
        for root in cls._unique_paths(*roots):
            result.extend(cls._unique_paths(
                root / "SavedTradeActivity",
                root / "Data" / "SavedTradeActivity",
            ))
            if root.name.lower() == "data":
                result.append(root / "SavedTradeActivity")
                result.append(root.parent / "SavedTradeActivity")
        return cls._unique_paths(*result)

    @staticmethod
    def _default_windows_installation_roots() -> list[Path]:
        if os.name != "nt":
            return []
        roots: list[Path] = []
        drives: list[str] = []
        for env_name in ("SystemDrive", "HOMEDRIVE"):
            value = os.getenv(env_name)
            if value:
                drives.append(value)
        for letter in string.ascii_uppercase:
            drive = f"{letter}:\\"
            try:
                if Path(drive).exists():
                    drives.append(drive)
            except OSError:
                continue
        for drive in dict.fromkeys(drives):
            root = Path(drive) / "SierraChart"
            if root.is_dir():
                roots.append(root)
        return roots

    @staticmethod
    def _iter_report_files(directory: Path) -> Iterable[Path]:
        try:
            for path in directory.iterdir():
                if path.is_file() and path.suffix.lower() in _SUPPORTED_SUFFIXES:
                    yield path
        except OSError:
            return

    @staticmethod
    def _read_artifact(path: Path) -> bytes:
        try:
            size = path.stat().st_size
            if size <= 0:
                raise ReportingAcquisitionError(f"Sierra Chart report artifact is empty: {path}")
            if size > _MAX_DEFAULT_BYTES:
                raise ReportingAcquisitionError(
                    f"Sierra Chart report artifact exceeds the configured default limit of {_MAX_DEFAULT_BYTES} bytes: {path}"
                )
            content = path.read_bytes()
        except OSError as exc:
            raise ReportingAcquisitionError(f"Unable to read Sierra Chart report artifact {path}: {exc}") from exc
        if not content:
            raise ReportingAcquisitionError(f"Sierra Chart report artifact is empty: {path}")
        return content

    @staticmethod
    def _validate_extension(path: Path) -> None:
        if path.suffix.lower() not in _SUPPORTED_SUFFIXES:
            raise ReportingAcquisitionError(
                f"Unsupported Sierra Chart report artifact format: {path.suffix or '<no extension>'}."
            )

    @staticmethod
    def _connection_report_context(connection: Any) -> dict[str, str]:
        """Expose already-persisted ProviderConnection context on the artifact."""
        configuration = getattr(connection, "configuration", {}) or {}
        if not isinstance(configuration, Mapping):
            configuration = {}
        credentials = configuration.get("credentials", {})
        if not isinstance(credentials, Mapping):
            credentials = {}

        result: dict[str, str] = {}
        candidates = {
            # Never promote a descriptive server_name into broker_server.
            "broker_server": ("broker_server", "server"),
            "server_name": ("server_name",),
            "account_name": ("account_name", "broker_account_name"),
            "account_currency": ("account_currency", "currency"),
            "currency": ("currency", "account_currency"),
            "username": ("username", "user_name", "user"),
        }

        for target, keys in candidates.items():
            for key in keys:
                value = credentials.get(key)
                if value in (None, ""):
                    value = configuration.get(key)
                if value not in (None, ""):
                    result[target] = str(value).strip()
                    break

        return result

    @staticmethod
    def _connection_account_id(connection: Any) -> str | None:
        configuration = getattr(connection, "configuration", {}) or {}
        if not isinstance(configuration, Mapping):
            return None
        credentials = configuration.get("credentials", {})
        if not isinstance(credentials, Mapping):
            credentials = {}
        for key in ("account_id", "account", "account_number", "trade_account", "trading_account", "login"):
            for source in (configuration, credentials):
                value = source.get(key)
                if value not in (None, ""):
                    return str(value)
        return None

    @staticmethod
    def _connection_environment(connection: Any) -> str | None:
        value = getattr(connection, "environment", None)
        value = getattr(value, "value", value)
        text = str(value or "").strip().lower()
        if not text:
            return None
        if text in {"production", "prod"}:
            return "live"
        if text in {"paper", "sandbox", "test", "testing", "simulation"}:
            return "demo"
        return text

    @staticmethod
    def _first_non_empty(*values: Any) -> str | None:
        for value in values:
            if value in (None, ""):
                continue
            text = str(value).strip()
            if text:
                return text
        return None

    @staticmethod
    def _normalize_path(value: str) -> Path:
        return Path(value).expanduser().resolve()

    @classmethod
    def _unique_paths(cls, *values: Any) -> list[Path]:
        result: list[Path] = []
        seen: set[str] = set()
        for value in values:
            if value in (None, ""):
                continue
            try:
                path = value if isinstance(value, Path) else cls._normalize_path(str(value))
            except (OSError, RuntimeError, ValueError):
                continue
            key = str(path).lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(path)
        return result

    @staticmethod
    def _normalize_filename(value: str) -> str:
        text = str(value or "").strip().lower()
        for char in ("-", "_", " ", "."):
            text = text.replace(char, "")
        return text


def acquire_sierra_chart_provider_report(*, request: ReportRequest, connection: Any, report: ReportDefinition) -> dict[str, Any]:
    source = SierraChartReportSource.from_connection(connection, request=request)
    return source.acquire(request=request, connection=connection, report=report)


__all__ = [
    "SierraChartReportSource",
    "SierraChartReportSourceConfig",
    "acquire_sierra_chart_provider_report",
]
