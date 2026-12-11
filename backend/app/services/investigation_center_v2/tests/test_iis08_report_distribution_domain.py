from app.services.investigation_center_v2.domain.report_distribution import (
 distribution_event_hash, verify_event_chain, state_from_events, ReportDistributionConflict)

def event(seq, typ, prev, payload, snap):
 h=distribution_event_hash(distribution_id="IIS-RPT-DIST-001",sequence=seq,event_type=typ,snapshot=snap,
    payload=payload,previous_hash=prev,actor_user_id="user-1",actor_assignment_id="assignment-1")
 return {"distribution_id":"IIS-RPT-DIST-001","event_sequence":seq,"event_type":typ,
 "distribution_snapshot_json":snap,"event_payload_json":payload,"event_sha256":h,
 "previous_event_sha256":prev,"actor_user_id":"user-1","actor_assignment_id":"assignment-1"}

def test_distribution_event_chain_hashes_are_ordered_and_verified():
 snap={"distribution_id":"IIS-RPT-DIST-001","publication_authorized":False}
 first=event(1,"DISTRIBUTION_REQUESTED",None,{"request_sha256":"a"*64},snap)
 second=event(2,"DISTRIBUTION_APPROVAL_RECORDED",first["event_sha256"],{"decision":"APPROVE"},snap)
 result=verify_event_chain([second,first])
 assert result["integrity_verified"] and result["event_count"]==2

def test_distribution_chain_rejects_tampered_payload_or_snapshot():
 snap={"distribution_id":"IIS-RPT-DIST-001","publication_authorized":False}
 first=event(1,"DISTRIBUTION_REQUESTED",None,{"request_sha256":"a"*64},snap)
 first["event_payload_json"]={"request_sha256":"b"*64}
 try: verify_event_chain([first])
 except ReportDistributionConflict: pass
 else: raise AssertionError("tampered event should fail")

def test_state_differentiates_ptl_handoff_from_publication():
 e={"event_sequence":1,"event_type":"PTL_HANDOFF_RECORDED","event_payload_json":{"result":"ACCEPTED"}}
 assert state_from_events([e],{})=="PTL_HANDOFF_RECORDED_PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW"

def test_expired_grant_without_handoff_is_not_reported_as_ready():
 from datetime import datetime, timezone, timedelta
 e={"event_sequence":1,"event_type":"DISTRIBUTION_APPROVED","event_payload_json":{}}
 grant={"expires_at":(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()}
 assert state_from_events([e],grant)=="EXPIRED_NO_HANDOFF"
