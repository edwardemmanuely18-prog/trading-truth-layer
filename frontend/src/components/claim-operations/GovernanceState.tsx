"use client";
import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
export default function GovernanceState({response}:{response:UCSClaimResponse}){const g=(response.state?.governance??{}) as Record<string,unknown>;return <Panel title="Governance" description="Lifecycle, lineage and governed publication state."><div className="grid gap-3 md:grid-cols-3"><Metric label="Lifecycle" value={String(g.lifecycle ?? response.claim.lifecycle)}/><Metric label="Version" value={String(g.version_number ?? response.claim.version_number)}/><Metric label="Hash" value={String(g.claim_hash ?? response.claim.claim_hash ?? "—")}/></div></Panel>}
