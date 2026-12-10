from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_main_honors_explicit_settings_env_file_and_preserves_default():
    source = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
    assert 'os.environ.get("TTL_SETTINGS_ENV_FILE"' in source
    assert "Path(_SETTINGS_ENV_OVERRIDE).expanduser().resolve()" in source
    assert "TTL_SETTINGS_ENV_FILE_NOT_FOUND" in source
    assert "load_dotenv(ENV_FILE, override=False)" in source
    assert 'ENV_FILE = BASE_DIR.parent / ".env"' in source


def test_pydantic_settings_uses_the_same_explicit_file():
    source = (BACKEND_ROOT / "app" / "core" / "config.py").read_text(encoding="utf-8")
    assert 'os.environ.get("TTL_SETTINGS_ENV_FILE"' in source
    assert "Path(_SETTINGS_ENV_OVERRIDE).expanduser().resolve()" in source
    assert "TTL_SETTINGS_ENV_FILE_NOT_FOUND" in source
    assert "env_file=_SETTINGS_ENV_FILE" in source
    assert '"notifications_dispatcher"' in source
