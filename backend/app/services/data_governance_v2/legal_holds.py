"""DG-08 authoritative workspace-scoped legal hold lifecycle."""
from __future__ import annotations
import hashlib, json
from typing import Any
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

class LegalHoldNotFound(LookupError): pass
class LegalHoldConflict(RuntimeError): pass

def _digest(value: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()).hexdigest()

def _event(db: Session, *, workspace_id: int, hold_id: str, actor_user_id: int, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    # Serialize every append on the parent hold row, including the first event.
    parent = db.execute(text("SELECT hold_id FROM public.ttl_dg_legal_holds_v2 WHERE workspace_id=:w AND hold_id=:h FOR UPDATE"), {"w": workspace_id, "h": UUID(hold_id)}).first()
    if parent is None:
        raise LegalHoldNotFound("Legal hold was not found in this workspace.")
    last = db.execute(text("""SELECT sequence_number,event_sha256 FROM public.ttl_dg_legal_hold_events_v2
      WHERE workspace_id=:w AND hold_id=:h ORDER BY sequence_number DESC LIMIT 1"""),
      {"w":workspace_id,"h":UUID(hold_id)}).mappings().first()
    seq = int(last["sequence_number"])+1 if last else 1
    previous = str(last["event_sha256"]) if last else None
    digest = db.execute(text("""SELECT encode(sha256(convert_to(jsonb_build_object(
      'workspace_id',:w,'hold_id',:h::text,'sequence_number',:s,'event_type',:t,
      'actor_user_id',:a,'event_payload',CAST(:p AS jsonb),'previous_event_sha256',:prev
    )::text,'UTF8')),'hex')"""), {
      "w":workspace_id,"h":hold_id,"s":seq,"t":event_type,"a":actor_user_id,
      "p":json.dumps(payload),"prev":previous
    }).scalar()
    row=db.execute(text("""INSERT INTO public.ttl_dg_legal_hold_events_v2
      (workspace_id,hold_id,sequence_number,event_type,actor_user_id,event_payload,previous_event_sha256,event_sha256)
      VALUES (:w,:h,:s,:t,:a,CAST(:p AS jsonb),:prev,:hash) RETURNING event_id::text,event_type,sequence_number,event_sha256,created_at"""),
      {"w":workspace_id,"h":UUID(hold_id),"s":seq,"t":event_type,"a":actor_user_id,"p":json.dumps(payload),"prev":previous,"hash":digest}).mappings().one()
    return dict(row)

def _hold(db: Session, workspace_id: int, hold_id: str, *, lock: bool=False) -> dict[str, Any]:
    row=db.execute(text("""SELECT * FROM public.ttl_dg_legal_holds_v2 WHERE workspace_id=:w AND hold_id=:h """ + ("FOR UPDATE" if lock else "")),
      {"w":workspace_id,"h":UUID(hold_id)}).mappings().first()
    if row is None: raise LegalHoldNotFound("Legal hold was not found in this workspace.")
    return dict(row)

def _serialize(row: dict[str, Any]) -> dict[str, Any]:
    out=dict(row)
    for k,v in list(out.items()):
        if hasattr(v,"isoformat"): out[k]=v.isoformat()
        elif isinstance(v,UUID): out[k]=str(v)
    return out

def create_legal_hold(db: Session, *, workspace_id: int, actor_user_id: int, payload: dict[str,Any]) -> dict[str,Any]:
    if workspace_id<=0 or actor_user_id<=0: raise ValueError("Positive workspace and actor IDs are required.")
    scope=payload["scope_kind"]
    if scope=="RECORD_FAMILY" and not payload.get("record_type_code"): raise ValueError("Record-family scope requires record_type_code.")
    if scope=="EXACT_RECORD" and not all(payload.get(k) for k in ("record_type_code","source_relation","source_record_key")): raise ValueError("Exact-record scope requires record family, relation and record key.")
    try:
      row=db.execute(text("""INSERT INTO public.ttl_dg_legal_holds_v2
       (workspace_id,hold_reference,title,scope_kind,record_type_code,source_relation,source_record_key,
        legal_basis_type,legal_basis_reference,legal_basis_description,rationale,created_by_user_id)
       VALUES (:w,:ref,:title,:scope,:code,:relation,:key,:basis,:basis_ref,:basis_desc,:rationale,:actor)
       RETURNING *"""),{"w":workspace_id,"ref":payload["hold_reference"],"title":payload["title"],"scope":scope,
       "code":payload.get("record_type_code"),"relation":payload.get("source_relation"),"key":payload.get("source_record_key"),
       "basis":payload["legal_basis_type"],"basis_ref":payload["legal_basis_reference"],"basis_desc":payload.get("legal_basis_description"),
       "rationale":payload["rationale"],"actor":actor_user_id}).mappings().one()
      result=_serialize(dict(row)); _event(db,workspace_id=workspace_id,hold_id=result["hold_id"],actor_user_id=actor_user_id,event_type="CREATED",payload={"scope_kind":scope,"legal_basis_reference":payload["legal_basis_reference"]})
      db.commit(); return result
    except IntegrityError as exc: db.rollback(); raise LegalHoldConflict("Hold reference already exists or a hold constraint was violated.") from exc
    except Exception: db.rollback(); raise

def list_legal_holds(db: Session, *, workspace_id: int, status: str|None=None, page_size: int=50, offset: int=0) -> dict[str,Any]:
    if not 1<=page_size<=100 or not 0<=offset<=100000: raise ValueError("Invalid pagination.")
    params={"w":workspace_id,"limit":page_size+1,"offset":offset}; clause="workspace_id=:w"
    if status: clause+=" AND status=:status"; params["status"]=status
    rows=db.execute(text(f"SELECT * FROM public.ttl_dg_legal_holds_v2 WHERE {clause} ORDER BY created_at DESC,hold_id LIMIT :limit OFFSET :offset"),params).mappings().all()
    total=db.execute(text(f"SELECT count(*) FROM public.ttl_dg_legal_holds_v2 WHERE {clause}"),params).scalar()
    return {"workspace_id":workspace_id,"items":[_serialize(dict(x)) for x in rows[:page_size]],"pagination":{"offset":offset,"page_size":page_size,"total_items":int(total or 0),"has_more":len(rows)>page_size,"next_offset":offset+page_size if len(rows)>page_size else None}}

def get_legal_hold(db: Session, *, workspace_id: int, hold_id: str) -> dict[str,Any]:
    row=_hold(db,workspace_id,hold_id)
    events=db.execute(text("SELECT event_id::text,event_type,sequence_number,actor_user_id,event_payload,previous_event_sha256,event_sha256,created_at FROM public.ttl_dg_legal_hold_events_v2 WHERE workspace_id=:w AND hold_id=:h ORDER BY sequence_number"),{"w":workspace_id,"h":UUID(hold_id)}).mappings().all()
    acks=db.execute(text("SELECT acknowledgement_id::text,acknowledgement_role,acknowledged_by_user_id,acknowledgement_text,acknowledged_at FROM public.ttl_dg_legal_hold_acknowledgements_v2 WHERE workspace_id=:w AND hold_id=:h ORDER BY acknowledged_at"),{"w":workspace_id,"h":UUID(hold_id)}).mappings().all()
    return {**_serialize(row),"events":[_serialize(dict(x)) for x in events],"acknowledgements":[_serialize(dict(x)) for x in acks]}

def transition_legal_hold(db: Session, *, workspace_id:int, hold_id:str, actor_user_id:int, action:str, reason:str) -> dict[str,Any]:
    if len(reason.strip())<5: raise ValueError("A substantive reason is required.")
    row=_hold(db,workspace_id,hold_id,lock=True); status=row["status"]; author=int(row["created_by_user_id"])
    if action=="submit":
      if status!="DRAFT" or actor_user_id==author: raise LegalHoldConflict("Only a non-author may submit a draft hold.")
      new="PENDING_APPROVAL"; field="submitted_by_user_id"; stamp="submitted_at"; event="SUBMITTED"
    elif action=="approve":
      if status!="PENDING_APPROVAL" or actor_user_id in {author,int(row["submitted_by_user_id"])}: raise LegalHoldConflict("Approval must be independent of creator and submitter.")
      new="APPROVED"; field="approved_by_user_id"; stamp="approved_at"; event="APPROVED"
    elif action=="activate":
      if status!="APPROVED" or actor_user_id in {author,int(row["submitted_by_user_id"]),int(row["approved_by_user_id"])}: raise LegalHoldConflict("Activation must be independent of creator, submitter and approver.")
      new="ACTIVE"; field="activated_by_user_id"; stamp="activated_at"; event="ACTIVATED"
    elif action=="request_release":
      if status!="ACTIVE": raise LegalHoldConflict("Only an active hold can enter release review.")
      new="RELEASE_PENDING"; field="release_requested_by_user_id"; stamp="release_requested_at"; event="RELEASE_REQUESTED"
    elif action=="release":
      if status!="RELEASE_PENDING" or actor_user_id==row["release_requested_by_user_id"]: raise LegalHoldConflict("Release requires an independent decision-maker.")
      new="RELEASED"; field="released_by_user_id"; stamp="released_at"; event="RELEASED"
    elif action=="reject":
      if status!="PENDING_APPROVAL" or actor_user_id in {author,int(row["submitted_by_user_id"])}: raise LegalHoldConflict("Rejection must be independently decided.")
      new="REJECTED"; field="approved_by_user_id"; stamp="approved_at"; event="REJECTED"
    else: raise ValueError("Unsupported legal hold action.")
    updated=db.execute(text(f"UPDATE public.ttl_dg_legal_holds_v2 SET status=:status,{field}=:actor,{stamp}=clock_timestamp(),updated_at=clock_timestamp(),version=version+1 WHERE workspace_id=:w AND hold_id=:h RETURNING *"),
      {"status":new,"actor":actor_user_id,"w":workspace_id,"h":UUID(hold_id)}).mappings().one()
    _event(db,workspace_id=workspace_id,hold_id=hold_id,actor_user_id=actor_user_id,event_type=event,payload={"reason":reason.strip(),"from":status,"to":new})
    db.commit(); return _serialize(dict(updated))

def acknowledge_legal_hold(db: Session, *, workspace_id:int, hold_id:str, actor_user_id:int, role:str, acknowledgement_text:str) -> dict[str,Any]:
    if role not in {"CUSTODIAN","RECORD_OWNER"} or len(acknowledgement_text.strip())<5: raise ValueError("Valid acknowledgement role and substantive text are required.")
    hold=_hold(db,workspace_id,hold_id)
    if hold["status"] not in {"ACTIVE","RELEASE_PENDING"}: raise LegalHoldConflict("Acknowledgements require an active hold.")
    try:
      row=db.execute(text("""INSERT INTO public.ttl_dg_legal_hold_acknowledgements_v2(workspace_id,hold_id,acknowledgement_role,acknowledged_by_user_id,acknowledgement_text)
       VALUES(:w,:h,:role,:actor,:body) RETURNING acknowledgement_id::text,acknowledgement_role,acknowledged_by_user_id,acknowledgement_text,acknowledged_at"""),
       {"w":workspace_id,"h":UUID(hold_id),"role":role,"actor":actor_user_id,"body":acknowledgement_text.strip()}).mappings().one()
      _event(db,workspace_id=workspace_id,hold_id=hold_id,actor_user_id=actor_user_id,event_type="ACKNOWLEDGED",payload={"role":role,"acknowledgement_id":row["acknowledgement_id"]})
      db.commit(); return _serialize(dict(row))
    except IntegrityError as exc: db.rollback(); raise LegalHoldConflict("This user has already acknowledged this hold in this role.") from exc
    except Exception: db.rollback(); raise

def active_hold_matches(db: Session, *, workspace_id:int, record_type_code:str, source_relation:str, source_record_key:str) -> list[dict[str,Any]]:
    rows=db.execute(text("""SELECT hold_id::text,hold_reference,scope_kind,title FROM public.ttl_dg_legal_holds_v2
      WHERE workspace_id=:w AND status IN('ACTIVE','RELEASE_PENDING') AND
      (scope_kind='WORKSPACE' OR (scope_kind='RECORD_FAMILY' AND record_type_code=:code) OR
       (scope_kind='EXACT_RECORD' AND record_type_code=:code AND source_relation=:relation AND source_record_key=:key))
      ORDER BY created_at,hold_id"""),{"w":workspace_id,"code":record_type_code,"relation":source_relation,"key":source_record_key}).mappings().all()
    return [dict(x) for x in rows]
