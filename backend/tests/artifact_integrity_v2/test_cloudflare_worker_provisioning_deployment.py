from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))
_SPEC = importlib.util.spec_from_file_location(
    "ttl_provision_cloudflare_signing_key_under_test",
    _BACKEND_ROOT / "tools" / "artifact_integrity" / "provision_cloudflare_signing_key.py",
)
provisioner = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = provisioner
_SPEC.loader.exec_module(provisioner)


def test_latest_worker_version_selects_highest_number(monkeypatch):
    monkeypatch.setattr(
        provisioner,
        "_cf_request",
        lambda *_args, **_kwargs: {
            "result": {
                "items": [
                    {"id": "version-old", "number": 8},
                    {"id": "version-new", "number": 10},
                    {"id": "version-mid", "number": 9},
                ]
            }
        },
    )
    assert provisioner._latest_worker_version("/scripts/x/secrets", "token") == {
        "id": "version-new",
        "number": 10,
    }


def test_latest_worker_version_requires_number_after_baseline(monkeypatch):
    monkeypatch.setattr(
        provisioner,
        "_cf_request",
        lambda *_args, **_kwargs: {"result": {"items": [{"id": "version-10", "number": 10}]}},
    )
    try:
        provisioner._latest_worker_version("/scripts/x/secrets", "token", after_number=10)
    except RuntimeError as exc:
        assert "did not create a new Worker version" in str(exc)
    else:
        raise AssertionError("expected a missing-new-version failure")


def test_worker_version_info_returns_only_binding_names_types_and_etag(monkeypatch):
    monkeypatch.setattr(
        provisioner,
        "_cf_request",
        lambda *_args, **_kwargs: {
            "result": {
                "resources": {
                    "script": {"etag": "script-etag"},
                    "bindings": [
                        {"name": "TTL_ED25519_PRIVATE_KEY", "type": "secret_key", "algorithm": {"name": "Ed25519"}, "format": "pkcs8", "usages": ["sign"]},
                        {"name": "TTL_ED25519_KEY_ID", "type": "secret_text", "text": "must-not-be-returned"},
                    ],
                }
            }
        },
    )
    info = provisioner._worker_version_info("/scripts/x/secrets", "token", "version-1")
    assert info == {
        "script_etag": "script-etag",
        "binding_types": {
            "TTL_ED25519_PRIVATE_KEY": "secret_key",
            "TTL_ED25519_KEY_ID": "secret_text",
        },
        "binding_metadata": {
            "TTL_ED25519_PRIVATE_KEY": {
                "algorithm": {"name": "Ed25519"},
                "format": "pkcs8",
                "usages": ["sign"],
            },
            "TTL_ED25519_KEY_ID": {},
        },
    }


def test_signer_binding_contract_requires_all_three_exact_types():
    provisioner._assert_worker_signer_bindings(
        {
            "binding_types": {
                "TTL_ED25519_PRIVATE_KEY": "secret_key",
                "TTL_ED25519_KEY_ID": "secret_text",
                "TTL_SIGNING_SERVICE_TOKEN": "secret_text",
            },
            "binding_metadata": {
                "TTL_ED25519_PRIVATE_KEY": {
                    "algorithm": {"name": "Ed25519"},
                    "format": "pkcs8",
                    "usages": ["sign"],
                }
            },
        }
    )
    try:
        provisioner._assert_worker_signer_bindings(
            {"binding_types": {"TTL_ED25519_PRIVATE_KEY": "secret_text"}}
        )
    except RuntimeError as exc:
        assert "missing one or more expected TTL signer bindings" in str(exc)
    else:
        raise AssertionError("expected signer binding contract failure")


def test_cleanup_version_must_contain_no_ttl_signer_bindings():
    provisioner._assert_no_worker_signer_bindings({"binding_types": {"OTHER_SECRET": "secret_text"}})
    try:
        provisioner._assert_no_worker_signer_bindings(
            {"binding_types": {"TTL_SIGNING_SERVICE_TOKEN": "secret_text"}}
        )
    except RuntimeError as exc:
        assert "still contains a TTL signer binding" in str(exc)
    else:
        raise AssertionError("expected signer binding cleanup failure")


def test_worker_version_auto_deployment_is_verified_without_redeploying(monkeypatch):
    captured = {}

    def fake_request(method, path, token, payload=None):
        captured.update({"method": method, "path": path, "token": token, "payload": payload})
        return {
            "result": {
                "deployments": [{
                    "id": "deployment-1",
                    "created_on": "2026-12-02T10:28:37.655Z",
                    "versions": [{"version_id": "version-11", "percentage": 100}],
                }]
            }
        }

    monkeypatch.setattr(provisioner, "_cf_request", fake_request)
    deployment_id = provisioner._verify_worker_version_auto_deployed("/scripts/x/secrets", "token", "version-11")
    assert deployment_id == "deployment-1"
    assert captured["method"] == "GET"
    assert captured["path"] == "/scripts/x/deployments"
    assert captured["payload"] is None


def test_worker_version_auto_deployment_rejects_incorrect_latest_version(monkeypatch):
    monkeypatch.setattr(provisioner.time, "sleep", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        provisioner,
        "_cf_request",
        lambda *_args, **_kwargs: {
            "result": {
                "deployments": [{
                    "id": "deployment-2",
                    "created_on": "2026-12-02T10:28:38.000Z",
                    "versions": [{"version_id": "different-version", "percentage": 100}],
                }]
            }
        },
    )
    try:
        provisioner._verify_worker_version_auto_deployed("/scripts/x/secrets", "token", "version-11")
    except RuntimeError as exc:
        assert "latest secret-change version deployed" in str(exc)
    else:
        raise AssertionError("expected latest deployment mismatch")