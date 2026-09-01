"use client";
import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
export default function VerificationState({response}:{response:UCSClaimResponse}){const v=(response.state?.verification??{}) as Record<string,unknown>;return <Panel title="Verification · TVS" description="Claim-specific verification state produced by TVS."><div className="grid gap-3 md:grid-cols-4"><Metric label="Available" value={String(v.available ?? "—")}/><Metric label="State" value={String(v.verification_state ?? "—")}/><Metric label="Band" value={String(v.verification_band ?? "—")}/><Metric label="Score" value={String(v.verification_score ?? "—")}/></div></Panel>}
