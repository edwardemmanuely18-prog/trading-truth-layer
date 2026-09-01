"use client";
import type { UCSClaimResponse } from "@/lib/api";
import { Panel } from "@/components/claim-operations/ClaimOperationsShell";
export default function GovernanceHistory({response}:{response:UCSClaimResponse}){const h=(response.state?.governance_history??{}) as Record<string,unknown>;return <Panel title="Governance History" description="Audit, reviews, challenges and approvals from the canonical governance state."><pre className="overflow-auto rounded-2xl bg-slate-50 p-4 text-xs">{JSON.stringify(h,null,2)}</pre></Panel>}
