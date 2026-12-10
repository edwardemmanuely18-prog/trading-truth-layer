from app.services.evidence_contract_v2.registry import *

EXPECTED_UI_TYPES = {"TRADE","ORDER","EXECUTION","POSITION","DEAL","DEPOSIT","WITHDRAWAL","ACCOUNT","BALANCE","EQUITY","MARGIN","BUYING_POWER","SYMBOL","PRICE","GATEWAY","SESSION","AUTHENTICATION","ENDPOINT","CONNECTION","INSTRUMENT","MARKET_DATA","QUOTE","HISTORY","ACTIVITY","DIVIDEND_INCOME","FEE_COMMISSION","ADJUSTMENT"}
CLAIMS = ("IDENTITY","INFRASTRUCTURE","FINANCIAL","TRADING","RISK","GOVERNANCE","DUE_DILIGENCE","TRANSPARENCY","INTEGRITY","COMPLIANCE","REPUTATION","TRUST_INTELLIGENCE")

def test_ui_evidence_contract_is_complete():
    assert set(EVIDENCE_EXPLORER_TYPES) == EXPECTED_UI_TYPES
    assert EXPECTED_UI_TYPES <= set(EVIDENCE_TYPE_SPECS)
    assert all(EVIDENCE_TYPE_SPECS[x]["fields"] for x in EXPECTED_UI_TYPES if EVIDENCE_TYPE_SPECS[x]["ui_surface"] == x)

def test_all_claims_have_contracts():
    assert set(CLAIMS) == set(CLAIM_ANALYTICAL_CONTRACTS)
    assert all(claim_analytical_contract(c).get("tvs") is not None for c in CLAIMS)

def test_engine_vocabularies_include_all_four_current_paths():
    assert {"DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE","FINANCIAL_ENGINE","PROVIDER_REPORTING_ENGINE"} <= set(ENGINE_SOURCE_EVIDENCE_TYPES)
    assert "SETTLEMENT_CONFIRMATION" in ENGINE_SOURCE_EVIDENCE_TYPES["FINANCIAL_ENGINE"]

def test_inventory_is_descriptive():
    inv = build_evidence_inventory({"evidence":{"trades":[{"evidence_id":"t1","realized_pnl":10,"provider":"demo","currency":"USD"}],"balances":[{"evidence_id":"b1","balance":1000,"currency":"USD"}]}})
    assert inv["evidence_type_counts"]["TRADE"] == 1
    assert inv["evidence_type_counts"]["BALANCE"] == 1
    assert inv["catalog_version"] == "TTL-EVIDENCE-CONTRACT-V2.1"
