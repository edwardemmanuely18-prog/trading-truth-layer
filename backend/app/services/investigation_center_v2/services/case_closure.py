from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from app.services.investigation_center_v2.contracts.case_closure import (
    CaseClosureRequest, CaseClosureDecision, CaseReopeningRequest, CaseReopeningDecision,
)
from app.services.investigation_center_v2.domain.case_closure import (
    CaseClosureConflict, CaseClosureValidationError, CLOSED_CASE_STATUSES,
    CLOSURE_STATUS_BY_DISPOSITION, canonical_json, sha256_json,
    lifecycle_event_hash, verify_lifecycle_chain, evaluate_closure_readiness,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.case_closure_repository import CaseClosureRepository


class CaseClosureService:
    VERSION = "1.0.0"

    def __init__(self, db, *, repository=None):
        self.db = db
        self.repo = repository or CaseClosureRepository(db)

    def _authorize(self, workspace_id, investigation_id, actor_id, purpose, action):
        return require_case_access(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                                   principal_id=str(actor_id), action=action, purpose=purpose)

    @staticmethod
    def _json_object(value, name):
        if isinstance(value, str):
            try: value = json.loads(value)
            except Exception as exc: raise CaseClosureConflict(f"Stored {name} is not valid JSON") from exc
        if not isinstance(value, Mapping):
            raise CaseClosureConflict(f"Stored {name} must be a JSON object")
        return dict(value)

    def _inputs(self, workspace_id, investigation_id, *, for_update=False):
        case = self.repo.get_case(workspace_id, investigation_id, for_update=for_update)
        mandate = self.repo.get_mandate(workspace_id, investigation_id, case.get("current_mandate_version"))
        scope = self.repo.get_scope(workspace_id, investigation_id, case.get("current_scope_version"))
        jurisdiction = self.repo.get_jurisdiction_summary(workspace_id, investigation_id,
                                                          mandate.get("mandate_version") if mandate else None)
        workplan = self.repo.get_workplan(workspace_id, investigation_id, case.get("current_workplan_version"))
        findings = self.repo.list_current_findings(workspace_id, investigation_id)
        conclusions = self.repo.list_current_conclusions(workspace_id, investigation_id)
        actions = self.repo.list_actions(workspace_id, investigation_id)
        report = self.repo.get_approved_report(workspace_id, investigation_id)
        generation = self.repo.get_generation_run(workspace_id, investigation_id, report["report_id"], int(report["version_number"])) if report else None
        referrals = self.repo.get_origin_referral(case)
        distribution_history = self.repo.get_report_distribution_history(
            workspace_id, investigation_id,
            report.get("report_id") if report else None,
            int(report["version_number"]) if report else None,
        )
        readiness = evaluate_closure_readiness(case=case, mandate=mandate, scope=scope,
            jurisdiction=jurisdiction, workplan=workplan, findings=findings, conclusions=conclusions,
            actions=actions, approved_report=report, generation=generation, referrals=referrals)
        readiness["report_distribution_history_sha256"] = distribution_history["history_sha256"]
        readiness["report_distribution_event_count"] = distribution_history.get("event_count", 0)
        readiness["report_recipient_grant_count"] = distribution_history.get("recipient_grant_count", 0)
        return {
            "case": case, "mandate": mandate, "scope": scope, "jurisdiction": jurisdiction,
            "workplan": workplan, "findings": findings, "conclusions": conclusions,
            "actions": actions, "report": report, "generation": generation,
            "referrals": referrals, "distribution_history": distribution_history, "readiness": readiness,
        }

    @staticmethod
    def _extra_disposition_checks(readiness, disposition):
        result = json.loads(canonical_json(readiness))
        blockers = list(result["blockers"])
        actions = result.get("action_summary", {})
        active = int(actions.get("active_outstanding") or 0)
        if disposition == "RESOLVED" and active:
            blockers.append({"code": "ACTIONS_NOT_RESOLVED", "passed": False, "blocking": True,
                             "detail": f"{active} actions remain outstanding; use CLOSED_WITH_OUTSTANDING_ACTIONS only when fully accountable"})
        if disposition == "CLOSED_WITH_OUTSTANDING_ACTIONS" and active == 0:
            blockers.append({"code": "NO_OUTSTANDING_ACTIONS", "passed": False, "blocking": True,
                             "detail": "CLOSED_WITH_OUTSTANDING_ACTIONS requires at least one outstanding action"})
        result["blockers"] = blockers
        result["ready"] = len(blockers) == 0
        result["disposition"] = disposition
        return result

    def get_closure_readiness(self, *, workspace_id, investigation_id, actor_id, purpose):
        self._authorize(workspace_id, investigation_id, actor_id, purpose, "READ")
        state = self._inputs(workspace_id, investigation_id)
        output = state["readiness"]
        latest = self.repo.latest_snapshot(workspace_id, investigation_id)
        output["latest_final_snapshot"] = ({"snapshot_id": latest["snapshot_id"],
            "snapshot_sequence": latest["snapshot_sequence"], "disposition": latest["disposition"],
            "snapshot_sha256": latest["snapshot_sha256"]} if latest else None)
        output["case_status"] = str(state["case"].get("status") or "")
        return output

    def _load_lifecycle(self, workspace_id, investigation_id, lifecycle_id):
        events = self.repo.list_lifecycle_events(workspace_id, investigation_id, lifecycle_id)
        if not events:
            raise KeyError("IIS case lifecycle operation not found")
        verify_lifecycle_chain(events)
        snapshot_event = next((e for e in reversed(events) if e.get("snapshot_id")), None)
        snapshot = self.repo.get_snapshot(workspace_id, investigation_id, snapshot_event["snapshot_id"]) if snapshot_event else None
        if snapshot:
            snapshot_json = self._json_object(snapshot.get("snapshot_json"), "final snapshot")
            if sha256_json(snapshot_json) != str(snapshot.get("snapshot_sha256") or "").lower():
                raise CaseClosureConflict("Preserved final snapshot SHA-256 verification failed")
            snapshot["snapshot_json"] = snapshot_json
        return events, snapshot

    def _append_event(self, *, workspace_id, investigation_id, lifecycle_id, lifecycle_type,
                      event_type, snapshot_id, disposition, requester_user_id, requester_assignment_id,
                      actor_id, actor_assignment_id, purpose, event_payload, idempotency_key):
        self.repo.lock_case(workspace_id, investigation_id)
        previous = self.repo.latest_lifecycle_event(workspace_id, investigation_id, lifecycle_id)
        sequence = int(previous["event_sequence"]) + 1 if previous else 1
        previous_hash = str(previous["event_sha256"]).lower() if previous else None
        event_id = f"IIS-CASE-LC-EVT-{uuid4()}"
        event_hash = lifecycle_event_hash(lifecycle_id=lifecycle_id, sequence=sequence,
            event_type=event_type, payload=event_payload, previous_hash=previous_hash,
            actor_user_id=str(actor_id), actor_assignment_id=str(actor_assignment_id))
        case = self.repo.get_case(workspace_id, investigation_id)
        case_event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE",
            aggregate_id=investigation_id, investigation_id=investigation_id,
            event_type="INVESTIGATION_" + event_type, actor_id=str(actor_id),
            correlation_id=case.get("correlation_id"),
            idempotency_key=f"iis08-07:{lifecycle_id}:{sha256_json(idempotency_key)}",
            payload={"lifecycle_id": lifecycle_id, "lifecycle_type": lifecycle_type,
                     "lifecycle_event_id": event_id, "lifecycle_event_sha256": event_hash,
                     "event_sequence": sequence, "event_type": event_type,
                     "snapshot_id": snapshot_id, "disposition": disposition, **dict(event_payload)})
        self.repo.insert_event({
            "lifecycle_event_id": event_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
            "lifecycle_id": lifecycle_id, "lifecycle_type": lifecycle_type, "event_sequence": sequence,
            "event_type": event_type, "snapshot_id": snapshot_id, "disposition": disposition,
            "requester_user_id": str(requester_user_id), "requester_assignment_id": str(requester_assignment_id),
            "actor_user_id": str(actor_id), "actor_assignment_id": str(actor_assignment_id),
            "event_payload_json": dict(event_payload), "event_sha256": event_hash,
            "previous_event_sha256": previous_hash, "idempotency_key": idempotency_key,
            "case_event_id": case_event["event_id"], "case_event_hash": case_event["event_hash"],
        })
        return {"lifecycle_event_id": event_id, "event_sequence": sequence, "event_sha256": event_hash,
                "case_event_id": case_event["event_id"], "case_event_hash": case_event["event_hash"]}

    @staticmethod
    def _response(lifecycle_id, lifecycle_type, events, snapshot=None):
        chain = verify_lifecycle_chain(events)
        return {"lifecycle_id": lifecycle_id, "lifecycle_type": lifecycle_type,
                "state": str(events[-1]["event_type"]), "events": events, "event_chain": chain,
                "final_snapshot": snapshot, "prior_snapshot_preserved": True}

    def request_closure(self, *, workspace_id, investigation_id, payload, actor_id, purpose):
        try: request = CaseClosureRequest.model_validate(payload)
        except Exception as exc: raise CaseClosureValidationError(str(exc)) from exc
        access = self._authorize(workspace_id, investigation_id, actor_id, purpose, "MANAGE_CASE")
        self.repo.lock_case(workspace_id, investigation_id)
        state = self._inputs(workspace_id, investigation_id, for_update=True)
        readiness = self._extra_disposition_checks(state["readiness"], request.disposition)
        if not readiness["ready"]:
            raise CaseClosureConflict("Closure is blocked by unmet criteria: " + "; ".join(x["code"] for x in readiness["blockers"]))
        request_hash = sha256_json(request.model_dump(mode="json"))
        idemp = "closure-request:" + sha256_json(request.idempotency_key)
        replay = self.repo.find_idempotency(workspace_id, investigation_id, idemp)
        if replay:
            previous_payload = self._json_object(replay["event_payload_json"], "event_payload_json")
            if previous_payload.get("request_sha256") != request_hash or str(replay["actor_user_id"]) != str(actor_id):
                raise CaseClosureConflict("Closure idempotency key is bound to another request or actor")
            events, snapshot = self._load_lifecycle(workspace_id, investigation_id, replay["lifecycle_id"])
            self.db.commit()
            return self._response(replay["lifecycle_id"], "CLOSURE", events, snapshot)
        lifecycle_id = f"IIS-CASE-CLOSE-{uuid4()}"
        payload0 = {"request_sha256": request_hash, "disposition": request.disposition,
                    "rationale": request.rationale, "outstanding_action_treatment": request.outstanding_action_treatment,
                    "readiness_sha256": sha256_json(readiness), "readiness_snapshot": readiness,
                    "requested_at": datetime.now(timezone.utc).isoformat()}
        try:
            self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                lifecycle_id=lifecycle_id, lifecycle_type="CLOSURE", event_type="CLOSURE_REQUESTED",
                snapshot_id=None, disposition=request.disposition, requester_user_id=actor_id,
                requester_assignment_id=access["assignment_id"], actor_id=actor_id,
                actor_assignment_id=access["assignment_id"], purpose=purpose,
                event_payload=payload0, idempotency_key=idemp)
            self.db.commit()
        except Exception:
            self.db.rollback(); raise
        events, snapshot = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
        return self._response(lifecycle_id, "CLOSURE", events, snapshot)

    def _build_final_snapshot(self, *, state, lifecycle_id, request_event, approver_id,
                              approver_assignment_id, disposition, rationale, readiness_snapshot):
        case = state["case"]
        report = state["report"]
        generation = state["generation"]
        if not report or not generation:
            raise CaseClosureConflict("Final snapshot requires an approved report and completed report generation run")
        event_head = self.repo.get_case_event_head(int(case["workspace_id"]), str(case["investigation_id"]))
        latest = self.repo.latest_snapshot(int(case["workspace_id"]), str(case["investigation_id"]))
        snapshot_sequence = int(latest["snapshot_sequence"]) + 1 if latest else 1
        prior_snapshot_id = str(latest["snapshot_id"]) if latest else None
        findings = [{k: f.get(k) for k in ("finding_id", "finding_version", "workflow_status", "outcome", "payload_hash", "scope_version_id", "scope_version_number")} for f in state["findings"]]
        conclusions = [{k: c.get(k) for k in ("conclusion_id", "conclusion_version", "workflow_status", "outcome", "payload_hash", "scope_version_id", "scope_version_number")} for c in state["conclusions"]]
        actions = [{"action_id": a.get("action_id"), "current_version": a.get("current_version"),
                    "current_status": a.get("current_status"), "completion_validation_status": a.get("completion_validation_status"),
                    "issue_resolution_status": a.get("issue_resolution_status"), "plan_hash": a.get("plan_hash"),
                    "action_plan": a.get("action_plan")} for a in state["actions"]]
        snapshot = {
            "schema_version": "1.0", "snapshot_id": f"IIS-CASE-SNAPSHOT-{uuid4()}",
            "snapshot_sequence": snapshot_sequence, "workspace_id": int(case["workspace_id"]),
            "investigation_id": str(case["investigation_id"]), "closure_id": lifecycle_id,
            "prior_snapshot_id": prior_snapshot_id, "disposition": disposition,
            "closure_rationale": rationale, "case": {
                "status_before_close": str(case.get("status") or ""),
                "case_type": case.get("case_type"), "title": case.get("title"), "summary": case.get("summary"),
                "case_classification": case.get("case_classification"), "case_purpose": case.get("case_purpose"),
                "claim_id": case.get("claim_id"), "claim_version": case.get("version_number"),
                "subject_reference": case.get("subject_reference_json"),
                "authority_status": case.get("authority_status"),
                "current_mandate_version": case.get("current_mandate_version"),
                "current_scope_version": case.get("current_scope_version"),
                "current_workplan_version": case.get("current_workplan_version"),
                "composite_snapshot_id": case.get("composite_snapshot_id"),
            },
            "mandate": ({"mandate_id": state["mandate"].get("mandate_id"),
                         "mandate_version": state["mandate"].get("mandate_version"),
                         "mandate_hash": state["mandate"].get("mandate_hash"), "status": state["mandate"].get("status")} if state["mandate"] else None),
            "scope": ({"scope_version_id": state["scope"].get("scope_version_id"),
                       "version_number": state["scope"].get("version_number"),
                       "scope_hash": state["scope"].get("scope_hash"), "status": state["scope"].get("status")} if state["scope"] else None),
            "jurisdiction_assessments": state["jurisdiction"].get("assessments", []),
            "workplan": ({"workplan_id": state["workplan"].get("workplan_id"),
                          "version_number": state["workplan"].get("version_number"),
                          "plan_hash": state["workplan"].get("plan_hash"), "status": state["workplan"].get("status")} if state["workplan"] else None),
            "findings": findings, "conclusions": conclusions, "actions": actions,
            "referrals": state["referrals"],
            "report": {"report_id": report["report_id"], "version_number": report["version_number"],
                       "workflow_status": report["workflow_status"], "contract_hash": report["contract_hash"],
                       "source_snapshot_sha256": report["source_snapshot_sha256"],
                       "source_snapshot_id": (report.get("source_snapshot_json") or {}).get("snapshot_id"),
                       "methodology_sha256": sha256_json(report.get("methodology_json") or {}),
                       "generation_run_id": generation["generation_run_id"], "document_id": generation["document_id"],
                       "document_sha256": generation["document_sha256"], "artifact_id": generation["artifact_id"],
                       "artifact_sha256": generation["artifact_sha256"], "artifact_byte_length": generation["artifact_byte_length"],
                       "generated_at": generation.get("generated_at")},
            "closure_readiness": readiness_snapshot,
            "outstanding_action_treatment": self._json_object(request_event["event_payload_json"], "closure request payload").get("outstanding_action_treatment", "NONE"),
            "report_approval": {
                "report_approval_id": report.get("report_approval_id"),
                "approver_user_id": report.get("approver_user_id"),
                "approver_assignment_id": report.get("approver_assignment_id"),
                "approved_at": report.get("approved_at"),
            },
            "report_distribution_history": state["distribution_history"],
            "request_event_id": request_event["lifecycle_event_id"],
            "requested_by_user_id": str(request_event["requester_user_id"]),
            "approved_by_user_id": str(approver_id), "approved_by_assignment_id": str(approver_assignment_id),
            "source_case_event_high_watermark": int(event_head.get("event_sequence") or 0),
            "source_case_event_head_sha256": event_head.get("event_hash"),
            "canonical_evidence_payloads_copied": False,
            "external_delivery_or_publication_authorized": False,
            "snapshot_created_at": datetime.now(timezone.utc).isoformat(),
        }
        return snapshot, snapshot_sequence, prior_snapshot_id, event_head

    def decide_closure(self, *, workspace_id, investigation_id, lifecycle_id, payload, actor_id, purpose):
        try: decision = CaseClosureDecision.model_validate(payload)
        except Exception as exc: raise CaseClosureValidationError(str(exc)) from exc
        access = self._authorize(workspace_id, investigation_id, actor_id, purpose, "APPROVE")
        self.repo.lock_case(workspace_id, investigation_id)
        events, _ = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
        request_event = events[0]
        request_payload = self._json_object(request_event["event_payload_json"], "closure request payload")
        if request_event["lifecycle_type"] != "CLOSURE" or request_event["event_type"] != "CLOSURE_REQUESTED":
            raise CaseClosureConflict("Closure lifecycle request is invalid")
        idemp = "closure-decision:" + str(actor_id) + ":" + sha256_json(decision.idempotency_key)
        replay = self.repo.find_idempotency(workspace_id, investigation_id, idemp)
        if replay:
            prior = self._json_object(replay["event_payload_json"], "closure decision payload")
            if prior.get("decision_sha256") != sha256_json(decision.model_dump(mode="json")):
                raise CaseClosureConflict("Closure decision idempotency key is bound to a different decision")
            updated, snap = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
            self.db.commit()
            return self._response(lifecycle_id, "CLOSURE", updated, snap)
        if len(events) != 1 or events[-1]["event_type"] != "CLOSURE_REQUESTED":
            raise CaseClosureConflict("Closure request is no longer awaiting approval")
        if str(request_event["requester_user_id"]) == str(actor_id):
            raise CaseClosureConflict("Closure requester cannot approve or reject their own closure")
        try:
            if decision.decision == "REJECT":
                self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                    lifecycle_id=lifecycle_id, lifecycle_type="CLOSURE", event_type="CLOSURE_REJECTED",
                    snapshot_id=None, disposition=request_event.get("disposition"),
                    requester_user_id=request_event["requester_user_id"], requester_assignment_id=request_event["requester_assignment_id"],
                    actor_id=actor_id, actor_assignment_id=access["assignment_id"], purpose=purpose,
                    event_payload={"decision": "REJECT", "rationale": decision.rationale,
                                   "decision_sha256": sha256_json(decision.model_dump(mode="json"))}, idempotency_key=idemp)
                self.db.commit()
            else:
                state = self._inputs(workspace_id, investigation_id, for_update=True)
                disposition = str(request_event.get("disposition") or "")
                readiness = self._extra_disposition_checks(state["readiness"], disposition)
                if not readiness["ready"]:
                    raise CaseClosureConflict("Closure criteria changed after request; submit a new closure request. Blockers: " + "; ".join(x["code"] for x in readiness["blockers"]))
                if sha256_json(readiness) != request_payload.get("readiness_sha256"):
                    raise CaseClosureConflict("Closure source state changed after request; create a new closure request to preserve a fresh final snapshot")
                snapshot, sequence, _, event_head = self._build_final_snapshot(
                    state=state, lifecycle_id=lifecycle_id, request_event=request_event,
                    approver_id=actor_id, approver_assignment_id=access["assignment_id"],
                    disposition=disposition, rationale=str(request_payload["rationale"]),
                    readiness_snapshot=request_payload.get("readiness_snapshot", readiness))
                case = state["case"]
                target_status = CLOSURE_STATUS_BY_DISPOSITION[disposition]
                snapshot_row = {
                    "snapshot_id": snapshot["snapshot_id"], "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "closure_id": lifecycle_id,
                    "snapshot_sequence": sequence, "disposition": disposition,
                    "case_status_before": str(case["status"]), "case_status_after": target_status,
                    "snapshot_json": snapshot, "snapshot_sha256": sha256_json(snapshot),
                    "source_event_high_watermark": int(event_head.get("event_sequence") or 0),
                    "source_event_head_hash": event_head.get("event_hash"),
                    "report_id": state["report"]["report_id"], "report_version_number": state["report"]["version_number"],
                    "report_contract_hash": state["report"]["contract_hash"],
                    "report_source_snapshot_sha256": state["report"]["source_snapshot_sha256"],
                    "generation_run_id": state["generation"]["generation_run_id"],
                    "document_id": state["generation"]["document_id"], "document_sha256": state["generation"]["document_sha256"],
                    "artifact_id": state["generation"]["artifact_id"], "artifact_sha256": state["generation"]["artifact_sha256"],
                    "requested_by_user_id": str(request_event["requester_user_id"]),
                    "requested_by_assignment_id": str(request_event["requester_assignment_id"]),
                    "approved_by_user_id": str(actor_id), "approved_by_assignment_id": str(access["assignment_id"]),
                }
                self.repo.insert_snapshot(snapshot_row)
                self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                    lifecycle_id=lifecycle_id, lifecycle_type="CLOSURE", event_type="CLOSURE_APPROVAL_RECORDED",
                    snapshot_id=snapshot["snapshot_id"], disposition=disposition,
                    requester_user_id=request_event["requester_user_id"], requester_assignment_id=request_event["requester_assignment_id"],
                    actor_id=actor_id, actor_assignment_id=access["assignment_id"], purpose=purpose,
                    event_payload={"decision": "APPROVE", "rationale": decision.rationale,
                                   "decision_sha256": sha256_json(decision.model_dump(mode="json")),
                                   "snapshot_sha256": snapshot_row["snapshot_sha256"],
                                   "source_readiness_sha256": sha256_json(readiness)}, idempotency_key=idemp)
                self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                    lifecycle_id=lifecycle_id, lifecycle_type="CLOSURE", event_type="CASE_CLOSED",
                    snapshot_id=snapshot["snapshot_id"], disposition=disposition,
                    requester_user_id=request_event["requester_user_id"], requester_assignment_id=request_event["requester_assignment_id"],
                    actor_id=actor_id, actor_assignment_id=access["assignment_id"], purpose=purpose,
                    event_payload={"snapshot_sha256": snapshot_row["snapshot_sha256"],
                                   "case_status_before": str(case["status"]), "case_status_after": target_status,
                                   "disposition": disposition}, idempotency_key=idemp + ":closed")
                self.repo.update_case_status(workspace_id, investigation_id, str(case["status"]), target_status)
                self.db.commit()
        except Exception:
            self.db.rollback(); raise
        updated, snap = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
        return self._response(lifecycle_id, "CLOSURE", updated, snap)

    def request_reopening(self, *, workspace_id, investigation_id, payload, actor_id, purpose):
        try: request = CaseReopeningRequest.model_validate(payload)
        except Exception as exc: raise CaseClosureValidationError(str(exc)) from exc
        access = self._authorize(workspace_id, investigation_id, actor_id, purpose, "MANAGE_CASE")
        self.repo.lock_case(workspace_id, investigation_id)
        case = self.repo.get_case(workspace_id, investigation_id, for_update=True)
        if str(case.get("status") or "").upper() not in CLOSED_CASE_STATUSES:
            raise CaseClosureConflict("Only a previously closed, resolved, referred, deferred or cancelled case may be reopened")
        snapshot = self.repo.latest_snapshot(workspace_id, investigation_id)
        if not snapshot:
            raise CaseClosureConflict("Closed case has no preserved final snapshot; reopening is blocked")
        if str(snapshot.get("case_status_after") or "").upper() != str(case.get("status") or "").upper():
            raise CaseClosureConflict("Latest preserved final snapshot does not match the current closed case status")
        if request.reason_code == "FAILED_ACTION" and not any(r.object_type == "ACTION" for r in request.trigger_references):
            raise CaseClosureValidationError("FAILED_ACTION reopening requires at least one canonical ACTION trigger reference")
        request_hash = sha256_json(request.model_dump(mode="json"))
        idemp = "reopen-request:" + sha256_json(request.idempotency_key)
        replay = self.repo.find_idempotency(workspace_id, investigation_id, idemp)
        if replay:
            prior = self._json_object(replay["event_payload_json"], "reopening request payload")
            if prior.get("request_sha256") != request_hash or str(replay["actor_user_id"]) != str(actor_id):
                raise CaseClosureConflict("Reopening idempotency key is bound to a different request or actor")
            events, existing = self._load_lifecycle(workspace_id, investigation_id, replay["lifecycle_id"])
            self.db.commit()
            return self._response(replay["lifecycle_id"], "REOPENING", events, existing)
        lifecycle_id = f"IIS-CASE-REOPEN-{uuid4()}"
        payload0 = {"request_sha256": request_hash, "reason_code": request.reason_code,
                    "rationale": request.rationale, "trigger_references": [x.model_dump(mode="json") for x in request.trigger_references],
                    "prior_snapshot_id": snapshot["snapshot_id"], "prior_snapshot_sha256": snapshot["snapshot_sha256"],
                    "case_status_at_request": str(case["status"]), "requested_at": datetime.now(timezone.utc).isoformat()}
        try:
            self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                lifecycle_id=lifecycle_id, lifecycle_type="REOPENING", event_type="REOPEN_REQUESTED",
                snapshot_id=snapshot["snapshot_id"], disposition=snapshot["disposition"],
                requester_user_id=actor_id, requester_assignment_id=access["assignment_id"],
                actor_id=actor_id, actor_assignment_id=access["assignment_id"], purpose=purpose,
                event_payload=payload0, idempotency_key=idemp)
            self.db.commit()
        except Exception:
            self.db.rollback(); raise
        events, existing = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
        return self._response(lifecycle_id, "REOPENING", events, existing)

    def decide_reopening(self, *, workspace_id, investigation_id, lifecycle_id, payload, actor_id, purpose):
        try: decision = CaseReopeningDecision.model_validate(payload)
        except Exception as exc: raise CaseClosureValidationError(str(exc)) from exc
        access = self._authorize(workspace_id, investigation_id, actor_id, purpose, "APPROVE")
        self.repo.lock_case(workspace_id, investigation_id)
        events, snapshot = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
        request_event = events[0]
        request_payload = self._json_object(request_event["event_payload_json"], "reopening request payload")
        if request_event["lifecycle_type"] != "REOPENING" or request_event["event_type"] != "REOPEN_REQUESTED":
            raise CaseClosureConflict("Reopening lifecycle request is invalid")
        idemp = "reopen-decision:" + str(actor_id) + ":" + sha256_json(decision.idempotency_key)
        replay = self.repo.find_idempotency(workspace_id, investigation_id, idemp)
        if replay:
            prior = self._json_object(replay["event_payload_json"], "reopening decision payload")
            if prior.get("decision_sha256") != sha256_json(decision.model_dump(mode="json")):
                raise CaseClosureConflict("Reopening decision idempotency key is bound to a different decision")
            updated, snap = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
            self.db.commit()
            return self._response(lifecycle_id, "REOPENING", updated, snap)
        if len(events) != 1 or events[-1]["event_type"] != "REOPEN_REQUESTED":
            raise CaseClosureConflict("Reopening request is no longer awaiting approval")
        if str(request_event["requester_user_id"]) == str(actor_id):
            raise CaseClosureConflict("Reopening requester cannot approve or reject their own reopening request")
        try:
            case = self.repo.get_case(workspace_id, investigation_id, for_update=True)
            if str(case.get("status") or "").upper() not in CLOSED_CASE_STATUSES:
                raise CaseClosureConflict("Case is no longer in a closed state; reload lifecycle history")
            if str(request_payload.get("prior_snapshot_id")) != str(snapshot.get("snapshot_id") if snapshot else ""):
                raise CaseClosureConflict("Reopening request does not reference the currently preserved final snapshot")
            if str(request_payload.get("case_status_at_request")) != str(case.get("status") or ""):
                raise CaseClosureConflict("Case status changed after reopening was requested; submit a fresh governed request")
            if str(snapshot.get("case_status_after") or "") != str(case.get("status") or ""):
                raise CaseClosureConflict("Latest preserved snapshot no longer matches the current closed case state")
            if decision.decision == "REJECT":
                self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                    lifecycle_id=lifecycle_id, lifecycle_type="REOPENING", event_type="REOPEN_REJECTED",
                    snapshot_id=request_event.get("snapshot_id"), disposition=request_event.get("disposition"),
                    requester_user_id=request_event["requester_user_id"], requester_assignment_id=request_event["requester_assignment_id"],
                    actor_id=actor_id, actor_assignment_id=access["assignment_id"], purpose=purpose,
                    event_payload={"decision": "REJECT", "rationale": decision.rationale,
                                   "decision_sha256": sha256_json(decision.model_dump(mode="json")),
                                   "prior_snapshot_id": request_payload["prior_snapshot_id"],
                                   "prior_snapshot_sha256": request_payload["prior_snapshot_sha256"]}, idempotency_key=idemp)
            else:
                self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                    lifecycle_id=lifecycle_id, lifecycle_type="REOPENING", event_type="REOPEN_APPROVAL_RECORDED",
                    snapshot_id=request_event.get("snapshot_id"), disposition=request_event.get("disposition"),
                    requester_user_id=request_event["requester_user_id"], requester_assignment_id=request_event["requester_assignment_id"],
                    actor_id=actor_id, actor_assignment_id=access["assignment_id"], purpose=purpose,
                    event_payload={"decision": "APPROVE", "rationale": decision.rationale,
                                   "decision_sha256": sha256_json(decision.model_dump(mode="json")),
                                   "prior_snapshot_id": request_payload["prior_snapshot_id"],
                                   "prior_snapshot_sha256": request_payload["prior_snapshot_sha256"]}, idempotency_key=idemp)
                self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                    lifecycle_id=lifecycle_id, lifecycle_type="REOPENING", event_type="CASE_REOPENED",
                    snapshot_id=request_event.get("snapshot_id"), disposition=request_event.get("disposition"),
                    requester_user_id=request_event["requester_user_id"], requester_assignment_id=request_event["requester_assignment_id"],
                    actor_id=actor_id, actor_assignment_id=access["assignment_id"], purpose=purpose,
                    event_payload={"case_status_before": str(case["status"]), "case_status_after": "REOPENED",
                                   "prior_snapshot_id": request_payload["prior_snapshot_id"],
                                   "prior_snapshot_sha256": request_payload["prior_snapshot_sha256"],
                                   "reason_code": request_payload["reason_code"]}, idempotency_key=idemp + ":reopened")
                self._append_event(workspace_id=workspace_id, investigation_id=investigation_id,
                    lifecycle_id=lifecycle_id, lifecycle_type="REOPENING", event_type="REASSESSMENT_STARTED",
                    snapshot_id=request_event.get("snapshot_id"), disposition=request_event.get("disposition"),
                    requester_user_id=request_event["requester_user_id"], requester_assignment_id=request_event["requester_assignment_id"],
                    actor_id=actor_id, actor_assignment_id=access["assignment_id"], purpose=purpose,
                    event_payload={"prior_snapshot_id": request_payload["prior_snapshot_id"],
                                   "prior_snapshot_sha256": request_payload["prior_snapshot_sha256"],
                                   "assessment_reason": request_payload["reason_code"],
                                   "trigger_references": request_payload["trigger_references"],
                                   "previous_snapshot_mutated": False}, idempotency_key=idemp + ":reassessment")
                self.repo.update_case_status(workspace_id, investigation_id, str(case["status"]), "REOPENED", actor_user_id=actor_id)
            self.db.commit()
        except Exception:
            self.db.rollback(); raise
        updated, snap = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
        return self._response(lifecycle_id, "REOPENING", updated, snap)

    def list_case_lifecycle(self, *, workspace_id, investigation_id, actor_id, purpose):
        self._authorize(workspace_id, investigation_id, actor_id, purpose, "READ")
        return {"lifecycle": self.repo.list_case_lifecycle(workspace_id, investigation_id),
                "final_snapshots": self.repo.list_snapshots(workspace_id, investigation_id)}

    def get_lifecycle(self, *, workspace_id, investigation_id, lifecycle_id, actor_id, purpose):
        self._authorize(workspace_id, investigation_id, actor_id, purpose, "READ")
        events, snapshot = self._load_lifecycle(workspace_id, investigation_id, lifecycle_id)
        return self._response(lifecycle_id, str(events[0]["lifecycle_type"]), events, snapshot)


__all__ = ["CaseClosureService"]
