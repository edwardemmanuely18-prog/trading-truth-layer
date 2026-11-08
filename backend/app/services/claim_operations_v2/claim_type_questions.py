from __future__ import annotations

"""Governed canonical TTL questions for the twelve claim types.

This is the single backend source for canonical question wording. Workspace-
authored questions remain separate in the versioned authoring contract.
"""

CANONICAL_QUESTIONS_BY_CLAIM_TYPE: dict[str, str] = {
    "IDENTITY": "Does the available evidence establish the subject's identity, relevant account ownership, provider relationship, and authority within the defined scope and period?",
    "INFRASTRUCTURE": "Does evidence establish that the declared trading environment, connectivity, configuration, and operating controls performed as required throughout the defined scope and period?",
    "FINANCIAL": "Do authoritative records substantiate the reported financial position, funding, cash flows, valuations, and settlements for the declared subject and period?",
    "TRADING": "Do source records establish that reported trading activity and derived performance correspond to the specified account, strategy, instruments, and period under the declared calculation methodology?",
    "RISK": "Does available exposure and activity evidence establish whether the specified risk limits and controls were met during the claim period?",
    "GOVERNANCE": "Do records establish that the required governance authority, approvals, oversight decisions, and follow-up actions operated within the defined scope and period?",
    "DUE_DILIGENCE": "Are the manager's material representations supported by relevant primary evidence, independent corroboration, and traceable responses within the defined diligence scope?",
    "TRANSPARENCY": "Do records establish that material activity, performance, risk, and governance information was disclosed with appropriate completeness, consistency, timeliness, and traceability?",
    "INTEGRITY": "Do provenance, integrity, transformation, and audit records support the authenticity, completeness, and traceability of evidence used to support the claim?",
    "COMPLIANCE": "Does available evidence support that specified obligations and controls were met within the applicable jurisdiction, entity scope, and period, and what remains unverified?",
    "REPUTATION": "What reliable and corroborated evidence establishes the subject's relevant reputation, disciplinary history, and institutional references, distinguishing allegations from established outcomes?",
    "TRUST_INTELLIGENCE": "What level and scope of reliance are justified by the current lower-pillar findings, evidence sufficiency, contradictions, limitations, temporal state, and unresolved dependencies?",
}


def canonical_question_for_claim_type(claim_type: object) -> str:
    value = getattr(claim_type, "value", claim_type)
    key = str(value or "").strip().upper()
    return CANONICAL_QUESTIONS_BY_CLAIM_TYPE.get(key, "")


__all__ = ["CANONICAL_QUESTIONS_BY_CLAIM_TYPE", "canonical_question_for_claim_type"]
