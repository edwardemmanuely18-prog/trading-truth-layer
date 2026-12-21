import ast
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services.provider_connections.credential_references import (
    CredentialReferenceError,
    ensure_provider_credential_override_encryption_ready,
    prepare_desktop_connection_credentials,
    prepare_provider_connection_credentials,
    resolve_connection_credentials,
    resolve_credential_reference,
    validate_credential_reference,
)


class CredentialReferenceTests(unittest.TestCase):
    def test_env_reference_syntax_is_namespaced_and_strict(self):
        self.assertEqual(
            validate_credential_reference("env://TTL_STAGING_MT5_CREDENTIALS"),
            "env://TTL_STAGING_MT5_CREDENTIALS",
        )
        for value in ("", "password123", "vault://secret/path", "env://A/B", "env://123bad"):
            with self.subTest(value=value):
                with self.assertRaises(CredentialReferenceError):
                    validate_credential_reference(value)

    def test_refresh_token_encryption_readiness_fails_when_key_missing(self):
        with patch.dict("os.environ", {"TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY": ""}):
            with self.assertRaisesRegex(
                CredentialReferenceError,
                "TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY is configured",
            ):
                ensure_provider_credential_override_encryption_ready()

    def test_refresh_token_encryption_readiness_accepts_valid_fernet_key(self):
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode("ascii")
        with patch.dict("os.environ", {"TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY": key}):
            ensure_provider_credential_override_encryption_ready()

    def test_resolver_returns_scalar_credential_mapping(self):
        payload = {"login": 123456, "password": "test-secret", "server": "Demo-Server", "terminal_path": "C:/MT5/terminal64.exe"}
        resolved = resolve_credential_reference(
            "env://TTL_TEST_CREDENTIALS",
            environ={"TTL_TEST_CREDENTIALS": json.dumps(payload)},
        )
        self.assertEqual(resolved, payload)

    def test_missing_environment_value_fails_closed(self):
        with self.assertRaises(CredentialReferenceError):
            resolve_credential_reference("env://TTL_MISSING", environ={})

    def test_malformed_or_non_object_secret_fails_closed(self):
        for raw in ("{invalid", "[]", '"secret"', "null", ""):
            with self.subTest(raw=raw):
                with self.assertRaises(CredentialReferenceError):
                    resolve_credential_reference("env://TTL_TEST", environ={"TTL_TEST": raw})

    def test_nested_values_are_rejected(self):
        with self.assertRaises(CredentialReferenceError):
            resolve_credential_reference(
                "env://TTL_TEST",
                environ={"TTL_TEST": json.dumps({"login": 1, "nested": {"password": "x"}})},
            )

    def test_mt5_agent_native_creation_accepts_no_credentials_or_reference(self):
        runtime, persisted = prepare_desktop_connection_credentials(
            provider="MetaTrader 5",
            credentials={},
            credential_reference=None,
        )
        self.assertEqual(runtime, {})
        self.assertEqual(persisted, {})

    def test_mt5_inline_credentials_are_still_rejected_for_agent_native_creation(self):
        with self.assertRaisesRegex(CredentialReferenceError, "Inline secret credential fields are not accepted"):
            prepare_desktop_connection_credentials(
                provider="MetaTrader 5",
                credentials={"login": 123, "password": "secret", "server": "Demo"},
                credential_reference=None,
            )

    def test_mt5_reference_requires_account_password_and_server(self):
        with patch.dict("os.environ", {"TTL_TEST_MT5": json.dumps({"login": 123, "password": "secret"})}):
            with self.assertRaisesRegex(CredentialReferenceError, "server"):
                prepare_desktop_connection_credentials(
                    provider="MT5",
                    credentials={},
                    credential_reference="env://TTL_TEST_MT5",
                )

    def test_mt5_reference_returns_runtime_secret_but_only_reference_for_storage(self):
        secret_payload = {"login": 123456, "password": "do-not-persist", "server": "Demo-Server"}
        env = {"TTL_TEST_MT5": json.dumps(secret_payload)}
        # Pass a deterministic mapping to the resolver through os.environ;
        # no secret material should appear in the persisted fragment.
        with patch.dict("os.environ", env):
            runtime_credentials, persisted = prepare_desktop_connection_credentials(
                provider="mt5",
                credentials={},
                credential_reference="env://TTL_TEST_MT5",
            )
        self.assertEqual(runtime_credentials, secret_payload)
        self.assertEqual(persisted, {"credential_reference": "env://TTL_TEST_MT5"})
        self.assertNotIn("password", json.dumps(persisted))

    def test_reference_and_inline_credentials_cannot_coexist(self):
        with patch.dict("os.environ", {"TTL_TEST_MT5": json.dumps({"login": 1, "password": "p", "server": "s"})}):
            with self.assertRaisesRegex(CredentialReferenceError, "Inline secret credential fields are not accepted"):
                prepare_desktop_connection_credentials(
                    provider="mt5",
                    credentials={"password": "inline"},
                    credential_reference="env://TTL_TEST_MT5",
                )

    def test_persisted_configuration_resolves_reference_each_time(self):
        secret_payload = {"login": 123456, "password": "runtime-only", "server": "Demo"}
        with patch.dict("os.environ", {"TTL_TEST_MT5": json.dumps(secret_payload)}):
            self.assertEqual(
                resolve_connection_credentials({"credential_reference": "env://TTL_TEST_MT5"}),
                secret_payload,
            )

    def test_mixed_persisted_secret_configuration_is_rejected(self):
        with patch.dict("os.environ", {"TTL_TEST_MT5": json.dumps({"login": 1, "password": "p", "server": "s"})}):
            with self.assertRaisesRegex(CredentialReferenceError, "both credential_reference and inline credentials"):
                resolve_connection_credentials({
                    "credential_reference": "env://TTL_TEST_MT5",
                    "credentials": {"password": "legacy"},
                })


    def test_trading_technologies_requires_server_side_reference(self):
        with self.assertRaisesRegex(
            CredentialReferenceError,
            "must use a server-side credential_reference",
        ):
            prepare_desktop_connection_credentials(
                provider="Trading Technologies",
                credentials={"account_id": "synthetic-account"},
                credential_reference=None,
            )

    def test_tradestation_oauth_creation_requires_no_customer_credentials_or_reference(self):
        runtime, persisted = prepare_desktop_connection_credentials(
            provider="TradeStation",
            credentials={},
            credential_reference=None,
        )
        self.assertEqual(runtime, {})
        self.assertEqual(persisted, {})

    def test_tradestation_rejects_customer_submitted_secret_material(self):
        with self.assertRaisesRegex(CredentialReferenceError, "Inline secret credential fields are not accepted"):
            prepare_desktop_connection_credentials(
                provider="TradeStation",
                credentials={"refresh_token": "customer-token", "client_secret": "customer-secret"},
                credential_reference=None,
            )

    def test_desktop_provider_reference_resolves_secrets_without_persisting_them(self):
        cases = (
            (
                "Trading Technologies",
                "TTL_TEST_DESKTOP_TT",
                {"api_key": "synthetic-fixture-api-key", "api_secret": "synthetic-fixture-api-secret"},
                {"account_id": "synthetic-account-id"},
            ),
        )
        for provider, variable, secret_bundle, provider_settings in cases:
            with self.subTest(provider=provider):
                with patch.dict("os.environ", {variable: json.dumps(secret_bundle)}):
                    runtime, persisted = prepare_desktop_connection_credentials(
                        provider=provider,
                        credentials=provider_settings,
                        credential_reference=f"env://{variable}",
                    )
                self.assertEqual(runtime, {**secret_bundle, **provider_settings})
                self.assertEqual(persisted["credential_reference"], f"env://{variable}")
                serialized = json.dumps(persisted)
                for secret in secret_bundle.values():
                    self.assertNotIn(secret, serialized)

    def test_legacy_non_mt5_credentials_remain_readable(self):
        old = {"account": "a", "password": "legacy"}
        runtime = resolve_connection_credentials({"credentials": old})
        self.assertEqual(runtime, old)

    def test_new_mt5_create_path_persists_only_reference_fragment(self):
        service_source = Path(__file__).parents[2] / "app" / "services" / "provider_connections" / "service.py"
        tree = ast.parse(service_source.read_text(encoding="utf-8"))
        target = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "create_desktop_connection"
        )
        code = ast.get_source_segment(service_source.read_text(encoding="utf-8"), target) or ""
        self.assertIn("prepare_desktop_connection_credentials", code)
        self.assertIn("**persisted_credential_config", code)
        self.assertNotIn('"credentials": desktop_credentials', code)



    def test_gateway_reference_returns_only_reference_and_non_secret_settings_for_storage(self):
        secret_payload = {"api_key": "runtime-key", "api_secret": "runtime-secret"}
        with patch.dict("os.environ", {"TTL_TEST_GATEWAY": json.dumps(secret_payload)}):
            runtime, persisted = prepare_provider_connection_credentials(
                credentials={"base_url": "https://api.example.com"},
                credential_reference="env://TTL_TEST_GATEWAY",
            )
        self.assertEqual(runtime, {**secret_payload, "base_url": "https://api.example.com"})
        self.assertEqual(
            persisted,
            {
                "credential_reference": "env://TTL_TEST_GATEWAY",
                "provider_settings": {"base_url": "https://api.example.com"},
            },
        )
        self.assertNotIn("api_secret", json.dumps(persisted))

    def test_new_gateway_and_financial_requests_reject_inline_secrets(self):
        for credentials in (
            {"api_key": "k", "api_secret": "s"},
            {"client_secret": "s"},
            {"username": "u", "password": "p"},
            {"authorization": "Bearer token"},
        ):
            with self.subTest(credentials=tuple(credentials)):
                with self.assertRaises(CredentialReferenceError):
                    prepare_provider_connection_credentials(
                        credentials=credentials,
                        credential_reference=None,
                    )

    def test_reference_and_provider_settings_round_trip_without_inline_secret_storage(self):
        secret_payload = {"client_secret": "runtime-only-secret"}
        with patch.dict("os.environ", {"TTL_TEST_SWIFT": json.dumps(secret_payload)}):
            runtime, persisted = prepare_provider_connection_credentials(
                credentials={
                    "token_url": "https://provider.example/token",
                    "client_id": "public-client-id",
                    "api_base_url": "https://provider.example/api",
                    "timeout": "30",
                },
                credential_reference="env://TTL_TEST_SWIFT",
            )
            hydrated = resolve_connection_credentials(persisted)
        self.assertEqual(runtime, hydrated)
        serialized = json.dumps(persisted)
        self.assertNotIn("runtime-only-secret", serialized)
        self.assertNotIn("client_secret", serialized)
        self.assertEqual(hydrated["client_id"], "public-client-id")

    def test_reference_and_safe_settings_reject_duplicate_keys(self):
        with patch.dict("os.environ", {"TTL_TEST_DUPLICATE": json.dumps({"base_url": "https://secret.example"})}):
            with self.assertRaisesRegex(CredentialReferenceError, "overlapping keys"):
                prepare_provider_connection_credentials(
                    credentials={"base_url": "https://public.example"},
                    credential_reference="env://TTL_TEST_DUPLICATE",
                )

    def test_mt5_adapter_constructor_has_no_print_calls(self):
        adapter_source = Path(__file__).parents[2] / "app" / "services" / "evidence_acquisition" / "desktop_trading_engine" / "adapters" / "mt5_adapter.py"
        tree = ast.parse(adapter_source.read_text(encoding="utf-8"))
        adapter_class = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "MT5Adapter"
        )
        init = next(
            node for node in adapter_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
        )
        print_calls = [
            node for node in ast.walk(init)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "print"
        ]
        self.assertEqual(print_calls, [])


if __name__ == "__main__":
    unittest.main()
