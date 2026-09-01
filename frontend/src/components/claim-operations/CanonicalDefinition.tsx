"use client";
import type { UCSClaimDefinition } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
export default function CanonicalDefinition({definition}:{definition:UCSClaimDefinition}){return <Panel title="Canonical Definition" description="Persisted UCS V2 semantic contract."><div className="grid gap-3 md:grid-cols-3"><Metric label="Identity" value={definition.identity.claim_id ? "DEFINED" : "PENDING"}/><Metric label="Evidence Requirements" value={String(definition.evidence_requirements?.requirements.length ?? 0)}/><Metric label="Verification" value={definition.verification_method?.engine ?? "—"}/></div></Panel>}
