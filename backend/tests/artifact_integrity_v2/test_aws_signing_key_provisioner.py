from __future__ import annotations

import sys
from types import SimpleNamespace

from tools.artifact_integrity import provision_aws_signing_key as provisioner


def test_secret_names_encode_ttl_key_ids_with_colons() -> None:
    name = provisioner._secret_name(
        "ttl/prod/artifact-integrity/keys",
        "ttl:artifact-integrity:key-01",
        "encrypted-private-key-pem",
    )
    assert name.startswith("ttl/prod/artifact-integrity/keys/")
    assert ":" not in name
    assert name.endswith("/encrypted-private-key-pem")


def test_list_active_key_does_not_require_aws_settings_or_boto3(monkeypatch, capsys) -> None:
    class FakeSession:
        def rollback(self) -> None:
            pass

        def close(self) -> None:
            pass

    class FakeEngine:
        def dispose(self) -> None:
            pass

    monkeypatch.setattr(sys, "argv", ["provision_aws_signing_key", "--list-active-key"])
    monkeypatch.setattr(provisioner, "_connect_admin_session", lambda: (FakeEngine(), FakeSession()))
    monkeypatch.setattr(provisioner, "_active_key_records", lambda session: [])

    assert provisioner.main() == 0
    assert "active_key_count: 0" in capsys.readouterr().out
