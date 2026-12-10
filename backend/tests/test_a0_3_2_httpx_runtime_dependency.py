from pathlib import Path


def test_httpx_is_pinned_as_an_iec_runtime_dependency():
    requirements = Path(__file__).resolve().parents[1] / "requirements.txt"
    lines = [line.strip() for line in requirements.read_text(encoding="utf-8").splitlines()]
    assert lines.count("httpx==0.28.1") == 1


def test_installed_httpx_matches_the_project_pin():
    import httpx

    assert httpx.__version__ == "0.28.1"
