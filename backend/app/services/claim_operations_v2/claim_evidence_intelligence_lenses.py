from __future__ import annotations

"""Versioned, guidance-only assessment lenses for TTL's twelve claim types.

A lens helps focus question decomposition and evidence review. It is not an
 evidence source, pass/fail rule, finding, or independent verification result.
"""

from copy import deepcopy
import re
from typing import Any

LENS_CONTRACT_VERSION = "1.0.0"
BOUNDARY = (
    "This profile lens is guidance only, not a finding or verification result. "
    "It cannot establish eligibility, sufficiency, authenticity, control effectiveness, "
    "compliance, or the truth of the claim. Those decisions remain with the governed "
    "claim profile and authoritative materialized outputs."
)

# Each profile has the same shape, but its questions and review axes are domain-specific.
_SPECS: dict[str, tuple[str, str, tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
    "IDENTITY": (
        "Identity and Representation",
        "Establish the subject identity, relevant account/entity relationships, representation scope and effective period without treating existence as proof of ownership or authority.",
        ("Is the subject uniquely identified within the declared scope and period?", "Which records establish entity, account and provider relationships?", "Does qualifying evidence establish ownership, control or delegated authority where asserted?", "Are identifiers, dates, jurisdiction and source authority consistent or explicitly unresolved?"),
        ("Subject and entity identifiers", "Account/provider attribution", "Ownership and representation links", "Effective dates and provenance"),
        ("Identity-proofing design", "Verification operation", "Access/representation approval", "Review and exception handling"),
        ("Misidentification or entity confusion", "Unsupported ownership/control attribution", "Unauthorized representation", "Conflicting identity records"),
        ("Ownership/representative changes", "Account reassignment", "Expired evidence", "New conflict or corrected record"),
    ),
    "INFRASTRUCTURE": (
        "Infrastructure and Operational Readiness",
        "Assess whether the specified systems, configuration, connectivity, access and operating evidence support the declared infrastructure assertion for the stated environment and period.",
        ("Are the exact systems, environments, components and dependencies in scope?", "Does evidence establish availability, connectivity and configuration for the required period?", "Are authentication, integrity, monitoring, synchronization and recovery evidenced at their actual operating stages?", "Are test, simulated and production environments kept distinct?"),
        ("System/environment identity", "Configuration and version provenance", "Connectivity and availability observations", "Operating period and dependencies"),
        ("Configuration approval", "Access/authentication operation", "Monitoring and alerting", "Backup, recovery, testing and remediation"),
        ("Service interruption or degraded availability", "Unauthorized access/configuration drift", "Synchronization gaps", "Single points of failure"),
        ("Configuration/topology changes", "Incidents and outages", "Credential/certificate expiry", "Provider/platform/gateway changes"),
    ),
    "FINANCIAL": (
        "Financial Assertion and Reconciliation",
        "Evaluate the financial assertion against its reporting basis, subject, period, valuation method, flows, liabilities, fees and source reconciliation requirements.",
        ("What quantity or assertion is claimed, for which entity/account and reporting period?", "Are reporting basis, currency, valuation time and methodology explicit?", "Can results be reconciled to qualifying records, flows, fees, liabilities and adjustments?", "Are source coverage gaps, stale valuations and conflicting totals quantified and bounded?"),
        ("Reporting basis and currency", "Valuation inputs and timestamps", "Cash flows, fees and liabilities", "Reconciliation and period completeness"),
        ("Valuation governance", "Calculation review and approval", "Reconciliation controls", "Exception resolution and sign-off"),
        ("Misstatement or unreconciled balance", "Incomplete period coverage", "Inconsistent valuation basis", "Unexplained adjustment or stale pricing"),
        ("Restated statements or revised NAV/AUM", "Late transactions", "Methodology/currency changes", "New reconciliation conflicts"),
    ),
    "TRADING": (
        "Trading Activity and Performance Inputs",
        "Assess trading assertions against account attribution, activity coverage, executions/orders, positions and the stated performance methodology without inferring validity from incomplete activity.",
        ("Are strategies, accounts, instruments and activity period bounded?", "Do orders, executions, positions and cash/activity records cover the claimed population?", "Are attribution, fees, financing and performance inputs reconciled under the stated method?", "Are simulated and live activity and broker-reported versus validated inputs distinct?"),
        ("Account and strategy attribution", "Orders, executions and positions", "Trade/activity completeness", "Costs and methodology lineage"),
        ("Order/execution controls", "Access and trade authorization", "Allocation/reconciliation", "Exception review and post-trade monitoring"),
        ("Missing or duplicate activity", "Misattributed trades", "Unreconciled costs/positions", "Unsupported performance representation"),
        ("Late/corrected trades", "Account/strategy mapping change", "Fee/methodology revision", "Broker statement correction"),
    ),
    "RISK": (
        "Risk Exposure and Limit Assessment",
        "Determine whether exposures, limits, monitoring and breach/remediation assertions are supported by defined measures, applicable thresholds, scope and temporal coverage.",
        ("Which exposure, limit or control assertion is assessed?", "Are calculation basis, population, window, units and thresholds explicit?", "Does evidence demonstrate monitoring and any asserted breach, escalation or remediation?", "Are missing observations distinguished from a measured zero or absence of risk?"),
        ("Exposure population and units", "Limit definitions and thresholds", "Calculation/methodology inputs", "Monitoring cadence and event coverage"),
        ("Limit approval and ownership", "Monitoring and escalation", "Breach adjudication", "Remediation testing and closure"),
        ("Limit exceedance or concentration", "Stale/missing observations", "Model/input uncertainty", "Unresolved breach/remediation"),
        ("Exposure/limit change", "Material market move", "Model/parameter revision", "Breach or remediation event"),
    ),
    "GOVERNANCE": (
        "Governance, Authority and Decision Execution",
        "Evaluate governance assertions against the decision body, authority, approval, delegation, conflict management and evidence that decisions were implemented as required.",
        ("Which governance decision, authority or obligation is asserted?", "Are decision-maker, delegation, scope and effective period identifiable?", "Does evidence establish approval, implementation and conflict management where required?", "Are policy statements distinguished from operating/testing evidence?"),
        ("Decision records and minutes", "Authority/delegation evidence", "Conflict declarations and handling", "Implementation and effective dates"),
        ("Policy approval", "Delegation and segregation", "Conflict review", "Decision tracking and implementation"),
        ("Unauthorized decision/delegation", "Undisclosed conflict", "Unimplemented approval", "Incomplete governance record"),
        ("Board/committee membership change", "Delegation update", "Policy amendment", "New conflict/implementation evidence"),
    ),
    "DUE_DILIGENCE": (
        "Due Diligence Representation and Corroboration",
        "Assess a due-diligence representation against its specific question, respondent, date, supporting records, corroboration and remaining unanswered issues.",
        ("What precise representation or response is evaluated?", "Is the respondent and applicable entity identified?", "Which primary or independent records corroborate, qualify or contradict the response?", "What remains unanswered, stale, unsubstantiated or dependent on clarification?"),
        ("Question/response provenance", "Respondent identity/authority", "Supporting and corroborating sources", "Unanswered questions and evidence dates"),
        ("Response review/approval", "Escalation of inconsistencies", "Conflict/exception management", "Periodic refresh and sign-off"),
        ("Unsupported representation", "Contradictory responses", "Omitted material issue", "Outdated diligence"),
        ("New response/clarification", "Changed ownership/operations", "New adverse/corroborating evidence", "Questionnaire/standard version change"),
    ),
    "COMPLIANCE": (
        "Obligation, Control and Remediation Assessment",
        "Evaluate compliance assertions against applicable obligation, jurisdiction, subject, control requirement and evidence of design, implementation, operation, exceptions and remediation.",
        ("Which obligation, jurisdiction and population apply?", "Are effective dates and applicability established?", "Does evidence show design, implementation, operation and testing at the stages claimed?", "Are exceptions, potential breaches and remediation distinguished from allegations or missing records?"),
        ("Obligation and jurisdiction", "Applicability and population", "Control evidence/testing", "Exception and remediation lineage"),
        ("Control design/implementation", "Operating evidence", "Testing/monitoring", "Exception handling/remediation"),
        ("Potential/confirmed non-compliance", "Scope/coverage gap", "Unremediated exception", "Unclear applicability"),
        ("Regulatory/policy change", "New exception/finding", "Control redesign", "Remediation/test result"),
    ),
    "INTEGRITY": (
        "Record, Process and Data Integrity",
        "Evaluate integrity assertions through provenance, identity, transformations, versions, hashes, lineage and explainable changes to records or processes.",
        ("Which records, processes or transformations are claimed intact?", "Are source identity, acquisition provenance, version and integrity controls available?", "Can transformations and downstream values be traced to governed inputs?", "Are unexplained changes distinguished from authorized corrections and proven misconduct?"),
        ("Provenance and identity", "Version/hash integrity", "Transformation and lineage", "Change history and reproducibility"),
        ("Change authorization", "Integrity monitoring", "Exception review", "Recovery and audit trail"),
        ("Unexplained modification", "Broken lineage/hash mismatch", "Unreproducible transformation", "Unauthorized-change candidate"),
        ("New version/correction", "Hash/lineage mismatch", "Pipeline/schema change", "New integrity event/remediation"),
    ),
    "REPUTATION": (
        "Reputation Signal and Source Corroboration",
        "Assess reputation-related assertions with subject disambiguation, primary-source provenance, status/date context, corroboration and explicit uncertainty.",
        ("Is the subject distinguished from similarly named parties?", "Are original sources, publication dates and reported status available?", "Is the signal corroborated, contradicted, corrected or unresolved?", "Does evidence support only a reported event/allegation or a stronger conclusion?"),
        ("Subject disambiguation", "Original source quality", "Publication/status timestamps", "Corroboration and corrections"),
        ("Source-review procedures", "Escalation/adjudication", "Conflict handling", "Correction and periodic review"),
        ("Misattributed adverse information", "Uncorroborated allegation", "Outdated/corrected reporting", "Conflicting accounts"),
        ("Correction/retraction", "New primary evidence", "Legal/status outcome", "Changed subject identity/context"),
    ),
    "TRANSPARENCY": (
        "Disclosure Completeness and Consistency",
        "Evaluate whether disclosures are clear, complete and consistent with governed outputs, classifications, reporting periods and stated limitations.",
        ("What was disclosed, to whom, through which channel and when?", "Are classification, scope, period and methodology described consistently?", "Do published statements align with materialized outputs and limitations?", "Are omissions or inconsistencies evidenced and bounded?"),
        ("Publication provenance", "Scope/period and classification", "Metric-to-disclosure linkage", "Publication/revision history"),
        ("Disclosure approval", "Consistency review", "Version/change control", "Correction/escalation"),
        ("Inconsistent/incomplete disclosure", "Missing limitation/classification", "Stale publication", "Unexplained version discrepancy"),
        ("Disclosure revision", "Metric correction", "Method/version change", "New channel/recipient scope"),
    ),
    "TRUST_INTELLIGENCE": (
        "Cross-Domain Trust Synthesis",
        "Synthesize governed lower-level findings, source limitations, conflicts and dependencies without replacing their owners or inventing a universal trust result.",
        ("Which governed claims, findings and source snapshots contribute?", "Are scope, time and methodology versions compatible?", "Which conflicts, dependencies and limitations constrain the synthesis?", "Can each conclusion trace to the authoritative contributing output and declared use?"),
        ("Cross-domain lineage", "Scope/time compatibility", "Conflict/dependency states", "Method/version comparability"),
        ("Input ownership/approval", "Cross-domain conflict handling", "Escalation/review", "Historical snapshot preservation"),
        ("Unsupported aggregation", "Incompatible scopes", "Unresolved material conflict", "Double counting/stale contribution"),
        ("Material input finding change", "Snapshot superseded", "Methodology/profile revision", "Added/removed dependency"),
    ),
}


def _build_lens(claim_type: str, spec: tuple[Any, ...]) -> dict[str, Any]:
    title, focus, questions, evidence_axes, control_axes, risk_axes, change_axes = spec
    return {
        "claim_type": claim_type,
        "title": title,
        "lens_version": LENS_CONTRACT_VERSION,
        "state": "PROFILE_GUIDANCE_AVAILABLE",
        "profile_guidance_only": True,
        "assessment_focus": focus,
        "assessment_questions": list(questions),
        "evidence_review_axes": list(evidence_axes),
        "control_review_axes": list(control_axes),
        "risk_review_axes": list(risk_axes),
        "change_review_axes": list(change_axes),
        "boundary": BOUNDARY,
    }


CLAIM_TYPE_ASSESSMENT_LENSES: dict[str, dict[str, Any]] = {
    claim_type: _build_lens(claim_type, spec) for claim_type, spec in _SPECS.items()
}


def get_claim_type_assessment_lens(claim_type: Any) -> dict[str, Any]:
    """Return a detached profile lens; unknown types stay visibly unresolved."""
    normalized = re.sub(r"[\s-]+", "_", str(claim_type or "").strip().upper())
    if normalized in {"DUE_DILIGENCE_CLAIM", "DUE_DILIGENCE_CLAIMS"}:
        normalized = "DUE_DILIGENCE"
    if normalized == "TRUST_INTELLIGENCE_CLAIM":
        normalized = "TRUST_INTELLIGENCE"
    lens = CLAIM_TYPE_ASSESSMENT_LENSES.get(normalized)
    if lens is not None:
        return deepcopy(lens)
    return {
        "claim_type": normalized or "UNKNOWN",
        "title": "Claim-type assessment lens",
        "lens_version": LENS_CONTRACT_VERSION,
        "state": "PROFILE_GUIDANCE_NOT_CONFIGURED",
        "profile_guidance_only": True,
        "assessment_focus": "No specific claim-type lens is configured. Use the governed claim profile and keep claim-specific conclusions unresolved until criteria are available.",
        "assessment_questions": [],
        "evidence_review_axes": [],
        "control_review_axes": [],
        "risk_review_axes": [],
        "change_review_axes": [],
        "boundary": BOUNDARY,
    }


__all__ = ["LENS_CONTRACT_VERSION", "CLAIM_TYPE_ASSESSMENT_LENSES", "get_claim_type_assessment_lens"]
