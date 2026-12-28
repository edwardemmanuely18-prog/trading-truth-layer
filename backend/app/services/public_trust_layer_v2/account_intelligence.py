from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


ACCOUNT_CLAIM_SCOPE_BOUNDARY = "ACCOUNT"
IEC_SOURCE_BOUNDARY = "INSTITUTIONAL_SOURCE_CONNECTION"
INCLUDE_MODE = "INCLUDE"

# Account claim references are candidate subject-domain mappings based on the
# canonical Claim Operations claim type. They do not establish sufficiency,
# verification, ownership or an assessment result.
ACCOUNT_PILLAR_CLAIM_CONTRACTS: dict[int, dict[str, Any]] = {
    1: {"key": "ACCOUNT_IDENTITY", "claim_types": {"IDENTITY"}, "evidence_types": {"ACCOUNT", "USER", "AUTHENTICATION"}, "terms": {"account identity", "provider identity", "account classification", "account reference", "environment identity"}},
    2: {"key": "ACCOUNT_OWNERSHIP", "claim_types": {"IDENTITY", "DUE_DILIGENCE", "GOVERNANCE"}, "evidence_types": {"ACCOUNT_HOLDER", "BENEFICIAL_OWNER", "OWNERSHIP", "LEGAL_ENTITY", "SIGNATORY", "KYC", "LEGAL_DOCUMENT"}, "terms": {"legal holder", "account holder", "beneficial owner", "ownership structure", "legal ownership"}},
    3: {"key": "ACCOUNT_PROVIDER", "claim_types": {"INFRASTRUCTURE", "COMPLIANCE", "DUE_DILIGENCE"}, "evidence_types": {"BROKER", "PROVIDER", "CUSTODY", "CUSTODIAN", "REGULATORY", "SOURCE_CONNECTION", "PROVIDER_CONNECTION"}, "terms": {"provider relationship", "broker relationship", "custodian", "provider identity", "regulatory status"}},
    4: {"key": "ACCOUNT_CONFIGURATION", "claim_types": {"INFRASTRUCTURE", "GOVERNANCE", "COMPLIANCE"}, "evidence_types": {"ACCOUNT_CONFIGURATION", "PERMISSION", "ACCESS", "ACCESS_RIGHTS", "USER_ROLE", "INSTRUMENT", "SYMBOL"}, "terms": {"account configuration", "access rights", "account permissions", "authorized operations", "authorised operations", "supported instruments"}},
    5: {"key": "ACCOUNT_MANDATE", "claim_types": {"GOVERNANCE", "DUE_DILIGENCE"}, "evidence_types": {"MANDATE", "TRADING_MANDATE", "INVESTMENT_MANDATE", "AUTHORIZATION", "AUTHORITY", "INVESTMENT_POLICY"}, "terms": {"investment mandate", "trading mandate", "permitted activity", "investment objective", "operating restriction"}},
    6: {"key": "ACCOUNT_FUNDING", "claim_types": {"FINANCIAL"}, "evidence_types": {"FINANCIAL", "BALANCE", "EQUITY", "MARGIN", "BUYING_POWER", "DEPOSIT", "WITHDRAWAL"}, "terms": {"funding", "cash balance", "available funds", "equity valuation", "account valuation"}},
    7: {"key": "ACCOUNT_HOLDINGS", "claim_types": {"FINANCIAL", "TRADING"}, "evidence_types": {"POSITION", "HOLDING", "PORTFOLIO", "ASSET", "INSTRUMENT", "SYMBOL", "EXPOSURE"}, "terms": {"holdings", "portfolio composition", "open positions", "asset allocation", "position exposure"}},
    8: {"key": "ACCOUNT_EXECUTION", "claim_types": {"TRADING", "INTEGRITY"}, "evidence_types": {"ORDER", "DEAL", "TRADE", "EXECUTION", "FILL", "HISTORY", "TRANSACTION"}, "terms": {"trade execution", "order lifecycle", "execution integrity", "fills", "slippage", "trade history"}},
    9: {"key": "ACCOUNT_RISK", "claim_types": {"RISK"}, "evidence_types": {"RISK", "MARGIN", "EQUITY", "POSITION", "EXPOSURE", "RISK_LIMIT", "LEVERAGE"}, "terms": {"risk exposure", "margin risk", "leverage risk", "drawdown", "liquidation exposure", "risk limits"}},
    10: {"key": "ACCOUNT_ALLOCATION", "claim_types": {"GOVERNANCE", "TRADING", "DUE_DILIGENCE"}, "evidence_types": {"FUND", "STRATEGY", "ALLOCATION", "RELATIONSHIP", "CAPITAL_ASSIGNMENT"}, "terms": {"fund allocation", "strategy allocation", "capital assignment", "account attribution", "effective allocation", "capital allocation"}},
    11: {"key": "ACCOUNT_AGREEMENTS", "claim_types": {"GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "COMPLIANCE"}, "evidence_types": {"AGREEMENT", "CONTRACT", "FEE_SCHEDULE", "COMMISSION", "DISCLOSURE", "DOCUMENT", "DOCUMENT_REFERENCE"}, "terms": {"account agreement", "fee schedule", "commissions", "account disclosure", "contractual terms"}},
    12: {"key": "ACCOUNT_CONNECTIVITY", "claim_types": {"INFRASTRUCTURE", "TRANSPARENCY", "INTEGRITY"}, "evidence_types": {"CONNECTION", "SOURCE_BINDING", "SYNCHRONIZATION", "AUDIT", "RECONCILIATION", "EVENT", "SOURCE_CONTEXT"}, "terms": {"provider connectivity", "source binding", "synchronization", "account reconciliation", "audit history"}},
}

# Kept for compatibility as a candidate-only list. The Account projection must
# call account_pillar_mappings_for_claim; this function is not an attribution rule.
ACCOUNT_CLAIM_TYPE_PILLAR_MAPPING: dict[str, tuple[int, ...]] = {
    "IDENTITY": (1, 2), "INFRASTRUCTURE": (3, 4, 12), "FINANCIAL": (6, 7),
    "TRADING": (7, 8, 10), "RISK": (9,), "GOVERNANCE": (4, 5, 10, 11),
    "DUE_DILIGENCE": (2, 5, 11), "TRANSPARENCY": (11, 12), "INTEGRITY": (8, 12),
    "COMPLIANCE": (3, 4, 11), "REPUTATION": (3,), "TRUST_INTELLIGENCE": (),
}

ACCOUNT_PILLARS: tuple[dict[str, Any], ...] = (
    {"pillar_number": 1, "pillar_key": "ACCOUNT_IDENTITY", "slug": "account-identity", "title": "Account Identity & Classification", "layer": "LAYER_I_FOUNDATIONAL", "purpose": "Examine canonical Account identity, provider reference, account type, currency, platform, Demo/Live environment and verified identity state.", "examples": ["Canonical workspace Account identity", "Provider and platform classification", "Account type, base currency and environment", "Identity verification and masked provider reference"]},
    {"pillar_number": 2, "pillar_key": "ACCOUNT_OWNERSHIP", "slug": "account-ownership", "title": "Legal Ownership & Beneficial Holders", "layer": "LAYER_I_FOUNDATIONAL", "purpose": "Assess the legal account holder, beneficial owners, legal entity and ownership structure only where supported by authoritative evidence.", "examples": ["Legal account holder", "Beneficial ownership", "Legal entity and ownership chain", "Ownership evidence and unresolved conflicts"]},
    {"pillar_number": 3, "pillar_key": "ACCOUNT_PROVIDER", "slug": "account-provider", "title": "Provider, Broker & Custodian", "layer": "LAYER_I_FOUNDATIONAL", "purpose": "Examine the provider, broker, custodian, contractual service relationship and independently evidenced regulatory context.", "examples": ["Provider and broker identity", "Custodian and service relationships", "Provider role and regulatory evidence", "Connection ownership and provenance"]},
    {"pillar_number": 4, "pillar_key": "ACCOUNT_CONFIGURATION", "slug": "account-configuration", "title": "Account Configuration & Permissions", "layer": "LAYER_II_OPERATIONAL", "purpose": "Assess account settings, authorized operations, access rights, supported instruments and restrictions.", "examples": ["Account configuration", "Access and permission model", "Supported instruments", "Operational restrictions and controls"]},
    {"pillar_number": 5, "pillar_key": "ACCOUNT_MANDATE", "slug": "account-mandate", "title": "Investment & Trading Mandate", "layer": "LAYER_II_OPERATIONAL", "purpose": "Examine the documented investment objectives, permitted activity, applicable mandate and operating restrictions.", "examples": ["Investment objectives", "Trading mandate", "Permitted activities", "Mandate restrictions and approvals"]},
    {"pillar_number": 6, "pillar_key": "ACCOUNT_FUNDING", "slug": "account-funding", "title": "Funding, Balances & Valuation", "layer": "LAYER_II_OPERATIONAL", "purpose": "Assess deposits, withdrawals, cash balances, available funds, equity, valuation basis and observation timestamps.", "examples": ["Funding and withdrawal records", "Cash and available balances", "Equity and valuation snapshots", "Currency and valuation timestamps"]},
    {"pillar_number": 7, "pillar_key": "ACCOUNT_HOLDINGS", "slug": "account-holdings", "title": "Holdings & Portfolio Composition", "layer": "LAYER_II_OPERATIONAL", "purpose": "Examine positions, instruments, exposures, asset allocation and portfolio composition attributable to this Account.", "examples": ["Open and historical positions", "Instrument and asset classifications", "Exposure and allocation", "Account-scoped portfolio composition"]},
    {"pillar_number": 8, "pillar_key": "ACCOUNT_EXECUTION", "slug": "account-execution", "title": "Trading & Execution Integrity", "layer": "LAYER_II_OPERATIONAL", "purpose": "Assess orders, fills, execution records, transaction history, trade lifecycle and execution quality.", "examples": ["Orders and executions", "Trade and transaction lifecycle", "Execution quality and slippage", "Provider event and trade-history provenance"]},
    {"pillar_number": 9, "pillar_key": "ACCOUNT_RISK", "slug": "account-risk", "title": "Risk, Margin & Exposure", "layer": "LAYER_III_VERIFICATION", "purpose": "Examine leverage, margin, drawdown, concentration, liquidation exposure and applicable risk limits.", "examples": ["Leverage and margin", "Drawdown and recovery", "Concentration and exposure", "Liquidation risk and risk limits"]},
    {"pillar_number": 10, "pillar_key": "ACCOUNT_ALLOCATION", "slug": "account-allocation", "title": "Fund & Strategy Allocation", "layer": "LAYER_III_VERIFICATION", "purpose": "Assess explicit, evidenced links to Funds and Strategies, including capital assignment, effective dates and attribution.", "examples": ["Fund-to-Account allocation", "Strategy execution through Account", "Capital assignment and allocation percentages", "Effective dates and relationship evidence"]},
    {"pillar_number": 11, "pillar_key": "ACCOUNT_AGREEMENTS", "slug": "account-agreements", "title": "Agreements, Fees & Disclosure", "layer": "LAYER_IV_MARKET", "purpose": "Examine account agreements, commissions, fees, applicable disclosures and documentary evidence.", "examples": ["Account agreements", "Commissions and fees", "Disclosures and restrictions", "Document provenance and validity"]},
    {"pillar_number": 12, "pillar_key": "ACCOUNT_CONNECTIVITY", "slug": "account-connectivity", "title": "Connectivity, Reconciliation & Audit", "layer": "LAYER_IV_MARKET", "purpose": "Assess provider connectivity, source bindings, synchronization, reconciliation and account audit history. This is a domain pillar, not Institutional Trust Intelligence synthesis.", "examples": ["Provider connection health", "Active authoritative source bindings", "Synchronization and observation history", "BrokerAccount reconciliation and audit trail"]},
)

def _token(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper()


def _scope_values(boundaries: Sequence[Any], boundary_type: str, mode: str) -> set[str]:
    values: set[str] = set()
    for boundary in boundaries:
        if _token(getattr(boundary, "boundary_type", None)) != boundary_type:
            continue
        if _token(getattr(boundary, "mode", None)) != mode:
            continue
        values.update(
            str(value).strip()
            for value in (getattr(boundary, "values", ()) or ())
            if str(value).strip()
        )
    return values


def classify_account_claim_scope(
    claim: Any,
    *,
    workspace_account_id: str,
    native_account_id: str | None,
    native_account_id_is_unique: bool,
) -> str | None:
    """Classify a canonical claim's scope for one canonical Account.

    A single explicit canonical ACCOUNT boundary is direct only when it names
    this workspace Account alone and the scope is not mixed with IEC. Legacy
    native account_ids are accepted as direct only when the identifier uniquely
    resolves to this Account in the workspace.
    """
    specification = getattr(claim, "specification", None)
    scope = getattr(specification, "scope", None)
    if scope is None:
        return None

    native_values = tuple(
        dict.fromkeys(
            str(value).strip()
            for value in (getattr(scope, "account_ids", ()) or ())
            if str(value).strip()
        )
    )
    boundaries = tuple(getattr(scope, "boundaries", ()) or ())
    account_includes = _scope_values(boundaries, ACCOUNT_CLAIM_SCOPE_BOUNDARY, INCLUDE_MODE)
    account_excludes = _scope_values(boundaries, ACCOUNT_CLAIM_SCOPE_BOUNDARY, "EXCLUDE")
    iec_includes = _scope_values(boundaries, IEC_SOURCE_BOUNDARY, INCLUDE_MODE)

    if workspace_account_id in account_excludes:
        return None

    if account_includes:
        if workspace_account_id not in account_includes:
            return None
        if iec_includes:
            return "MIXED_SOURCE_CONTEXT"
        if len(account_includes) != 1 or len(native_values) > 1:
            return "AGGREGATE_ACCOUNT_CONTEXT"
        if native_values and (
            native_account_id is None
            or native_values[0] != native_account_id
        ):
            return "UNRESOLVED_ACCOUNT_SCOPE"
        # The canonical workspace Account ID is authoritative here. A
        # duplicated native provider number is disambiguated by the separate
        # canonical ACCOUNT boundary and the eligibility resolver's identity check.
        return "DIRECT_ACCOUNT_SCOPE"

    # Legacy claims predate the canonical workspace-account boundary. They
    # contain native provider IDs in ClaimScope.account_ids. Resolve only when
    # this ID is unique in the workspace; never guess across provider/env.
    if native_account_id and native_account_id in native_values:
        if iec_includes:
            return "MIXED_SOURCE_CONTEXT"
        if len(native_values) > 1:
            return "AGGREGATE_ACCOUNT_CONTEXT"
        if not native_account_id_is_unique:
            return "UNRESOLVED_LEGACY_ACCOUNT_SCOPE"
        return "DIRECT_ACCOUNT_SCOPE_LEGACY_UNIQUE"

    return None


def account_pillar_numbers_for_claim_type(claim_type: Any) -> tuple[int, ...]:
    return ACCOUNT_CLAIM_TYPE_PILLAR_MAPPING.get(_token(claim_type), ())


def _claim_required_evidence_types(claim: Any) -> set[str]:
    specification = getattr(claim, "specification", None)
    profile = getattr(specification, "evidence_requirements", None)
    requirements = getattr(profile, "requirements", ()) or ()
    return {
        _token(getattr(item, "evidence_type", None)).replace("-", "_").replace(" ", "_")
        for item in requirements
        if _token(getattr(item, "evidence_type", None))
        and _token(getattr(item, "level", None)) == "REQUIRED"
        and _token(getattr(item, "role", None)) == "PRIMARY"
    }


def _claim_assertion_text(claim: Any) -> str:
    specification = getattr(claim, "specification", None)
    values = (
        getattr(specification, "name", None),
        getattr(specification, "purpose", None),
        getattr(specification, "institutional_question", None),
        getattr(specification, "business_context", None),
        getattr(specification, "decision_context", None),
        getattr(getattr(specification, "scope", None), "scope_notes", None),
    )
    return " ".join(str(value).strip().casefold() for value in values if str(value or "").strip())


def account_pillar_mappings_for_claim(claim: Any) -> tuple[dict[str, Any], ...]:
    """Return assertion- and requirement-specific Account pillar relevance.

    Claim type is a candidate filter only. A mapping requires BOTH an explicit
    assertion match and at least one REQUIRED+PRIMARY evidence requirement in
    the pillar's domain evidence class. This is relevance routing, not evidence
    eligibility, sufficiency, verification or assessment.
    """
    specification = getattr(claim, "specification", None)
    claim_type = _token(getattr(specification, "claim_type", None))
    if not claim_type or claim_type == "TRUST_INTELLIGENCE":
        return ()
    evidence_types = _claim_required_evidence_types(claim)
    assertion_text = _claim_assertion_text(claim)
    mappings: list[dict[str, Any]] = []
    for pillar_number, contract in ACCOUNT_PILLAR_CLAIM_CONTRACTS.items():
        if claim_type not in contract["claim_types"]:
            continue
        matched_evidence = sorted(evidence_types.intersection(contract["evidence_types"]))
        matched_terms = sorted(term for term in contract["terms"] if term in assertion_text)
        if not matched_evidence or not matched_terms:
            continue
        mappings.append({
            "pillar_number": pillar_number,
            "pillar_key": contract["key"],
            "mapping_basis": "CLAIM_TYPE_AND_ASSERTION_EVIDENCE_CONTRACT",
            "matched_required_evidence_types": matched_evidence,
            "matched_assertion_terms": matched_terms,
        })
    return tuple(mappings)


def account_pillar_numbers_for_claim_type(claim_type: Any) -> tuple[int, ...]:
    """Return potential candidates only; never use for final Account attribution."""
    return ACCOUNT_CLAIM_TYPE_PILLAR_MAPPING.get(_token(claim_type), ())




def safe_account_claim_projection(
    claim: Any,
    *,
    attribution: str,
    account_pillar_number: int,
    mapping: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    specification = claim.specification
    identity = specification.identity
    lineage = getattr(claim, "lineage", None)
    lifecycle = getattr(claim, "lifecycle", None)
    claim_type = _token(getattr(specification, "claim_type", None))
    canonical_pillar_number = int(getattr(specification, "pillar_number", 0) or 0)
    return {
        "claim_id": int(identity.claim_id) if identity.claim_id is not None else None,
        "claim_number": identity.claim_number,
        "name": str(specification.name),
        "claim_type": claim_type,
        "canonical_claim_pillar_number": canonical_pillar_number,
        "pillar_number": int(account_pillar_number),
        "version_number": int(identity.version_number),
        "lifecycle": _token(getattr(lifecycle, "lifecycle", None)),
        "visibility": _token(getattr(lifecycle, "visibility", None)),
        "claim_hash": getattr(lineage, "claim_hash", None),
        "verified_at": getattr(claim, "verified_at", None),
        "published_at": getattr(claim, "published_at", None),
        "mapped_connection_count": 0,
        "account_scope_attribution": attribution,
        "direct_account_evidence": attribution in {"DIRECT_ACCOUNT_SCOPE", "DIRECT_ACCOUNT_SCOPE_LEGACY_UNIQUE"},
        "pillar_key": str((mapping or {}).get("pillar_key") or next(
            (item["pillar_key"] for item in ACCOUNT_PILLARS if int(item["pillar_number"]) == int(account_pillar_number)),
            "",
        )),
        "mapping_basis": str((mapping or {}).get("mapping_basis") or "UNMAPPED"),
        "mapping_evidence_types": list((mapping or {}).get("matched_required_evidence_types") or ()),
        "mapping_assertion_terms": list((mapping or {}).get("matched_assertion_terms") or ()),
        "assessment_status": "NOT_ASSESSED_BY_PTL",
    }


def canonical_account_pillars(
    direct_claims_by_pillar: Mapping[int, Sequence[Mapping[str, Any]]] | None = None,
    contextual_claims_by_pillar: Mapping[int, Sequence[Mapping[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    direct = direct_claims_by_pillar or {}
    contextual = contextual_claims_by_pillar or {}
    result: list[dict[str, Any]] = []
    for definition in ACCOUNT_PILLARS:
        number = int(definition["pillar_number"])
        direct_rows = list(direct.get(number, ()))
        contextual_rows = list(contextual.get(number, ()))
        result.append({
            **definition,
            "role": "DOMAIN_PILLAR",
            "synthesis_of_pillars": [],
            "mapped_claim_count": len(direct_rows),
            "claims": direct_rows,
            "contextual_claim_count": len(contextual_rows),
            "contextual_claims": contextual_rows,
            "mapping_basis": "CANONICAL_CLAIM_TYPE_RELEVANCE_ONLY",
            "assessment_status": "NOT_ASSESSED_BY_PTL",
        })
    return result
