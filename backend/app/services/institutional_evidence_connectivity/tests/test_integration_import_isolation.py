"""Regression tests for side-effect-free imports of IEC institutional adapters."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import unittest


class IECIntegrationImportIsolationTests(unittest.TestCase):
    def test_institutional_api_and_factory_import_without_loading_mt5_adapter(self):
        backend_root = Path(__file__).resolve().parents[4]
        env = os.environ.copy()
        existing_pythonpath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(backend_root), existing_pythonpath) if part
        )
        script = r'''
import sys
import app.services.institutional_evidence_connectivity.integrations.institutional_api
assert "app.services.institutional_evidence_connectivity.integrations.scoped_mt5_deals" not in sys.modules
assert "app.services.institutional_evidence_connectivity.integrations.factory" not in sys.modules
import app.services.institutional_evidence_connectivity.integrations.factory
assert "app.services.institutional_evidence_connectivity.integrations.scoped_mt5_deals" not in sys.modules
'''
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=backend_root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            0,
            msg=(
                "IEC imports unexpectedly loaded the MT5 adapter or failed: "
                f"stdout={completed.stdout!r}; stderr={completed.stderr!r}"
            ),
        )


if __name__ == "__main__":
    unittest.main()
