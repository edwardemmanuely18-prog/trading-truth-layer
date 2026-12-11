from pathlib import Path
import ast

BACKEND = Path(__file__).resolve().parents[1]
MAIN = BACKEND / "app" / "main.py"


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    return next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == name
    )


def test_api_startup_never_creates_or_alters_database_schema():
    source = MAIN.read_text(encoding="utf-8")
    tree = ast.parse(source)
    startup = ast.get_source_segment(source, _function(tree, "on_startup"))

    assert "Base.metadata.create_all" not in startup
    assert "ALTER TABLE" not in startup.upper()
    assert "workspace_patches" not in startup
    assert "trade_patches" not in startup
    assert "user_patches" not in startup


def test_startup_schema_preflight_covers_previously_patched_columns():
    source = MAIN.read_text(encoding="utf-8")
    tree = ast.parse(source)
    preflight = ast.get_source_segment(
        source, _function(tree, "_assert_p0b_database_schema_ready")
    )
    for column in (
        "lemon_customer_id", "trade_fingerprint", "source_system",
        "email_verified", "password_reset_token",
    ):
        assert column in preflight

    # Founder bootstrap is a separately controlled future database integration.
    assert "workspace_founder_bootstraps_v2" in preflight
