from __future__ import annotations

import ast
import unittest
from pathlib import Path


class SecurityAuditAccountProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        backend_root = Path(__file__).resolve().parents[1]

        cls.service_path = backend_root / "app" / "services" / "security_audit.py"
        cls.service_source = cls.service_path.read_text(encoding="utf-8-sig")
        cls.service_tree = ast.parse(cls.service_source, filename=str(cls.service_path))

        cls.model_path = backend_root / "app" / "models" / "audit_event.py"
        cls.model_source = cls.model_path.read_text(encoding="utf-8-sig")

        cls.rls_path = backend_root / "app" / "core" / "rls_context.py"
        cls.rls_source = cls.rls_path.read_text(encoding="utf-8-sig")
        cls.rls_tree = ast.parse(cls.rls_source, filename=str(cls.rls_path))

    def _security_writer(self):
        return next(
            node for node in self.service_tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "log_security_event"
        )

    def _audit_constructor_kwargs(self):
        constructor = next(
            node for node in ast.walk(self._security_writer())
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "AuditEvent"
        )
        return {kw.arg: kw.value for kw in constructor.keywords if kw.arg}

    def test_security_writer_uses_account_security_provenance(self) -> None:
        kwargs = self._audit_constructor_kwargs()

        self.assertIn("workspace_id", kwargs)
        self.assertIsInstance(kwargs["workspace_id"], ast.Constant)
        self.assertIsNone(kwargs["workspace_id"].value)

        self.assertIn("provenance_scope", kwargs)
        self.assertIsInstance(kwargs["provenance_scope"], ast.Constant)
        self.assertEqual(kwargs["provenance_scope"].value, "ACCOUNT_SECURITY")

        self.assertIn("entity_type", kwargs)
        self.assertEqual(kwargs["entity_type"].value, "security")

    def test_security_writer_keeps_event_and_actor_attribution(self) -> None:
        kwargs = self._audit_constructor_kwargs()
        self.assertTrue({
            "event_type",
            "entity_type",
            "entity_id",
            "actor_id",
            "metadata_json",
        }.issubset(kwargs))

    def test_account_security_event_allowlist_is_closed_and_complete(self) -> None:
        assignment = next(
            node for node in self.service_tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name)
                and target.id == "_ACCOUNT_SECURITY_EVENT_TYPES"
                for target in node.targets
            )
        )
        self.assertIsInstance(assignment.value, ast.Call)
        values_node = assignment.value.args[0]
        self.assertIsInstance(values_node, ast.Set)

        actual = {item.value for item in values_node.elts}
        expected = {
            "register",
            "email_verified",
            "verification_resent",
            "password_reset_delivery_failed",
            "password_reset_requested",
            "password_reset_completed",
            "login_failed",
            "login_mfa_challenge_issued",
            "login_success",
            "mfa_pending_secret_rotated",
            "mfa_manual_key_revealed",
            "mfa_enrolled",
            "mfa_login_success",
            "passkey_registered",
            "passkey_revoked",
            "mfa_passkey_login_success",
            "mfa_step_up_challenge_issued",
            "mfa_step_up_success",
            "mfa_step_up_failed",
            "session_revoked",
            "sessions_revoked_others",
        }
        self.assertEqual(actual, expected)

    def test_writer_clears_temporary_flag_before_commit(self) -> None:
        source = ast.get_source_segment(self.service_source, self._security_writer())
        self.assertIsNotNone(source)

        enable = source.index(
            "set_rls_account_security_audit_context(db, enabled=True)"
        )
        insert = source.index("db.execute(")
        disable = source.index(
            "set_rls_account_security_audit_context(db, enabled=False)"
        )
        commit = source.index("db.commit()")

        self.assertLess(enable, insert)
        self.assertLess(insert, disable)
        self.assertLess(disable, commit)
        execute_call = next(
            node for node in ast.walk(self._security_writer())
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "execute"
        )
        text_call = next(
            node for node in ast.walk(execute_call)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "text"
        )
        sql_literal = text_call.args[0]
        self.assertIsInstance(sql_literal, ast.Constant)
        self.assertNotIn("RETURNING", sql_literal.value.upper())
        self.assertNotIn("db.flush()", source)
        self.assertNotIn("db.add(event)", source)

    def test_account_security_flag_is_not_persisted_in_rls_context_metadata(self) -> None:
        context_assignment = next(
            node for node in self.rls_tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name)
                and target.id == "_CONTEXT_KEYS"
                for target in node.targets
            )
        )
        keys = {item.value for item in context_assignment.value.elts}
        self.assertNotIn("account_security_audit_access", keys)

        helper = next(
            node for node in self.rls_tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "set_rls_account_security_audit_context"
        )
        helper_source = ast.get_source_segment(self.rls_source, helper)

        self.assertIn(
            "set_config('ttl.account_security_audit_access', :value, true)",
            helper_source,
        )
        self.assertNotIn("session.info", helper_source)
        self.assertNotIn("_SET_CONTEXT_SQL", helper_source)

    def test_platform_audit_authorization_is_not_used_by_security_writer(self) -> None:
        self.assertNotIn('provenance_scope="PLATFORM"', self.service_source)
        self.assertNotIn("set_rls_platform_audit_context", self.service_source)

    def test_model_constraint_has_account_security_integrity_condition(self) -> None:
        from sqlalchemy import CheckConstraint
        from app.models.audit_event import AuditEvent

        constraint = next(
            item for item in AuditEvent.__table__.constraints
            if isinstance(item, CheckConstraint)
            and item.name == "ck_audit_events_provenance_scope"
        )
        compiled_sql = str(
            constraint.sqltext.compile(compile_kwargs={"literal_binds": True})
        ).lower().replace('"', "").replace("`", "")

        self.assertIn("provenance_scope = 'account_security'", compiled_sql)
        self.assertIn("entity_type = 'security'", compiled_sql)
        self.assertIn("workspace_id is null", compiled_sql)

    def test_application_does_not_write_legacy_unclassified_provenance(self) -> None:
        self.assertNotIn(
            'provenance_scope="LEGACY_UNCLASSIFIED"',
            self.service_source,
        )


if __name__ == "__main__":
    unittest.main()
