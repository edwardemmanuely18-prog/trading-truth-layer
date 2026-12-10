from __future__ import annotations
import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4
from app.services.investigation_center_v2.contracts.report_distribution import (
    ReportDistributionRequest, ReportDistributionApprovalRequest,
    ReportDistributionHandoffRequest, ReportDistributionRevokeRequest,
)
from app.services.investigation_center_v2.domain.report_distribution import (
    ReportDistributionConflict, ReportDistributionValidationError, RECIPIENT_CLASS,
    EXTERNAL_CHANNELS, sha256_json, distribution_event_hash, verify_event_chain, state_from_events,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.reporting_repository import ReportRepository
from app.services.investigation_center_v2.repositories.report_disclosure_repository import ReportDisclosureRepository
from app.services.investigation_center_v2.repositories.report_distribution_repository import ReportDistributionRepository
from app.services.investigation_center_v2.services.report_disclosure import ReportDisclosureService

DISTRIBUTION_QUORUM_POLICY = "IIS_DISTRIBUTION_TWO_DISTINCT_APPROVERS_V2"
REQUIRED_DISTINCT_DISTRIBUTION_APPROVERS = 2

class ReportDistributionService:
    VERSION="1.0.0"
    def __init__(self, db, *, report_repository=None, disclosure_repository=None, distribution_repository=None, disclosure_service=None):
        self.db=db
        self.report_repo=report_repository or ReportRepository(db)
        self.disclosure_repo=disclosure_repository or ReportDisclosureRepository(db)
        self.repo=distribution_repository or ReportDistributionRepository(db)
        self.disclosure_service=disclosure_service or ReportDisclosureService(db)

    def _authorize(self, workspace_id, investigation_id, actor_id, purpose, action):
        return require_case_access(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                                   principal_id=str(actor_id), action=action, purpose=purpose)

    @staticmethod
    def _obj(value, name):
        if isinstance(value,str):
            try: value=json.loads(value)
            except Exception as exc: raise ReportDistributionConflict(f"Stored {name} is not valid JSON") from exc
        if not isinstance(value,Mapping): raise ReportDistributionConflict(f"Stored {name} must be a JSON object")
        return dict(value)

    def _approved_disclosure(self, workspace_id, investigation_id, report_id, version_number, disclosure_id, actor_id, purpose):
        report=self.report_repo.get_report(workspace_id,investigation_id,report_id)
        version=self.report_repo.get_version(workspace_id,investigation_id,report_id,version_number)
        if str(version.get("workflow_status") or "").upper() != "APPROVED":
            raise ReportDistributionConflict("Distribution requires an internally APPROVED immutable report version")
        row=self.disclosure_repo.get(workspace_id,investigation_id,report_id,version_number,disclosure_id)
        if row is None: raise KeyError("IIS report disclosure projection not found")
        if row.get("projection_status") != "PROJECTION_CREATED_NOT_PUBLISHED":
            raise ReportDistributionConflict("Only an unpublished immutable IIS-08-05 projection can enter distribution governance")
        verification=self.disclosure_service.verify_projection(
            workspace_id=workspace_id,investigation_id=investigation_id,report_id=report_id,
            version_number=version_number,disclosure_id=disclosure_id,actor_id=str(actor_id),purpose=purpose)
        if not verification.get("integrity_verified") or verification.get("publication_authorized") is not False:
            raise ReportDistributionConflict("IIS-08-05 disclosure integrity could not be verified or it improperly carries publication authority")
        projection=self._obj(row.get("projection_json"),"projection_json")
        redactions=self._obj(row.get("redaction_manifest_json"),"redaction_manifest_json")
        policy=self._obj(row.get("policy_snapshot_json"),"policy_snapshot_json")
        if policy.get("publication_authorized") is not False or policy.get("external_distribution_supported") is not False:
            raise ReportDistributionConflict("Disclosure policy snapshot is not the accepted projection-only policy")
        if projection.get("publication_authorized") is not False:
            raise ReportDistributionConflict("Disclosure projection cannot assert publication authority")
        return version,row,projection,redactions,policy

    def _snapshot(self, *, workspace_id, investigation_id, report_id, version_number, disclosure_id,
                  version, disclosure, request, actor_id, assignment_id, required_approvals, required_distinct_approvers, request_sha256):
        return {
            "schema_version":"1.0", "distribution_id":f"IIS-RPT-DIST-{uuid4()}",
            "workspace_id":int(workspace_id), "investigation_id":str(investigation_id),
            "report_id":str(report_id), "version_number":int(version_number), "disclosure_id":str(disclosure_id),
            "disclosure_layer":str(disclosure["disclosure_layer"]), "recipient_class":str(disclosure["recipient_class"]),
            "recipient_type":request.recipient_type, "recipient_ref":request.recipient_ref,
            "recipient_organization_ref":request.recipient_organization_ref,
            "recipient_registry_ref":request.recipient_registry_ref, "purpose_code":request.purpose_code,
            "purpose_statement":request.purpose_statement, "delivery_channel":request.delivery_channel,
            "required_approvals":int(required_approvals),
            "required_distinct_approvers":int(required_distinct_approvers),
            "quorum_policy":DISTRIBUTION_QUORUM_POLICY, "requester_user_id":str(actor_id),
            "requester_assignment_id":str(assignment_id), "request_sha256":request_sha256,
            "projection_sha256":str(disclosure["projection_sha256"]).lower(),
            "redaction_manifest_sha256":str(disclosure["redaction_manifest_sha256"]).lower(),
            "policy_sha256":str(disclosure["policy_sha256"]).lower(),
            "document_sha256":str(disclosure["document_sha256"]).lower(),
            "contract_hash":str(disclosure["contract_hash"]).lower(),
            "source_snapshot_sha256":str(disclosure["source_snapshot_sha256"]).lower(),
            "expires_at":request.expires_at.isoformat(), "created_at":datetime.now(timezone.utc).isoformat(),
            "publication_authorized":False, "external_delivery_performed_by_iis":False,
        }

    def _append(self, *, snapshot, event_type, event_payload, actor_id, assignment_id, purpose, idempotency_key):
        wid=int(snapshot["workspace_id"]); iid=str(snapshot["investigation_id"]); did=str(snapshot["distribution_id"])
        self.repo.lock(wid,iid,did)
        previous=self.repo.latest_event(wid,iid,did)
        seq=(int(previous["event_sequence"])+1) if previous else 1
        prev_hash=str(previous["event_sha256"]).lower() if previous else None
        event_id=f"IIS-RPT-DIST-EVT-{uuid4()}"
        event_hash=distribution_event_hash(distribution_id=did,sequence=seq,event_type=event_type,
            snapshot=snapshot,payload=event_payload,previous_hash=prev_hash,
            actor_user_id=str(actor_id),actor_assignment_id=str(assignment_id))
        case=self.report_repo.get_case(wid,iid)
        case_event=append_event(self.db,workspace_id=wid,aggregate_type="CASE",aggregate_id=iid,
            investigation_id=iid,event_type="INVESTIGATION_REPORT_"+event_type,
            actor_id=str(actor_id),correlation_id=case.get("correlation_id"),
            idempotency_key=f"iis08-06:{did}:{sha256_json(idempotency_key)}",
            payload={"distribution_id":did,"distribution_event_id":event_id,"distribution_event_sha256":event_hash,
                     "event_sequence":seq,"event_type":event_type,"report_id":snapshot["report_id"],
                     "version_number":snapshot["version_number"],"disclosure_id":snapshot["disclosure_id"],
                     "recipient_ref":snapshot["recipient_ref"],"purpose_code":snapshot["purpose_code"],
                     "delivery_channel":snapshot["delivery_channel"],**dict(event_payload)})
        row={"distribution_event_id":event_id,"workspace_id":wid,"investigation_id":iid,"distribution_id":did,
            "event_sequence":seq,"event_type":event_type,"report_id":snapshot["report_id"],
            "version_number":snapshot["version_number"],"disclosure_id":snapshot["disclosure_id"],
            "disclosure_layer":snapshot["disclosure_layer"],"recipient_class":snapshot["recipient_class"],
            "recipient_type":snapshot["recipient_type"],"recipient_ref":snapshot["recipient_ref"],
            "recipient_organization_ref":snapshot.get("recipient_organization_ref"),
            "recipient_registry_ref":snapshot.get("recipient_registry_ref"),"purpose_code":snapshot["purpose_code"],
            "purpose_statement":snapshot["purpose_statement"],"delivery_channel":snapshot["delivery_channel"],
            "required_approvals":snapshot["required_approvals"],"requester_user_id":snapshot["requester_user_id"],
            "requester_assignment_id":snapshot["requester_assignment_id"],"actor_user_id":str(actor_id),
            "actor_assignment_id":str(assignment_id),"distribution_snapshot_json":dict(snapshot),
            "event_payload_json":dict(event_payload),"event_sha256":event_hash,"previous_event_sha256":prev_hash,
            "idempotency_key":idempotency_key,"case_event_id":case_event["event_id"],"case_event_hash":case_event["event_hash"]}
        self.repo.insert_event(row)
        return row

    @staticmethod
    def _required_distinct_approvers(snapshot):
        policy=snapshot.get("quorum_policy")
        if policy not in (None, DISTRIBUTION_QUORUM_POLICY):
            raise ReportDistributionConflict("Distribution uses an unsupported approval-quorum policy")
        required=int(snapshot.get("required_distinct_approvers", REQUIRED_DISTINCT_DISTRIBUTION_APPROVERS))
        if required != REQUIRED_DISTINCT_DISTRIBUTION_APPROVERS:
            raise ReportDistributionConflict("IIS distribution requires exactly two distinct approvers")
        return required

    @staticmethod
    def _approval_count(events):
        unique={}
        for event in events:
            if event.get("event_type") != "DISTRIBUTION_APPROVAL_RECORDED":
                continue
            payload=event.get("event_payload_json") or {}
            if isinstance(payload,str):
                payload=json.loads(payload)
            if isinstance(payload,Mapping) and payload.get("decision") == "APPROVE":
                unique[str(event.get("actor_user_id"))]=event
        return len(unique)

    @staticmethod
    def _response(snapshot, events, grant=None):
        chain=verify_event_chain(events)
        required=ReportDistributionService._required_distinct_approvers(snapshot)
        approved_count=ReportDistributionService._approval_count(events)
        legacy_required=int(snapshot.get("required_approvals",1))
        return {"distribution_id":snapshot["distribution_id"],"state":state_from_events(events,grant),
                "snapshot":dict(snapshot),"events":events,"event_chain":chain,
                "grant":grant,"publication_authorized":False,
                "approval_quorum":{
                    "policy":DISTRIBUTION_QUORUM_POLICY,
                    "required_approvals":required,
                    "required_distinct_approvers":required,
                    "approved_count":approved_count,
                    "quorum_status":"VERIFIED" if approved_count >= required and grant else "PENDING",
                    "legacy_schema_required_approvals":legacy_required,
                },
                "external_delivery_performed_by_iis":False,
                "ptl_publication_status":"NOT_PUBLISHED_BY_IIS"}

    def request_distribution(self, *, workspace_id, investigation_id, report_id, version_number,
                             disclosure_id, payload, actor_id, purpose):
        try: request=ReportDistributionRequest.model_validate(payload)
        except Exception as exc: raise ReportDistributionValidationError(str(exc)) from exc
        access=self._authorize(workspace_id,investigation_id,actor_id,purpose,"MANAGE_REPORTS")
        version,disclosure,projection,redactions,policy=self._approved_disclosure(
            workspace_id,investigation_id,report_id,version_number,disclosure_id,actor_id,purpose)
        if RECIPIENT_CLASS[request.recipient_type] != str(disclosure.get("recipient_class")):
            raise ReportDistributionConflict("Recipient type is not compatible with the exact disclosure audience class")
        if str(disclosure.get("disclosure_layer")) == "DETAILED_WORKPAPERS" and not (
            request.recipient_type=="INTERNAL_USER" and request.delivery_channel=="INTERNAL_PORTAL"):
            raise ReportDistributionConflict("Detailed workpapers can only be distributed to an internal user through the internal portal")
        if request.expires_at <= datetime.now(timezone.utc): raise ReportDistributionValidationError("Distribution expiry must be in the future")
        if (request.expires_at-datetime.now(timezone.utc)).total_seconds() > 365*86400: raise ReportDistributionValidationError("Distribution expiry cannot exceed 365 days")
        req_hash=sha256_json(request.model_dump(mode="json"))
        request_idemp="request:"+sha256_json(request.idempotency_key)
        self.repo.lock_request(workspace_id,investigation_id,request_idemp)
        replay=self.repo.get_by_idempotency(workspace_id,investigation_id,request_idemp)
        if replay:
            payload0=self._obj(replay["event_payload_json"],"event_payload_json")
            if payload0.get("request_sha256") != req_hash or str(replay.get("actor_user_id")) != str(actor_id):
                raise ReportDistributionConflict("Distribution idempotency key is bound to a different actor or request")
            did=str(replay["distribution_id"]); events=self.repo.get_events(workspace_id,investigation_id,did)
            snapshot=self._obj(events[0]["distribution_snapshot_json"],"distribution_snapshot_json")
            grant=self.repo.get_grant(workspace_id,investigation_id,did)
            self.db.commit()
            return self._response(snapshot,events,grant)
        # Keep the old database column compatible with its validated CHECK constraint.
        # The authoritative business quorum is separately persisted as two distinct approvers.
        required_schema_approvals = 1 if request.delivery_channel=="INTERNAL_PORTAL" else 2
        required_distinct_approvers = REQUIRED_DISTINCT_DISTRIBUTION_APPROVERS
        snapshot=self._snapshot(workspace_id=workspace_id,investigation_id=investigation_id,report_id=report_id,
            version_number=version_number,disclosure_id=disclosure_id,version=version,disclosure=disclosure,
            request=request,actor_id=actor_id,assignment_id=access["assignment_id"],
            required_approvals=required_schema_approvals,required_distinct_approvers=required_distinct_approvers,
            request_sha256=req_hash)
        payload0={"request_sha256":req_hash,"rationale":request.rationale,"expires_at":request.expires_at.isoformat(),
                  "projection_verified":True,"recipient_registry_attested_as_reference_only":bool(request.recipient_registry_ref),
                  "delivery_channel":request.delivery_channel,"required_approvals":required_schema_approvals,
                  "required_distinct_approvers":required_distinct_approvers,"quorum_policy":DISTRIBUTION_QUORUM_POLICY}
        try:
            self._append(snapshot=snapshot,event_type="DISTRIBUTION_REQUESTED",event_payload=payload0,
                actor_id=actor_id,assignment_id=access["assignment_id"],purpose=purpose,
                idempotency_key=request_idemp)
            self.db.commit()
        except Exception:
            self.db.rollback(); raise
        events=self.repo.get_events(workspace_id,investigation_id,snapshot["distribution_id"])
        return self._response(snapshot,events,None)

    def _load(self, workspace_id, investigation_id, distribution_id):
        events=self.repo.get_events(workspace_id,investigation_id,distribution_id)
        if not events: raise KeyError("IIS report distribution not found")
        chain=verify_event_chain(events)
        snapshot=chain["snapshot"]
        if not snapshot or int(snapshot.get("workspace_id") or -1)!=int(workspace_id): raise ReportDistributionConflict("Distribution workspace binding failed")
        grant=self.repo.get_grant(workspace_id,investigation_id,distribution_id)
        return snapshot,events,grant

    def list_distributions(self, *, workspace_id, investigation_id, actor_id, purpose):
        self._authorize(workspace_id,investigation_id,actor_id,purpose,"READ_REPORTS")
        result=[]
        for latest in self.repo.list_case(workspace_id,investigation_id):
            did=str(latest["distribution_id"]); snap=self._obj(latest["distribution_snapshot_json"],"distribution_snapshot_json")
            events=self.repo.get_events(workspace_id,investigation_id,did); grant=self.repo.get_grant(workspace_id,investigation_id,did)
            verified=verify_event_chain(events)
            result.append({"distribution_id":did,"state":state_from_events(events,grant),
                "report_id":snap.get("report_id"),"version_number":snap.get("version_number"),
                "disclosure_id":snap.get("disclosure_id"),"recipient_type":snap.get("recipient_type"),
                "recipient_ref":snap.get("recipient_ref"),"purpose_code":snap.get("purpose_code"),
                "delivery_channel":snap.get("delivery_channel"),
                "required_approvals":self._required_distinct_approvers(snap),
                "required_distinct_approvers":self._required_distinct_approvers(snap),
                "legacy_schema_required_approvals":snap.get("required_approvals"),
                "quorum_policy":snap.get("quorum_policy",DISTRIBUTION_QUORUM_POLICY),
                "event_count":verified["event_count"],"last_event_type":verified["latest_event_type"]})
        return result

    def get_distribution(self, *, workspace_id, investigation_id, distribution_id, actor_id, purpose):
        self._authorize(workspace_id,investigation_id,actor_id,purpose,"READ_REPORTS")
        snapshot,events,grant=self._load(workspace_id,investigation_id,distribution_id)
        return self._response(snapshot,events,grant)

    def record_approval(self, *, workspace_id, investigation_id, distribution_id, payload, actor_id, purpose):
        try: request=ReportDistributionApprovalRequest.model_validate(payload)
        except Exception as exc: raise ReportDistributionValidationError(str(exc)) from exc
        access=self._authorize(workspace_id,investigation_id,actor_id,purpose,"APPROVE_REPORTS")
        self.repo.lock(workspace_id,investigation_id,distribution_id)
        snapshot,events,grant=self._load(workspace_id,investigation_id,distribution_id)
        idemp="approval:"+str(actor_id)+":"+sha256_json(request.idempotency_key)
        prior_idemp=self.repo.get_by_idempotency(workspace_id,investigation_id,idemp)
        if prior_idemp:
            prior_payload=self._obj(prior_idemp.get("event_payload_json"),"event_payload_json")
            if str(prior_idemp.get("actor_user_id")) != str(actor_id) or prior_payload.get("decision_sha256") != sha256_json(request.model_dump(mode="json")):
                raise ReportDistributionConflict("Approval idempotency key is bound to a different actor or decision")
            self.db.commit()
            return self.get_distribution(workspace_id=workspace_id,investigation_id=investigation_id,distribution_id=distribution_id,actor_id=actor_id,purpose=purpose)
        if grant or any(e.get("event_type") in {"DISTRIBUTION_REJECTED","DISTRIBUTION_REVOKED"} for e in events):
            raise ReportDistributionConflict("Distribution is already decided, granted or revoked")
        if str(snapshot.get("requester_user_id"))==str(actor_id): raise ReportDistributionConflict("Distribution requester cannot approve or reject their own request")
        if datetime.fromisoformat(snapshot["expires_at"]) <= datetime.now(timezone.utc): raise ReportDistributionConflict("Distribution request has expired")
        prior=[e for e in events if e.get("event_type")=="DISTRIBUTION_APPROVAL_RECORDED"]
        if any(str(e.get("actor_user_id"))==str(actor_id) for e in prior): raise ReportDistributionConflict("An approver may record only one decision for a distribution")
        payload0={"decision":request.decision,"rationale":request.rationale,
            "recipient_identity_confirmed":request.recipient_identity_confirmed,
            "purpose_scope_confirmed":request.purpose_scope_confirmed,
            "projection_integrity_confirmed":request.projection_integrity_confirmed,
            "approver_user_id":str(actor_id),"approval_idempotency_key":request.idempotency_key,"decision_sha256":sha256_json(request.model_dump(mode="json"))}
        try:
            self._append(snapshot=snapshot,event_type="DISTRIBUTION_APPROVAL_RECORDED",event_payload=payload0,
                actor_id=actor_id,assignment_id=access["assignment_id"],purpose=purpose,idempotency_key=idemp)
            events=self.repo.get_events(workspace_id,investigation_id,distribution_id)
            if request.decision=="REJECT":
                self._append(snapshot=snapshot,event_type="DISTRIBUTION_REJECTED",event_payload={"rejected_by_user_id":str(actor_id),"rationale":request.rationale},
                    actor_id=actor_id,assignment_id=access["assignment_id"],purpose=purpose,idempotency_key="reject-final:"+sha256_json(request.idempotency_key))
            else:
                approvals=[e for e in events if e.get("event_type")=="DISTRIBUTION_APPROVAL_RECORDED" and self._obj(e.get("event_payload_json"),"event_payload_json").get("decision")=="APPROVE"]
                unique={str(e.get("actor_user_id")):e for e in approvals}
                if len(unique)>=self._required_distinct_approvers(snapshot):
                    manifest=[]
                    for uid,e in sorted(unique.items()):
                        ep=self._obj(e["event_payload_json"],"event_payload_json")
                        manifest.append({"approver_user_id":uid,"approval_event_id":e["distribution_event_id"],
                            "approval_event_sha256":e["event_sha256"],"rationale_sha256":sha256_json(ep.get("rationale")),
                            "recipient_identity_confirmed":ep.get("recipient_identity_confirmed"),
                            "purpose_scope_confirmed":ep.get("purpose_scope_confirmed"),
                            "projection_integrity_confirmed":ep.get("projection_integrity_confirmed")})
                    approval_manifest_hash=sha256_json(manifest)
                    approved_event=self._append(snapshot=snapshot,event_type="DISTRIBUTION_APPROVED",
                        event_payload={"approved_count":len(manifest),"required_approvals":snapshot["required_approvals"],
                                       "required_distinct_approvers":self._required_distinct_approvers(snapshot),
                                       "quorum_policy":DISTRIBUTION_QUORUM_POLICY,
                                       "approval_manifest_sha256":approval_manifest_hash,"approval_manifest":manifest},
                        actor_id=actor_id,assignment_id=access["assignment_id"],purpose=purpose,
                        idempotency_key="approved-final:"+approval_manifest_hash)
                    grant={"grant_id":f"IIS-RPT-GRANT-{uuid4()}","workspace_id":workspace_id,
                        "investigation_id":investigation_id,"distribution_id":distribution_id,
                        "report_id":snapshot["report_id"],"version_number":snapshot["version_number"],
                        "disclosure_id":snapshot["disclosure_id"],"disclosure_layer":snapshot["disclosure_layer"],
                        "recipient_class":snapshot["recipient_class"],"recipient_type":snapshot["recipient_type"],
                        "recipient_ref":snapshot["recipient_ref"],"recipient_organization_ref":snapshot.get("recipient_organization_ref"),
                        "recipient_registry_ref":snapshot.get("recipient_registry_ref"),"purpose_code":snapshot["purpose_code"],
                        "delivery_channel":snapshot["delivery_channel"],"projection_sha256":snapshot["projection_sha256"],
                        "redaction_manifest_sha256":snapshot["redaction_manifest_sha256"],"policy_sha256":snapshot["policy_sha256"],
                        "document_sha256":snapshot["document_sha256"],"contract_hash":snapshot["contract_hash"],
                        "source_snapshot_sha256":snapshot["source_snapshot_sha256"],"required_approvals":snapshot["required_approvals"],
                        "approved_count":len(manifest),"approval_manifest_json":manifest,
                        "approval_manifest_sha256":approval_manifest_hash,"approval_event_id":approved_event["distribution_event_id"],
                        "approval_event_sha256":approved_event["event_sha256"],"requester_user_id":snapshot["requester_user_id"],
                        "requester_assignment_id":snapshot["requester_assignment_id"],"approved_by_user_id":str(actor_id),
                        "approved_by_assignment_id":str(access["assignment_id"]),
                        "expires_at":datetime.fromisoformat(snapshot["expires_at"])}
                    self.repo.insert_grant(grant)
            self.db.commit()
        except Exception:
            self.db.rollback(); raise
        return self.get_distribution(workspace_id=workspace_id,investigation_id=investigation_id,
            distribution_id=distribution_id,actor_id=actor_id,purpose=purpose)

    def record_handoff(self, *, workspace_id, investigation_id, distribution_id, payload, actor_id, purpose):
        try: request=ReportDistributionHandoffRequest.model_validate(payload)
        except Exception as exc: raise ReportDistributionValidationError(str(exc)) from exc
        access=self._authorize(workspace_id,investigation_id,actor_id,purpose,"MANAGE_REPORTS")
        self.repo.lock(workspace_id,investigation_id,distribution_id)
        snapshot,events,grant=self._load(workspace_id,investigation_id,distribution_id)
        idemp="handoff:"+sha256_json(request.idempotency_key)
        prior_idemp=self.repo.get_by_idempotency(workspace_id,investigation_id,idemp)
        if prior_idemp:
            prior_payload=self._obj(prior_idemp.get("event_payload_json"),"event_payload_json")
            if prior_payload.get("request_sha256") != sha256_json(request.model_dump(mode="json")) or str(prior_idemp.get("actor_user_id")) != str(actor_id):
                raise ReportDistributionConflict("Handoff idempotency key is bound to a different actor or receipt")
            self.db.commit()
            return self.get_distribution(workspace_id=workspace_id,investigation_id=investigation_id,distribution_id=distribution_id,actor_id=actor_id,purpose=purpose)
        if not grant: raise ReportDistributionConflict("Controlled hand-off requires a completed recipient grant")
        if any(e.get("event_type")=="DISTRIBUTION_REVOKED" for e in events): raise ReportDistributionConflict("Revoked distribution cannot be handed off")
        if datetime.fromisoformat(snapshot["expires_at"]) <= datetime.now(timezone.utc): raise ReportDistributionConflict("Recipient grant has expired")
        channel=snapshot["delivery_channel"]
        if channel=="INTERNAL_PORTAL":
            if request.result!="ACKNOWLEDGED" or request.adapter_ref or request.ptl_intake_ref:
                raise ReportDistributionValidationError("Internal portal hand-off requires ACKNOWLEDGED and only an opaque receipt_ref")
            event_type="INTERNAL_PORTAL_ACKNOWLEDGEMENT_RECORDED"
            payload0={"result":request.result,"receipt_ref":request.receipt_ref,"rationale":request.rationale,
                      "external_delivery_performed":False}
        elif channel=="SECURE_EXTERNAL_ADAPTER":
            if request.result not in {"ACCEPTED","REJECTED"} or not request.adapter_ref or not request.receipt_sha256 or request.ptl_intake_ref:
                raise ReportDistributionValidationError("Secure adapter hand-off requires adapter_ref, receipt_ref, receipt_sha256 and ACCEPTED/REJECTED result")
            event_type="SECURE_ADAPTER_HANDOFF_RECORDED"
            payload0={"result":request.result,"adapter_ref":request.adapter_ref,"receipt_ref":request.receipt_ref,
                      "receipt_sha256":request.receipt_sha256,"rationale":request.rationale,
                      "verification_status":"ADAPTER_RECEIPT_REFERENCE_RECORDED_NOT_INDEPENDENTLY_VERIFIED",
                      "external_delivery_performed_by_iis":False}
        elif channel=="PTL_PUBLICATION_HANDOFF":
            if request.result not in {"ACCEPTED","REJECTED"} or not request.ptl_intake_ref or request.adapter_ref:
                raise ReportDistributionValidationError("PTL hand-off requires ptl_intake_ref and ACCEPTED/REJECTED result")
            event_type="PTL_HANDOFF_RECORDED"
            payload0={"result":request.result,"ptl_intake_ref":request.ptl_intake_ref,"receipt_ref":request.receipt_ref,
                      "rationale":request.rationale,"publication_status":"PENDING_PTL_INDEPENDENT_REVIEW_NOT_PUBLISHED",
                      "public_url_created":False}
        else: raise ReportDistributionConflict("Unsupported controlled delivery channel")
        payload0["request_sha256"] = sha256_json(request.model_dump(mode="json"))
        try:
            self._append(snapshot=snapshot,event_type=event_type,event_payload=payload0,actor_id=actor_id,
                assignment_id=access["assignment_id"],purpose=purpose,idempotency_key=idemp)
            self.db.commit()
        except Exception: self.db.rollback(); raise
        return self.get_distribution(workspace_id=workspace_id,investigation_id=investigation_id,
            distribution_id=distribution_id,actor_id=actor_id,purpose=purpose)

    def revoke_distribution(self, *, workspace_id, investigation_id, distribution_id, payload, actor_id, purpose):
        try: request=ReportDistributionRevokeRequest.model_validate(payload)
        except Exception as exc: raise ReportDistributionValidationError(str(exc)) from exc
        access=self._authorize(workspace_id,investigation_id,actor_id,purpose,"APPROVE_REPORTS")
        self.repo.lock(workspace_id,investigation_id,distribution_id)
        snapshot,events,grant=self._load(workspace_id,investigation_id,distribution_id)
        if not grant: raise ReportDistributionConflict("Only an approved recipient grant can be revoked")
        if str(snapshot.get("requester_user_id"))==str(actor_id): raise ReportDistributionConflict("Distribution requester cannot revoke their own request")
        if any(e.get("event_type")=="DISTRIBUTION_REVOKED" for e in events):
            self.db.commit()
            return self._response(snapshot,events,grant)
        delivered=any(e.get("event_type") in {"INTERNAL_PORTAL_ACKNOWLEDGEMENT_RECORDED","SECURE_ADAPTER_HANDOFF_RECORDED","PTL_HANDOFF_RECORDED"} for e in events)
        payload0={"rationale":request.rationale,"grant_id":grant["grant_id"],"delivered_or_handed_off":delivered,
            "ptl_withdrawal_required_not_executed":snapshot["delivery_channel"]=="PTL_PUBLICATION_HANDOFF" and delivered,
            "external_recall_required_not_executed":snapshot["delivery_channel"]=="SECURE_EXTERNAL_ADAPTER" and delivered,
            "external_recall_performed_by_iis":False}
        try:
            self._append(snapshot=snapshot,event_type="DISTRIBUTION_REVOKED",event_payload=payload0,
                actor_id=actor_id,assignment_id=access["assignment_id"],purpose=purpose,
                idempotency_key="revoke:"+sha256_json(request.idempotency_key))
            self.db.commit()
        except Exception: self.db.rollback(); raise
        return self.get_distribution(workspace_id=workspace_id,investigation_id=investigation_id,
            distribution_id=distribution_id,actor_id=actor_id,purpose=purpose)

__all__=["ReportDistributionService"]
