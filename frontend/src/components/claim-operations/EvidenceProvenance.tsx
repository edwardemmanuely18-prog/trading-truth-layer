"use client";
import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
export default function EvidenceProvenance({response}:{response:UCSClaimResponse}){const e=(response.state?.evidence??{}) as Record<string,unknown>;return <Panel title="Evidence Provenance" description="Claim-scoped state materialized from Evidence Registry."><div className="grid gap-3 md:grid-cols-4"><Metric label="Objects" value={String(e.evidence_count ?? "—")}/><Metric label="Sources" value={String(e.source_count ?? "—")}/><Metric label="Types" value={String(e.evidence_type_count ?? "—")}/><Metric label="Coverage" value={e.coverage_ratio != null ? String(e.coverage_ratio) : "—"}/></div></Panel>}
