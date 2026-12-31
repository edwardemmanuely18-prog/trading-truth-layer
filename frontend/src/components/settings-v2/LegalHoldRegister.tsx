"use client";

import { useCallback, useEffect, useState } from "react";
import {
  createDataGovernanceLegalHold, getDataGovernanceLegalHolds, getDataGovernanceLegalHold,
  transitionDataGovernanceLegalHold, acknowledgeDataGovernanceLegalHold,
  type DataGovernanceLegalHold, type DataGovernanceLegalHoldCreate,
} from "../../lib/workspace-data-governance-v2-api";

const empty: DataGovernanceLegalHoldCreate = {
  hold_reference:"", title:"", scope_kind:"WORKSPACE", legal_basis_type:"INSTITUTIONAL_POLICY",
  legal_basis_reference:"", rationale:"",
};

export default function LegalHoldRegister({workspaceId}:{workspaceId:number}) {
  const [items,setItems]=useState<DataGovernanceLegalHold[]>([]);
  const [selected,setSelected]=useState<DataGovernanceLegalHold|null>(null);
  const [draft,setDraft]=useState<DataGovernanceLegalHoldCreate>(empty);
  const [reason,setReason]=useState("");
  const [ack,setAck]=useState("");
  const [ackRole,setAckRole]=useState<"CUSTODIAN"|"RECORD_OWNER">("CUSTODIAN");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState<string|null>(null);
  const [notice,setNotice]=useState<string|null>(null);
  const load=useCallback(async()=>{try{const result=await getDataGovernanceLegalHolds(workspaceId);setItems(result.items);}catch(e){setError(e instanceof Error?e.message:"Could not load legal holds.");}},[workspaceId]);
  useEffect(()=>{void load();},[load]);
  async function run(work:()=>Promise<unknown>,message:string){setBusy(true);setError(null);setNotice(null);try{await work();await load();if(selected) setSelected(await getDataGovernanceLegalHold(workspaceId,selected.hold_id));setNotice(message);}catch(e){setError(e instanceof Error?e.message:"Legal hold operation failed.");}finally{setBusy(false);}}
  const canCreate=draft.hold_reference.trim().length>=3&&draft.title.trim().length>=3&&draft.legal_basis_reference.trim().length>=3&&draft.rationale.trim().length>=10&&
    (draft.scope_kind==="WORKSPACE"||(draft.scope_kind==="RECORD_FAMILY"&&!!draft.record_type_code)||(draft.scope_kind==="EXACT_RECORD"&&!!draft.record_type_code&&!!draft.source_relation&&!!draft.source_record_key));
  const actions:Record<string,Array<["submit"|"approve"|"activate"|"request-release"|"release",string]>>={
    DRAFT:[["submit","Submit for independent approval"]],
    PENDING_APPROVAL:[["approve","Approve independently"]],
    APPROVED:[["activate","Activate hold"]],
    ACTIVE:[["request-release","Request release"]],
    RELEASE_PENDING:[["release","Approve release independently"]],
  };
  return <section className="mt-8 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="text-sm font-semibold text-slate-900">Legal Hold Register · DG-08</h3><p className="mt-1 text-xs leading-5 text-slate-500">Workspace-scoped preservation authority. Holds require separate submission, approval and activation; release is a separate independently decided action.</p></div><button type="button" onClick={()=>void load()} disabled={busy} className="rounded-lg border border-slate-300 px-3 py-2 text-xs">Refresh</button></div>
    {error?<p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-xs text-red-800">{error}</p>:null}
    {notice?<p role="status" className="mt-3 rounded-lg bg-emerald-50 p-3 text-xs text-emerald-800">{notice}</p>:null}
    <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
      <div className="space-y-2"><h4 className="text-xs font-semibold text-slate-800">Existing holds</h4>
        {items.length?items.map(item=><button type="button" key={item.hold_id} onClick={async()=>{try{setSelected(await getDataGovernanceLegalHold(workspaceId,item.hold_id));setError(null);}catch(e){setError(e instanceof Error?e.message:"Could not open hold.");}}} className={"block w-full rounded-lg border p-3 text-left "+(selected?.hold_id===item.hold_id?"border-slate-900 bg-slate-50":"border-slate-200")}>
          <span className="block text-xs font-semibold text-slate-900">{item.hold_reference} · {item.title}</span><span className="mt-1 block text-[10px] text-slate-500">{item.scope_kind.replaceAll("_"," ")} · {item.status.replaceAll("_"," ")}</span>
        </button>):<p className="rounded-lg bg-slate-50 p-3 text-xs text-slate-500">No legal holds have been registered in this workspace.</p>}
      </div>
      <div className="space-y-3">
        {selected?<div className="rounded-lg border border-slate-200 p-3"><div className="flex items-start justify-between gap-2"><div><h4 className="text-xs font-semibold">{selected.hold_reference} · {selected.title}</h4><p className="mt-1 text-[10px] text-slate-500">{selected.status} · {selected.scope_kind}</p></div><button type="button" className="text-xs underline" onClick={()=>setSelected(null)}>Close</button></div>
          <p className="mt-2 text-xs text-slate-600">{selected.legal_basis_type}: {selected.legal_basis_reference}</p><p className="mt-1 text-xs text-slate-600">{selected.rationale}</p>
          {(actions[selected.status]??[]).map(([action,label])=><div key={action} className="mt-3"><input aria-label="Decision reason" value={reason} onChange={e=>setReason(e.target.value)} placeholder="Reason (minimum 5 characters)" className="mb-2 w-full rounded border border-slate-300 px-2 py-2 text-xs"/><button type="button" disabled={busy||reason.trim().length<5} onClick={()=>void run(()=>transitionDataGovernanceLegalHold(workspaceId,selected.hold_id,action,reason),label+" recorded.")} className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white disabled:opacity-40">{label}</button></div>)}
          {selected.status==="ACTIVE"||selected.status==="RELEASE_PENDING"?<div className="mt-4 border-t border-slate-100 pt-3"><h5 className="text-xs font-semibold">Custodian / record-owner acknowledgement</h5><select aria-label="Acknowledgement role" value={ackRole} onChange={e=>setAckRole(e.target.value as "CUSTODIAN"|"RECORD_OWNER")} className="mt-2 rounded border border-slate-300 px-2 py-2 text-xs"><option value="CUSTODIAN">Custodian</option><option value="RECORD_OWNER">Record owner</option></select><textarea value={ack} onChange={e=>setAck(e.target.value)} placeholder="Acknowledgement statement" className="mt-2 w-full rounded border border-slate-300 p-2 text-xs"/><button type="button" disabled={busy||ack.trim().length<5} onClick={()=>void run(()=>acknowledgeDataGovernanceLegalHold(workspaceId,selected.hold_id,ackRole,ack),"Acknowledgement recorded.")} className="mt-2 rounded-lg border border-slate-300 px-3 py-2 text-xs disabled:opacity-40">Record acknowledgement</button></div>:null}
          <div className="mt-3 border-t border-slate-100 pt-2"><h5 className="text-xs font-semibold">Immutable event history</h5>{(selected.events??[]).map((event,i)=><p key={String(event.event_id??i)} className="mt-1 break-all text-[10px] text-slate-500">{String(event.sequence_number)} · {String(event.event_type)} · {String(event.event_sha256)}</p>)}</div>
        </div>:<p className="rounded-lg bg-slate-50 p-3 text-xs text-slate-500">Select a hold to review its evidence, lifecycle and audit history.</p>}
      </div>
    </div>
    <form className="mt-5 grid gap-3 border-t border-slate-200 pt-4 sm:grid-cols-2" onSubmit={e=>{e.preventDefault();void run(async()=>{const result=await createDataGovernanceLegalHold(workspaceId,draft);setSelected(result);setDraft(empty);},"Legal hold draft created.");}}>
      <h4 className="sm:col-span-2 text-xs font-semibold">Create legal hold draft</h4>
      <input aria-label="Hold reference" required minLength={3} value={draft.hold_reference} onChange={e=>setDraft(v=>({...v,hold_reference:e.target.value}))} placeholder="Hold reference" className="rounded-lg border border-slate-300 px-3 py-2 text-xs"/>
      <input aria-label="Hold title" required minLength={3} value={draft.title} onChange={e=>setDraft(v=>({...v,title:e.target.value}))} placeholder="Hold title" className="rounded-lg border border-slate-300 px-3 py-2 text-xs"/>
      <select aria-label="Hold scope" value={draft.scope_kind} onChange={e=>setDraft(v=>({...v,scope_kind:e.target.value as DataGovernanceLegalHoldCreate["scope_kind"],record_type_code:"",source_relation:"",source_record_key:""}))} className="rounded-lg border border-slate-300 px-3 py-2 text-xs"><option value="WORKSPACE">Entire workspace</option><option value="RECORD_FAMILY">Record family</option><option value="EXACT_RECORD">Exact record</option></select>
      {draft.scope_kind!=="WORKSPACE"?<input aria-label="Record type code" required value={draft.record_type_code??""} onChange={e=>setDraft(v=>({...v,record_type_code:e.target.value}))} placeholder="Record type code" className="rounded-lg border border-slate-300 px-3 py-2 text-xs"/>:null}
      {draft.scope_kind==="EXACT_RECORD"?<><input aria-label="Source relation" required value={draft.source_relation??""} onChange={e=>setDraft(v=>({...v,source_relation:e.target.value}))} placeholder="Source relation" className="rounded-lg border border-slate-300 px-3 py-2 text-xs"/><input aria-label="Source record key" required value={draft.source_record_key??""} onChange={e=>setDraft(v=>({...v,source_record_key:e.target.value}))} placeholder="Exact source record key" className="rounded-lg border border-slate-300 px-3 py-2 text-xs"/></>:null}
      <select aria-label="Legal basis type" value={draft.legal_basis_type} onChange={e=>setDraft(v=>({...v,legal_basis_type:e.target.value as DataGovernanceLegalHoldCreate["legal_basis_type"]}))} className="rounded-lg border border-slate-300 px-3 py-2 text-xs"><option value="LAW">Law</option><option value="REGULATION">Regulation</option><option value="COURT_ORDER">Court order</option><option value="CONTRACT">Contract</option><option value="INSTITUTIONAL_POLICY">Institutional policy</option><option value="OTHER">Other</option></select>
      <input aria-label="Legal basis reference" required minLength={3} value={draft.legal_basis_reference} onChange={e=>setDraft(v=>({...v,legal_basis_reference:e.target.value}))} placeholder="Legal basis reference" className="rounded-lg border border-slate-300 px-3 py-2 text-xs"/>
      <textarea aria-label="Legal basis description" value={draft.legal_basis_description??""} onChange={e=>setDraft(v=>({...v,legal_basis_description:e.target.value}))} placeholder="Legal basis description (optional)" className="rounded-lg border border-slate-300 p-2 text-xs"/>
      <textarea aria-label="Preservation rationale" required minLength={10} value={draft.rationale} onChange={e=>setDraft(v=>({...v,rationale:e.target.value}))} placeholder="Preservation rationale" className="rounded-lg border border-slate-300 p-2 text-xs"/>
      <button type="submit" disabled={busy||!canCreate} className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white disabled:opacity-40">{busy?"Saving…":"Create draft hold"}</button>
    </form>
  </section>;
}
