"""
Personalized desktop bridge artifact generation.

This module is responsible only for rendering provider-specific bridge
artifacts from trusted server-side connection configuration.

Security properties
-------------------
- Pairing tokens are supplied only by the backend service.
- Broker credentials are never generated or embedded here.
- The browser never needs access to the pairing token.
- Template resolution is deterministic and resilient to duplicated
  ``app/app`` path construction in the calling service.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from .desktop_bridge_provisioning import (
    DesktopBridgeDefinition,
    environment_to_bridge_target,
)


# ============================================================================
# Artifact Model
# ============================================================================


@dataclass(frozen=True, slots=True)
class BridgeArtifact:
    """
    Rendered bridge artifact returned to the API layer.
    """

    filename: str
    content: bytes
    provider: str
    bridge_version: str


# ============================================================================
# Package / Template Resolution
# ============================================================================


# This file is:
#
# backend/
#   app/
#     services/
#       provider_connections/
#         bridge_artifact_generator.py
#
# Therefore:
#
# Path(__file__).resolve().parents[2]
#
# resolves to:
#
# backend/app
#
_APP_ROOT = Path(__file__).resolve().parents[2]

_DEFAULT_MT4_TEMPLATE = (
    _APP_ROOT
    / "assets"
    / "bridges"
    / "mt4"
    / "TTLBridge.mq4"
)


def _resolve_template_path(
    template_path: str | Path | None,
) -> Path:
    """
    Resolve the bridge template path safely.

    Resolution order
    ----------------
    1. Explicit template path, when supplied and valid.
    2. Explicit path with a duplicated ``app/app`` segment collapsed.
    3. Canonical MT4 template location relative to this package.

    The fallback prevents a path-construction defect in an upstream caller
    from turning into a 500 response when the canonical template exists.
    """

    # ------------------------------------------------------------------
    # Canonical package-relative template
    # ------------------------------------------------------------------

    canonical_path = _DEFAULT_MT4_TEMPLATE

    # ------------------------------------------------------------------
    # No explicit path supplied
    # ------------------------------------------------------------------

    if template_path is None:
        return canonical_path

    path = Path(template_path)

    # ------------------------------------------------------------------
    # First choice: explicit path exactly as supplied
    # ------------------------------------------------------------------

    if path.is_file():
        return path

    # ------------------------------------------------------------------
    # Repair duplicated "app/app" path construction.
    #
    # Example broken path:
    #
    # C:\PROJECTS\trading-truth-layer\backend\app\app\assets\...
    #
    # Canonical path:
    #
    # C:\PROJECTS\trading-truth-layer\backend\app\assets\...
    # ------------------------------------------------------------------

    parts = list(path.parts)

    repaired_parts: list[str] = []
    previous_part: str | None = None

    for part in parts:
        normalized = part.lower()

        if (
            previous_part is not None
            and previous_part.lower() == "app"
            and normalized == "app"
        ):
            continue

        repaired_parts.append(part)
        previous_part = part

    repaired_path = Path(*repaired_parts)

    if repaired_path.is_file():
        return repaired_path

    # ------------------------------------------------------------------
    # Final canonical package-relative fallback
    # ------------------------------------------------------------------

    if canonical_path.is_file():
        return canonical_path

    # ------------------------------------------------------------------
    # Nothing resolved.
    #
    # Return the canonical location in the exception so diagnostics point
    # to the expected repository location rather than an arbitrary caller
    # path.
    # ------------------------------------------------------------------

    raise FileNotFoundError(
        "Bridge template not found. "
        f"Expected canonical template at: {canonical_path}. "
        f"Supplied template path: {path}"
    )


# ============================================================================
# MQL4 Template Rendering
# ============================================================================


_MQL4_INPUT_REPLACEMENTS = {
    "BridgeToken": re.compile(
        r'(?m)^(\s*input\s+string\s+BridgeToken\s*=\s*)"[^"]*"\s*;'
    ),
    "BridgeURL": re.compile(
        r'(?m)^(\s*input\s+string\s+BridgeURL\s*=\s*)"[^"]*"\s*;'
    ),
    "Environment": re.compile(
        r'(?m)^(\s*input\s+string\s+Environment\s*=\s*)"[^"]*"\s*;'
    ),
    "WorkspaceId": re.compile(
        r'(?m)^(\s*input\s+string\s+WorkspaceId\s*=\s*)"[^"]*"\s*;'
    ),
    "ConnectionId": re.compile(
        r'(?m)^(\s*input\s+string\s+ConnectionId\s*=\s*)"[^"]*"\s*;'
    ),
    "ConnectionName": re.compile(
        r'(?m)^(\s*input\s+string\s+ConnectionName\s*=\s*)"[^"]*"\s*;'
    ),
}


def _normalize_bridge_environment(
    environment: str,
) -> str:
    """
    Convert the canonical TTL environment value into the MT4 bridge
    environment value.
    """

    normalized = str(
        environment or ""
    ).strip().lower()

    if normalized in {
        "live",
        "prod",
        "production",
    }:
        return "production"

    return "development"


def render_mql4_bridge(
    *,
    template: str,
    token: str,
    environment: str,
    endpoint: str,
    workspace_id: int,
    connection_id: str,
    connection_name: str = "",
) -> str:
    """
    Render a personalized MT4 bridge source file.

    The provider-native bridge receives:
    - TTL pairing token
    - TTL bridge endpoint
    - normalized TTL environment
    - exact workspace and immutable Provider Connection identity
    - a separate human-readable connection label

    No broker login/password is injected into the artifact.
    """

    normalized_token = str(
        token or ""
    ).strip()

    if not normalized_token:
        raise ValueError(
            "A non-empty pairing token is required."
        )

    normalized_endpoint = str(
        endpoint or ""
    ).strip()

    if not normalized_endpoint:
        raise ValueError(
            "A non-empty bridge endpoint is required."
        )

    normalized_environment = _normalize_bridge_environment(
        environment
    )

    values = {
        "BridgeToken": normalized_token,
        "BridgeURL": normalized_endpoint,
        "Environment": normalized_environment,
        "WorkspaceId": str(int(workspace_id)),
        "ConnectionId": str(connection_id).strip(),
        "ConnectionName": str(connection_name or "").strip() or str(connection_id).strip(),
    }

    rendered = template

    for name, pattern in _MQL4_INPUT_REPLACEMENTS.items():
        rendered, count = pattern.subn(
            lambda match: (
                f'{match.group(1)}"{values[name]}";'
            ),
            rendered,
            count=1,
        )

        if count != 1:
            # Preserve compatibility with older/custom templates that do
            # not yet expose the separate human-readable label. The
            # canonical packaged TTLBridge.mq4 includes this input.
            if name == "ConnectionName" and count == 0:
                continue
            raise ValueError(
                "MT4 bridge template is missing the expected "
                f"'{name}' input."
            )

    return rendered


# ============================================================================
# MT4 Artifact Builder
# ============================================================================


def build_mql4_artifact(
    *,
    definition: DesktopBridgeDefinition,
    template_path: str | Path | None,
    token: str,
    environment: str,
    workspace_id: int,
    connection_id: str,
    connection_name: str = "",
    endpoint_override: str | None = None,
    filename: str = "TTLBridge.mq4",
) -> BridgeArtifact:
    """
    Build a personalized MT4 bridge source artifact.

    Parameters
    ----------
    definition:
        Canonical Desktop Bridge definition for the provider.

    template_path:
        Optional explicit template path supplied by the service layer.
        When malformed or stale, the resolver falls back to the canonical
        package-relative MT4 template.

    token:
        Connection-scoped TTL pairing credential.

    environment:
        Canonical provider connection environment.

    filename:
        Artifact filename presented to the user.
    """

    # ------------------------------------------------------------------
    # Validate definition
    # ------------------------------------------------------------------

    if definition is None:
        raise ValueError(
            "A DesktopBridgeDefinition is required."
        )

    if definition.provider.strip().lower() not in {"metatrader 4", "mt4"}:
        raise ValueError(
            "The downloadable artifact builder is only supported for MT4."
        )

    # ------------------------------------------------------------------
    # Resolve provider bridge endpoint
    # ------------------------------------------------------------------

    endpoint = (
        str(endpoint_override).strip()
        if endpoint_override
        else environment_to_bridge_target(environment, definition)
    )

    if not endpoint:
        raise ValueError(
            "No bridge endpoint is configured for "
            f"'{definition.provider}' and environment "
            f"'{environment}'."
        )

    # ------------------------------------------------------------------
    # Resolve template
    # ------------------------------------------------------------------

    path = _resolve_template_path(
        template_path
    )

    if not path.is_file():
        raise FileNotFoundError(
            f"Bridge template not found: {path}"
        )

    # ------------------------------------------------------------------
    # Read source template
    # ------------------------------------------------------------------

    template = path.read_text(
        encoding="utf-8"
    )

    if not template.strip():
        raise ValueError(
            f"Bridge template is empty: {path}"
        )

    # ------------------------------------------------------------------
    # Render personalized artifact
    # ------------------------------------------------------------------

    rendered = render_mql4_bridge(
        template=template,
        token=token,
        environment=environment,
        endpoint=endpoint,
        workspace_id=workspace_id,
        connection_id=connection_id,
        connection_name=connection_name,
    )

    # ------------------------------------------------------------------
    # Validate rendered artifact
    # ------------------------------------------------------------------

    if not rendered.strip():
        raise ValueError(
            "Rendered MT4 bridge artifact is empty."
        )

    bridge_version = (
        definition.bridge_version
        or "unknown"
    )

    # ------------------------------------------------------------------
    # Return binary-safe artifact
    # ------------------------------------------------------------------

    return BridgeArtifact(
        filename=filename,
        content=rendered.encode(
            "utf-8"
        ),
        provider=definition.provider,
        bridge_version=bridge_version,
    )

# ============================================================================
# MT4 Provider Reporting Bridge Artifact Builder
# ============================================================================

_DEFAULT_MT4_REPORTING_TEMPLATE = (
    _APP_ROOT
    / "assets"
    / "bridges"
    / "mt4"
    / "TTLProviderReportingBridge.mq4"
)

_MQL4_REPORTING_INPUT_REPLACEMENTS = {
    "BridgeToken": re.compile(
        r'(?m)^(\s*input\s+string\s+BridgeToken\s*=\s*)"[^"]*"\s*;'
    ),
}


def _resolve_reporting_template_path(
    template_path: str | Path | None,
) -> Path:
    canonical_path = _DEFAULT_MT4_REPORTING_TEMPLATE
    if template_path is None:
        return canonical_path
    path = Path(template_path)
    if path.is_file():
        return path
    parts = list(path.parts)
    repaired_parts: list[str] = []
    previous_part: str | None = None
    for part in parts:
        if previous_part is not None and previous_part.lower() == "app" and part.lower() == "app":
            continue
        repaired_parts.append(part)
        previous_part = part
    repaired_path = Path(*repaired_parts)
    if repaired_path.is_file():
        return repaired_path
    if canonical_path.is_file():
        return canonical_path
    raise FileNotFoundError(
        "MT4 Provider Reporting bridge template not found. "
        f"Expected canonical template at: {canonical_path}. Supplied template path: {path}"
    )


def render_mql4_reporting_bridge(*, template: str, token: str) -> str:
    normalized_token = str(token or "").strip()
    if not normalized_token:
        raise ValueError("A non-empty MT4 Provider Connection pairing token is required.")
    pattern = _MQL4_REPORTING_INPUT_REPLACEMENTS["BridgeToken"]
    rendered, count = pattern.subn(
        lambda match: f'{match.group(1)}"{normalized_token}";',
        template,
        count=1,
    )
    if count != 1:
        raise ValueError("MT4 Provider Reporting bridge template is missing the expected 'BridgeToken' input.")
    return rendered


def build_mql4_reporting_artifact(
    *,
    token: str,
    template_path: str | Path | None = None,
    filename: str = "TTLProviderReportingBridge.mq4",
) -> BridgeArtifact:
    path = _resolve_reporting_template_path(template_path)
    template = path.read_text(encoding="utf-8")
    if not template.strip():
        raise ValueError(f"Bridge template is empty: {path}")
    rendered = render_mql4_reporting_bridge(template=template, token=token)
    if not rendered.strip():
        raise ValueError("Rendered MT4 Provider Reporting bridge artifact is empty.")
    return BridgeArtifact(
        filename=filename,
        content=rendered.encode("utf-8"),
        provider="MetaTrader 4",
        bridge_version="1.3",
    )


# ============================================================================
# MQL5 Template Rendering
# ============================================================================

_DEFAULT_MT5_TEMPLATE = (
    _APP_ROOT / "assets" / "bridges" / "mt5" / "TTLBridge.mq5"
)

_MQL5_INPUT_REPLACEMENTS = {
    name: re.compile(
        rf'(?m)^(\\s*input\\s+string\\s+{name}\\s*=\\s*)"[^"]*"\\s*;'
    )
    for name in (
        "BridgeURL", "Environment", "BridgeToken",
        "WorkspaceId", "ConnectionId", "ConnectionName",
    )
}


def _mql5_string(value: str) -> str:
    return str(value).replace("\\\\", "\\\\\\\\").replace('"', '\\\\"')


def render_mql5_bridge(
    *,
    template: str,
    token: str,
    environment: str,
    endpoint: str,
    workspace_id: int,
    connection_id: str,
    connection_name: str = "",
) -> str:
    """Render a connection-specific MQL5 EA without broker credentials."""
    values = {
        "BridgeURL": endpoint,
        "Environment": _normalize_bridge_environment(environment),
        "BridgeToken": token,
        "WorkspaceId": str(int(workspace_id)),
        "ConnectionId": connection_id,
        "ConnectionName": connection_name or connection_id,
    }
    for name, pattern in _MQL5_INPUT_REPLACEMENTS.items():
        rendered, count = pattern.subn(
            lambda match, value=values[name]: f'{match.group(1)}"{_mql5_string(value)}";',
            template,
            count=1,
        )
        if count != 1:
            raise ValueError(f"MQL5 bridge template is missing the expected '{name}' input.")
        template = rendered
    return template


def build_mql5_artifact(
    *,
    definition: DesktopBridgeDefinition,
    template_path: str | Path | None,
    token: str,
    environment: str,
    workspace_id: int,
    connection_id: str,
    connection_name: str = "",
    endpoint_override: str | None = None,
    filename: str = "TTLBridge.mq5",
) -> BridgeArtifact:
    if definition is None or definition.provider.strip().lower() not in {"metatrader 5", "mt5"}:
        raise ValueError("The MQL5 artifact builder is only supported for MetaTrader 5.")
    if not str(token or "").strip():
        raise ValueError("A non-empty MT5 pairing token is required.")
    endpoint = str(endpoint_override or "").strip()
    if not endpoint:
        raise ValueError("A public MT5 bridge endpoint is required.")
    path = Path(template_path) if template_path else _DEFAULT_MT5_TEMPLATE
    if not path.is_file() and _DEFAULT_MT5_TEMPLATE.is_file():
        path = _DEFAULT_MT5_TEMPLATE
    if not path.is_file():
        raise FileNotFoundError(f"MT5 bridge template not found: {path}")
    template = path.read_text(encoding="utf-8")
    rendered = render_mql5_bridge(
        template=template, token=token, environment=environment,
        endpoint=endpoint, workspace_id=workspace_id,
        connection_id=connection_id, connection_name=connection_name,
    )
    if not rendered.strip():
        raise ValueError("Rendered MT5 bridge artifact is empty.")
    return BridgeArtifact(
        filename=filename, content=rendered.encode("utf-8"),
        provider=definition.provider, bridge_version=definition.bridge_version or "unknown",
    )
