"use client";
import type { UCSClaimResponse } from "@/lib/api";
import { Panel } from "@/components/claim-operations/ClaimOperationsShell";
export default function EvidenceState({response}:{response:UCSClaimResponse}){const e=(response.state?.evidence??{}) as Record<string,unknown>;return <Panel title="Evidence State" description="Observed claim-scoped evidence state. No evidence is reconstructed in the browser."><pre className="overflow-auto rounded-2xl bg-slate-50 p-4 text-xs">{JSON.stringify(e,null,2)}</pre></Panel>}
