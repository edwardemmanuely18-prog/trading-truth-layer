from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _run_isolated_python(source: str) -> subprocess.CompletedProcess[str]:
    # These are import-boundary checks, not database integration tests. Give
    # each child process an isolated in-memory SQLite URL so importing the
    # module-level SQLAlchemy engine never depends on a developer's .env,
    # Neon URL, or Render configuration.
    env = os.environ.copy()
    env.pop("TTL_SETTINGS_ENV_FILE", None)
    env["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
    env["TTL_DATABASE_SERVICE"] = "api"

    return subprocess.run(
        [sys.executable, "-c", source],
        cwd=BACKEND_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def test_workspace_settings_router_does_not_eagerly_import_data_governance_runtime():
    result = _run_isolated_python(
        """
import sys
from app.api.routes import workspace_settings_v2

# The package initializer and record-path resolver are shared by
# existing claim-snapshot classification context (claim_service ->
# claim_snapshot_context). That core cross-domain dependency must remain
# available. The Settings router must not eagerly load the DG service or
# source-acquisition readers when no DG endpoint is invoked.
assert "app.services.data_governance_v2" in sys.modules
assert "app.services.data_governance_v2.claim_snapshot_context" in sys.modules
assert "app.services.data_governance_v2.record_path" in sys.modules

for module_name in (
    "app.services.data_governance_v2.service",
    "app.services.data_governance_v2.source_acquisition",
    "app.services.data_governance_v2.support_acquisition",
):
    assert module_name not in sys.modules, (
        f"Data Governance runtime module loaded during Settings router import: {module_name}"
    )

assert hasattr(workspace_settings_v2, "router")
"""
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_data_governance_package_exports_remain_backward_compatible_and_lazy():
    result = _run_isolated_python(
        """
import sys
from app.services.data_governance_v2 import (
    DataGovernanceConflict,
    DataGovernanceNotFound,
    DataGovernanceSourceContextError,
    get_data_governance_overview,
    get_workspace_source_record_page,
)

assert isinstance(DataGovernanceConflict, type)
assert isinstance(DataGovernanceNotFound, type)
assert isinstance(DataGovernanceSourceContextError, type)
assert callable(get_data_governance_overview)
assert callable(get_workspace_source_record_page)

assert "app.services.data_governance_v2.service" in sys.modules
assert "app.services.data_governance_v2.source_acquisition" in sys.modules
assert "app.services.data_governance_v2.support_acquisition" not in sys.modules
"""
    )

    assert result.returncode == 0, result.stdout + result.stderr
