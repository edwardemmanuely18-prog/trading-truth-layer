from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ROOT_NETLIFY = ROOT / "netlify.toml"
FRONTEND_NETLIFY = ROOT / "frontend" / "netlify.toml"


def test_root_netlify_build_command_remains_compatible_with_root_project():
    source = ROOT_NETLIFY.read_text(encoding="utf-8")
    assert '[build]' in source
    assert 'command = "npm --prefix frontend install && npm --prefix frontend run build"' in source


def test_frontend_netlify_config_uses_a_directory_aware_command():
    source = FRONTEND_NETLIFY.read_text(encoding="utf-8")
    assert '[build]' in source
    assert 'command = "if [ -d frontend ]; then cd frontend; fi && npm run build"' in source
    assert '[functions]' not in source
    assert 'publish' not in source


def test_frontend_build_command_resolves_from_both_supported_working_directories(tmp_path: Path):
    repository = tmp_path / "repository"
    frontend = repository / "frontend"
    frontend.mkdir(parents=True)
    command = "if [ -d frontend ]; then cd frontend; fi && pwd"

    from_repository_root = subprocess.run(
        ["bash", "-lc", command],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    )
    from_frontend_base = subprocess.run(
        ["bash", "-lc", command],
        cwd=frontend,
        check=True,
        capture_output=True,
        text=True,
    )

    expected = str(frontend.resolve())
    assert from_repository_root.stdout.strip() == expected
    assert from_frontend_base.stdout.strip() == expected
