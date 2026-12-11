from pathlib import Path


def test_iis_v2_is_exposed_through_one_existing_router_file():
    backend_root = Path(__file__).resolve().parents[4]
    router = backend_root / "app" / "api" / "routes" / "investigation_center_v2.py"
    assert router.is_file()
    source = router.read_text(encoding="utf-8")
    for route in (
        "/intake/referrals",
        "/intake/{intake_id}/triage",
        "/cases/{investigation_id}",
        "/{investigation_id}/status",
    ):
        assert route in source
    assert "X-IIS-Access-Purpose" in source
