"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, LoaderCircle } from "lucide-react";
import {
  getPTLOwnershipStructure,
  type PTLOwnershipStructureResponse,
  type PTLOwnershipStructureVersion,
} from "@/lib/public-trust-layer-api";

function label(value: string): string {
  return value.toLowerCase().split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}

function versionStatus(version: PTLOwnershipStructureVersion): string {
  if (version.lifecycle_state === "WORKSPACE_REVIEWED") return "WORKSPACE REVIEWED · NOT INDEPENDENTLY VERIFIED";
  if (version.lifecycle_state === "WORKSPACE_REVIEW_CONFLICTED") return "WORKSPACE REVIEW CONFLICT";
  if (version.lifecycle_state === "SUBMITTED") return "SUBJECT DECLARED · AWAITING WORKSPACE REVIEW";
  if (version.lifecycle_state === "WITHDRAWN") return "WITHDRAWN · HISTORICAL RECORD";
  return "DRAFT · NOT SUBMITTED";
}

export default function PTLOwnershipStructureReadOnly({
  workspaceId,
  subjectId,
}: {
  workspaceId: number;
  subjectId: string;
}) {
  const [response, setResponse] = useState<PTLOwnershipStructureResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    getPTLOwnershipStructure(workspaceId, subjectId).then((result) => {
      if (!active) return;
      if (result.workspace_id !== workspaceId || result.subject_id !== subjectId || result.subject_type !== "INSTITUTION") {
        throw new Error("Ownership projection did not match the requested institution and workspace.");
      }
      setResponse(result);
    }).catch((failure: unknown) => {
      if (!active) return;
      setError(failure instanceof Error ? failure.message : "Ownership information is currently unavailable.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [workspaceId, subjectId]);

  const current = response?.current ?? null;
  const entities = current?.structure_payload.entities ?? [];
  const relationships = current?.structure_payload.relationships ?? [];
  const entityNames = new Map(entities.map((entity) => [entity.entity_ref, entity.display_name]));
  const isWithdrawn = current?.lifecycle_state === "WITHDRAWN";

  return (
    <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/40 p-4" data-testid="ptl-ownership-structure-projection">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold text-slate-900">Ownership &amp; Structure</h3>
        <span className="rounded-full border border-amber-300 bg-white px-2 py-1 text-[9px] font-bold tracking-wide text-amber-800">
          {current ? label(current.lifecycle_state) : "NOT ASSESSED"}
        </span>
      </div>
      {loading ? <p className="mt-3 flex items-center gap-2 text-[10px] text-slate-500"><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Loading the current subject-scoped ownership declaration…</p> : null}
      {error ? <p role="alert" className="mt-3 text-[10px] leading-5 text-amber-900">The ownership declaration could not be loaded: {error}</p> : null}
      {!loading && !error && !current ? <>
        <p className="mt-2 text-[10px] leading-5 text-slate-700">No Ownership &amp; Structure declaration has been recorded for this institution subject. Its legal ownership and control structure remain not assessed.</p>
        <p className="mt-2 text-[10px] leading-5 text-slate-700">The existing PTL relationship graph records governed institution-to-fund, institution-to-strategy and fund-to-strategy associations. These are not shareholders, parent/subsidiary entities, beneficial owners, controlling persons or equity percentages.</p>
      </> : null}
      {!loading && !error && current ? <>
        <p className="mt-2 text-[10px] font-semibold leading-5 text-slate-800">{versionStatus(current)} · Version {current.record_version} · As of {current.structure_payload.as_of_date}</p>
        {current.lifecycle_state === "WORKSPACE_REVIEWED" || current.lifecycle_state === "WORKSPACE_REVIEW_CONFLICTED" ? <p className="mt-1 text-[10px] leading-5 text-slate-700">Workspace review by user {current.reviewed_by_user_id ?? "unknown"}: {String(current.review?.review_reason ?? "No review reason recorded.")} Workspace review is not independent legal verification.</p> : null}
        {isWithdrawn ? <p className="mt-2 text-[10px] leading-5 text-slate-700">The current declaration is withdrawn. Previous versions are retained in the version history and must not be presented as the current ownership position.</p> : <>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-amber-100 bg-white p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Declared entities</div>
              <div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{entities.length}</div>
              <div className="mt-2 space-y-1.5">{entities.map((entity) => <div key={entity.entity_ref} className="text-[10px] leading-4 text-slate-700"><span className="font-semibold">{entity.display_name}</span><span className="text-slate-500"> · {label(entity.entity_type)}{entity.jurisdiction ? ` · ${entity.jurisdiction}` : ""}{entity.registration_authority ? ` · ${entity.registration_authority}` : ""}{entity.registration_reference ? ` · Ref ${entity.registration_reference}` : ""}</span></div>)}</div>
            </div>
            <div className="rounded-lg border border-amber-100 bg-white p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Declared relationships</div>
              <div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{relationships.length}</div>
              <div className="mt-2 space-y-2">{relationships.map((relationship) => <div key={relationship.relationship_ref} className="text-[10px] leading-4 text-slate-700"><span className="font-semibold">{relationship.source_kind === "SUBJECT" ? "Institution" : entityNames.get(relationship.source_entity_ref ?? "") ?? "Unknown entity"} → {relationship.target_kind === "SUBJECT" ? "Institution" : entityNames.get(relationship.target_entity_ref ?? "") ?? "Unknown entity"}</span><div className="text-slate-500">{label(relationship.relationship_type)} · {label(relationship.ownership_nature)}{relationship.percentage ? ` · ${relationship.percentage}% (${label(relationship.percentage_basis)})` : " · Percentage not stated"}</div></div>)}</div>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[9px] text-slate-600"><span>Evidence Registry references: {current.structure_payload.evidence_references.length}</span><span>Payload SHA-256: {current.payload_sha256.slice(0, 20)}…</span><span>Declared by user: {current.submitted_by_user_id ?? "Not submitted"}</span></div>
          {current.structure_payload.declaration_notes ? <p className="mt-2 text-[10px] leading-5 text-slate-700">Declaration limitations: {current.structure_payload.declaration_notes}</p> : null}
        </>}
        {response?.history && response.history.length > 1 ? <div className="mt-3 border-t border-amber-100 pt-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Recent declaration history</div><div className="mt-1 flex flex-wrap gap-2">{response.history.slice(1, 5).map((version) => <span key={version.record_id} className="rounded-md bg-white px-2 py-1 text-[9px] text-slate-600">v{version.record_version} · {label(version.lifecycle_state)}</span>)}</div></div> : null}
      </> : null}
      <div className="mt-3 flex items-start gap-2 border-t border-amber-100 pt-3 text-[10px] leading-5 text-slate-700"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700" /><span>Source classification: {current?.source_classification ?? "NO_SUBJECT_DECLARATION"}. Evidence references confirm Registry identity and version only; they do not prove legal sufficiency. TTL does not infer ownership from IEC topology, management associations or Entity Discovery records.</span></div>
    </div>
  );
}
