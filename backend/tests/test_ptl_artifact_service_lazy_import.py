from __future__ import annotations

import subprocess
import sys
import textwrap

import importlib


def test_ptl_services_package_defers_artifact_service_until_export_requested():
    script = textwrap.dedent(
        """
        import importlib
        import sys

        package = importlib.import_module(
            "app.services.public_trust_layer_v2.services"
        )
        module_name = (
            "app.services.public_trust_layer_v2.services.artifact_service"
        )

        assert module_name not in sys.modules
        assert "reportlab" not in sys.modules

        # Resolving the documented package-level export remains compatible.
        service = package.__getattr__("create_artifact")

        assert callable(service)
        assert module_name in sys.modules
        assert "reportlab" in sys.modules
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        "Fresh-process PTL lazy-import contract failed.\n"
        f"stdout:\n{result.stdout}\n"
        f"stderr:\n{result.stderr}"
    )


def test_ptl_artifact_exception_types_are_shared_by_service_and_lightweight_module():
    errors = importlib.import_module(
        "app.services.public_trust_layer_v2.services.artifact_errors"
    )
    service = importlib.import_module(
        "app.services.public_trust_layer_v2.services.artifact_service"
    )

    for name in (
        "PTLArtifactNotFound",
        "PTLArtifactConflict",
        "PTLArtifactValidationError",
        "PTLArtifactSourceUnavailable",
    ):
        assert getattr(errors, name) is getattr(service, name)
