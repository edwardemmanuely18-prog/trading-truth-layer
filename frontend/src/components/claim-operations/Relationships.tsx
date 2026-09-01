"use client";
import type { UCSClaimResponse } from "@/lib/api";
import { Panel } from "@/components/claim-operations/ClaimOperationsShell";
export default function Relationships({response}:{response:UCSClaimResponse}){const r=(response.state?.relationships??{}) as Record<string,unknown>;return <Panel title="Relationships" description="Cross-claim and downstream relationships exposed by the canonical snapshot."><pre className="overflow-auto rounded-2xl bg-slate-50 p-4 text-xs">{JSON.stringify(r,null,2)}</pre></Panel>}
