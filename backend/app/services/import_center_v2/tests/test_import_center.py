from app.services.import_center_v2.assurance import assess
from app.services.import_center_v2.canonicalizer import canonicalize_row
from app.services.import_center_v2.parser import parse_bytes


def test_csv_parse_and_assurance():
    headers, rows, meta = parse_bytes(
        filename="report.csv",
        content_type="text/csv",
        data=b"ticket,symbol,pnl\n1,XAUUSD,12.5\n",
    )
    assert headers == ["ticket", "symbol", "pnl"]
    assert rows[0]["symbol"] == "XAUUSD"
    assert meta["row_count"] == 1

    assurance = assess(
        sha256="a" * 64,
        filename="report.csv",
        content_type="text/csv",
        headers=headers,
        profile={
            "expected_fields_json": ["ticket", "symbol"],
            "fingerprints_json": {},
        },
        context_match="MATCH",
    )
    assert assurance.cryptographic_integrity == "VALID"
    assert assurance.authenticity_posture == "UNESTABLISHED"


def test_canonicalization_is_profile_driven():
    payload = canonicalize_row(
        row={"ticket": "1", "symbol": "XAUUSD", "pnl": "12.5"},
        row_index=1,
        artifact_id="artifact:test",
        workspace_id=1,
        psc={
            "psc_id": "psc:1",
            "provider_id": "ibkr",
            "provider_name": "IBKR",
            "vendor": "IBKR",
            "system_name": "Gateway",
            "environment": "LIVE",
        },
        profile={
            "profile_id": "profile:1",
            "report_family": "TRADING",
            "coverage_rules_json": {
                "evidence_type": "DEAL",
                "field_mapping": {
                    "instrument.symbol": "symbol",
                    "financial.net_pnl": "pnl",
                },
            },
        },
    )
    assert payload["evidence_type"] == "DEAL"
    assert payload["instrument"]["symbol"] == "XAUUSD"
    assert payload["financial"]["net_pnl"] == "12.5"
    assert payload["custom_fields"]["ticket"] == "1"
