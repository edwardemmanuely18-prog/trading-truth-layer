from __future__ import annotations

import json
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.services.investigation_center_v2.contracts.identifiers import validate_opaque_id, validate_positive_integer
from app.services.investigation_center_v2.contracts.referral import (
    json_safe,
    normalize_referral_payload,
    normalize_subject_reference,
    payload_hash,
)
from app.services.investigation_center_v2.domain.case import CaseClassification
from app.services.investigation_center_v2.domain.intake import ALLOWED_INTAKE_SOURCES, MaterialityAssessment, TriageDisposition
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.events.idempotency import (
    IdempotencyConflict,
    begin_idempotent_operation,
    complete_idempotent_operation,
)
from app.services.investigation_center_v2.repositories.case_repository import CaseRepository
from app.services.investigation_center_v2.services.canonical_subject_resolution import (
    CanonicalSubjectResolutionError,
    resolve_intake_subject_reference,
)
from app.services.investigation_center_v2.services.intake_subject_resolution import (
    normalize_iec_source_context_selection,
    normalize_intake_subject_reference,
)
from app.services.investigation_center_v2.repositories.intake_repository import (
    ConcurrentIntakeUpdate,
    IntakeRepository,
)
from app.services.investigation_center_v2.commercial_access import (
    FEATURE_IIS_ACCESS,
    require_iis_entitlements,
    require_iis_intake_triage_entitlements,
)


class IntakeTriageService:
    VERSION = "1.0.0"

    def __init__(self, db) -> None:
        self.db = db
        self.intakes = IntakeRepository(db)
        self.cases = CaseRepository(db)

    def create_referral(self, *, workspace_id: int, payload: Mapping[str, Any], actor_id: str) -> dict[str, Any]:
        # This service is also called by the internal domain-referral event path,
        # so the commercial boundary cannot live only in the HTTP router.
        require_iis_entitlements(
            self.db, workspace_id=workspace_id, entitlement_keys=(FEATURE_IIS_ACCESS,)
        )
        normalized = normalize_referral_payload(payload)
        operation = "REFERRAL_CREATE"
        request_body = {key: value for key, value in normalized.items() if key != "idempotency_key"}
        replay = begin_idempotent_operation(
            self.db, workspace_id=workspace_id, operation=operation,
            key=normalized["idempotency_key"], request_payload=request_body,
        )
        if replay:
            self.db.commit()
            return replay.response

        if normalized["source_event_id"]:
            prior = self.intakes.find_by_source_event(
                workspace_id=workspace_id,
                producer_domain=normalized["producer_domain"],
                source_event_id=normalized["source_event_id"],
            )
            if prior is not None:
                if str(prior["payload_hash"]) != payload_hash(request_body):
                    raise IdempotencyConflict(
                        "A referral with this producer/source_event_id already exists with a different payload"
                    )
                response = prior
                complete_idempotent_operation(
                    self.db, workspace_id=workspace_id, operation=operation,
                    key=normalized["idempotency_key"], request_payload=request_body, response=response,
                )
                self.db.commit()
                return response

        referral_id = f"iis-referral:{uuid4()}"
        raw_correlation_id = payload.get("correlation_id")
        correlation_id = (
            validate_opaque_id(raw_correlation_id, "correlation_id")
            if raw_correlation_id else f"iis-correlation:{uuid4()}"
        )
        created = self.intakes.insert_referral(
            referral_id=referral_id,
            workspace_id=workspace_id,
            payload=normalized,
            actor_id=str(actor_id),
            correlation_id=correlation_id,
            request_hash=payload_hash(request_body),
        )
        append_event(
            self.db,
            workspace_id=workspace_id,
            aggregate_type="REFERRAL",
            aggregate_id=referral_id,
            event_type="REFERRAL_RECEIVED",
            payload={
                "producer_domain": normalized["producer_domain"],
                "event_type": normalized["event_type"],
                "claim_id": normalized["claim_id"],
                "claim_version": normalized["claim_version"],
                "source_occurred_at": normalized["source_occurred_at"],
                "source_detected_at": normalized["source_detected_at"],
                "limitations": normalized["limitations"],
            },
            actor_id=str(actor_id),
            correlation_id=correlation_id,
            causation_id=normalized["source_event_id"],
            idempotency_key=payload_hash({"operation": operation, "key": normalized["idempotency_key"]}),
        )
        complete_idempotent_operation(
            self.db, workspace_id=workspace_id, operation=operation,
            key=normalized["idempotency_key"], request_payload=request_body, response=created,
        )
        self.db.commit()
        return created

    def create_intake(self, *, workspace_id: int, payload: Mapping[str, Any], actor_id: str) -> dict[str, Any]:
        require_iis_entitlements(
            self.db, workspace_id=workspace_id, entitlement_keys=(FEATURE_IIS_ACCESS,)
        )
        normalized = self._normalize_intake_payload(payload)
        if len(normalized["idempotency_key"]) < 8 or len(normalized["idempotency_key"]) > 256:
            raise ValueError("idempotency_key must contain between 8 and 256 characters")
        operation = "INTAKE_CREATE"
        request_body = {key: value for key, value in normalized.items() if key != "idempotency_key"}
        replay = begin_idempotent_operation(
            self.db, workspace_id=workspace_id, operation=operation,
            key=normalized["idempotency_key"], request_payload=request_body,
        )
        if replay:
            self.db.commit()
            return replay.response

        source_context_selection = normalized.pop("iec_source_context_selection")
        if normalized["referral_id"]:
            if source_context_selection:
                raise ValueError("IEC source-context selection must be made directly from a registered workspace profile for an internal intake")
            referral = self.intakes.get_referral(
                workspace_id=workspace_id,
                referral_id=normalized["referral_id"],
                for_update=True,
            )
            if referral["referral_status"] not in {"RECEIVED", "UNDER_TRIAGE"}:
                raise ValueError("Referral is not available for conversion into an intake")
            for field in ("claim_id", "claim_version", "composite_snapshot_id"):
                referral_value = referral.get(field)
                supplied_value = normalized[field]
                if supplied_value is None:
                    normalized[field] = referral_value
                elif referral_value is not None and supplied_value != referral_value:
                    raise ValueError(f"Intake {field} must match the originating referral")
            referral_subject = normalize_subject_reference(
                referral.get("subject_reference_json") or {},
                "referral.subject_reference",
            )
            if normalized["subject_reference"] == {}:
                normalized["subject_reference"] = referral_subject
            elif normalized["subject_reference"] != referral_subject:
                raise ValueError("Intake subject_reference must match the originating referral")
            if normalized["scope"] == {}:
                normalized["scope"] = referral.get("scope_json") or {}
            if not normalized["evidence_limitations"]:
                normalized["evidence_limitations"] = referral.get("limitations_json") or []
            normalized["intake_source"] = "DOMAIN_REFERRAL"
            normalized["subject_resolution_status"] = "RESOLVED"
        elif normalized["intake_source"] == "DOMAIN_REFERRAL":
            raise ValueError("DOMAIN_REFERRAL intake requires referral_id")

        if normalized["claim_id"] is not None and normalized["composite_snapshot_id"] is None:
            raise ValueError("composite_snapshot_id is required for claim-linked intake")

        # A typed/syntactically valid ID is only a candidate. The canonical owner
        # must verify it before IIS marks the intake RESOLVED.
        resolved_subject, resolution_status = resolve_intake_subject_reference(
            self.db,
            workspace_id=workspace_id,
            subject_reference=normalized["subject_reference"],
            claim_id=normalized["claim_id"],
            claim_version=normalized["claim_version"],
            composite_snapshot_id=normalized["composite_snapshot_id"],
        )
        normalized["subject_reference"] = resolved_subject
        normalized["subject_resolution_status"] = resolution_status

        normalized["iec_source_context"] = {}
        if source_context_selection:
            if resolution_status != "RESOLVED":
                raise ValueError(
                    "IEC source context can only be attached after the primary subject has been canonically resolved."
                )
            primary_subject_type = str(resolved_subject.get("type") or "").upper()
            if primary_subject_type == "INSTITUTION":
                if str(resolved_subject.get("id")) != str(source_context_selection["institutional_profile_id"]):
                    raise ValueError(
                        "The IEC source-context profile must be the same canonical institutional profile selected as the primary subject."
                    )
            elif primary_subject_type != "ACCOUNT":
                raise ValueError(
                    "IEC source context is supported for Institution and Account primary subjects only."
                )
            normalized["iec_source_context"] = self.intakes.resolve_iec_source_context(
                workspace_id=workspace_id,
                institutional_profile_id=source_context_selection["institutional_profile_id"],
                parent_system_connection_ids=source_context_selection["parent_system_connection_ids"],
            )

        intake_id = f"iis-intake:{uuid4()}"
        raw_correlation_id = payload.get("correlation_id")
        correlation_id = (
            validate_opaque_id(raw_correlation_id, "correlation_id")
            if raw_correlation_id else f"iis-correlation:{uuid4()}"
        )
        created = self.intakes.insert_intake(
            intake_id=intake_id,
            workspace_id=workspace_id,
            payload=normalized,
            actor_id=str(actor_id),
            correlation_id=correlation_id,
            request_hash=payload_hash(request_body),
        )
        append_event(
            self.db,
            workspace_id=workspace_id,
            aggregate_type="INTAKE",
            aggregate_id=intake_id,
            event_type="INTAKE_CREATED",
            payload={
                "intake_source": normalized["intake_source"],
                "case_type": normalized["case_type"],
                "referral_id": normalized["referral_id"],
                "subject_resolution_status": normalized["subject_resolution_status"],
                "iec_parent_api_count": len(normalized["iec_source_context"].get("selected_parent_connections") or []),
            },
            actor_id=str(actor_id),
            correlation_id=correlation_id,
            causation_id=normalized["referral_id"],
            idempotency_key=payload_hash({"operation": operation, "key": normalized["idempotency_key"]}),
        )
        if normalized["referral_id"]:
            append_event(
                self.db,
                workspace_id=workspace_id,
                aggregate_type="REFERRAL",
                aggregate_id=normalized["referral_id"],
                event_type="REFERRAL_ACCEPTED_INTO_INTAKE",
                payload={"intake_id": intake_id},
                actor_id=str(actor_id),
                correlation_id=correlation_id,
                causation_id=intake_id,
            )
        complete_idempotent_operation(
            self.db, workspace_id=workspace_id, operation=operation,
            key=normalized["idempotency_key"], request_payload=request_body, response=created,
        )
        self.db.commit()
        return created

    def triage_intake(self, *, workspace_id: int, intake_id: str, disposition: str, materiality: str, rationale: str, actor_id: str, idempotency_key: str) -> dict[str, Any]:
        if len(str(idempotency_key or "").strip()) < 8 or len(str(idempotency_key).strip()) > 256:
            raise ValueError("Idempotency-Key must contain between 8 and 256 characters")
        disposition = TriageDisposition(disposition.upper()).value
        # Only ACCEPTED_FOR_AUTHORITY creates a formal investigation case;
        # declined/deferred/information-request dispositions need IIS access but
        # do not consume the case.create operation entitlement.
        require_iis_intake_triage_entitlements(
            self.db, workspace_id=workspace_id, disposition=disposition
        )
        materiality = MaterialityAssessment(materiality.upper()).value
        rationale = str(rationale or "").strip()
        if len(rationale) < 12:
            raise ValueError("Triage rationale must contain at least 12 characters")
        operation = "INTAKE_TRIAGE"
        request_body = {"intake_id": intake_id, "disposition": disposition, "materiality": materiality, "rationale": rationale}
        replay = begin_idempotent_operation(
            self.db, workspace_id=workspace_id, operation=operation,
            key=idempotency_key, request_payload=request_body,
        )
        if replay:
            self.db.commit()
            return replay.response
        # Lock the intake row so concurrent triage requests using different
        # idempotency keys cannot create multiple cases from one intake.
        intake = self.intakes.get_intake(
            workspace_id=workspace_id,
            intake_id=intake_id,
            for_update=True,
        )
        if intake["intake_status"] != "UNDER_TRIAGE":
            raise ConcurrentIntakeUpdate("Only an intake under triage can receive a triage disposition")
        if disposition == "ACCEPTED_FOR_AUTHORITY" and materiality == "NOT_ASSESSED":
            raise ValueError("A preliminary materiality assessment is required for accepted referrals")
        if disposition == "ACCEPTED_FOR_AUTHORITY":
            raw_subject = intake.get("subject_reference_json") or {}
            if isinstance(raw_subject, str):
                try:
                    raw_subject = json.loads(raw_subject)
                except json.JSONDecodeError as exc:
                    raise ValueError("The intake subject reference is not valid JSON") from exc
            refreshed_subject, refreshed_status = resolve_intake_subject_reference(
                self.db,
                workspace_id=workspace_id,
                subject_reference=raw_subject,
                claim_id=intake.get("claim_id"),
                claim_version=intake.get("claim_version"),
                composite_snapshot_id=intake.get("composite_snapshot_id"),
            )
            if refreshed_status != "RESOLVED":
                raise ValueError(
                    "The reported subject is still PENDING. Its owning TTL domain must verify the exact canonical record before acceptance."
                )
            if intake.get("subject_resolution_status") != "RESOLVED" or refreshed_subject != raw_subject:
                intake = self.intakes.update_subject_resolution(
                    workspace_id=workspace_id,
                    intake_id=intake_id,
                    subject_reference=refreshed_subject,
                    resolution_status="RESOLVED",
                )
            intake["subject_reference_json"] = refreshed_subject
            intake["subject_resolution_status"] = "RESOLVED"

        case = None
        case_id = None
        if disposition == "ACCEPTED_FOR_AUTHORITY":
            trigger_key = payload_hash({"workspace_id": workspace_id, "intake_id": intake_id})
            case = self.cases.create_from_intake(
                workspace_id=workspace_id,
                intake={
                    **intake,
                    "preliminary_materiality": materiality,
                    "triage_rationale": rationale,
                },
                actor_id=str(actor_id),
                trigger_key=trigger_key,
            )
            case_id = case["investigation_id"]
            append_event(
                self.db,
                workspace_id=workspace_id,
                aggregate_type="CASE",
                aggregate_id=case_id,
                investigation_id=case_id,
                event_type="CASE_CREATED_PENDING_AUTHORITY",
                payload={"intake_id": intake_id, "case_status": "AUTHORIZATION_PENDING", "materiality": materiality},
                actor_id=str(actor_id),
                correlation_id=intake.get("correlation_id"),
                causation_id=intake_id,
            )
            if case.get("claim_id") is not None and case.get("composite_snapshot_id"):
                from app.services.investigation_center_v2.integrations.claim_intelligence_handoff import (
                    ClaimIntelligenceHandoffAdapter,
                )
                receipt = ClaimIntelligenceHandoffAdapter.build_receipt_for_exact_snapshot(
                    self.db,
                    workspace_id=workspace_id,
                    claim_id=int(case["claim_id"]),
                    claim_version=int(case["version_number"]),
                    composite_snapshot_id=str(case["composite_snapshot_id"]),
                )
                append_event(
                    self.db,
                    workspace_id=workspace_id,
                    aggregate_type="CASE",
                    aggregate_id=case_id,
                    investigation_id=case_id,
                    event_type="CASE_CLAIM_INTELLIGENCE_SNAPSHOT_PINNED",
                    payload=receipt,
                    actor_id=str(actor_id),
                    correlation_id=intake.get("correlation_id"),
                    causation_id=intake_id,
                    idempotency_key=payload_hash({
                        "event": "CASE_CLAIM_INTELLIGENCE_SNAPSHOT_PINNED",
                        "workspace_id": workspace_id,
                        "investigation_id": case_id,
                        "claim_id": int(case["claim_id"]),
                        "claim_version": int(case["version_number"]),
                        "composite_snapshot_id": str(case["composite_snapshot_id"]),
                    }),
                )

        updated = self.intakes.update_triage(
            workspace_id=workspace_id,
            intake_id=intake_id,
            disposition=disposition,
            materiality=materiality,
            rationale=rationale,
            actor_id=str(actor_id),
            case_id=case_id,
        )
        append_event(
            self.db,
            workspace_id=workspace_id,
            aggregate_type="INTAKE",
            aggregate_id=intake_id,
            event_type="INTAKE_TRIAGED",
            payload={"disposition": disposition, "preliminary_materiality": materiality, "investigation_id": case_id},
            actor_id=str(actor_id),
            correlation_id=intake.get("correlation_id"),
            causation_id=intake_id,
            idempotency_key=payload_hash({"operation": operation, "key": idempotency_key}),
        )
        if intake.get("referral_id") and disposition in {"DECLINED", "DEFERRED"}:
            append_event(
                self.db,
                workspace_id=workspace_id,
                aggregate_type="REFERRAL",
                aggregate_id=intake["referral_id"],
                event_type=f"REFERRAL_{disposition}",
                payload={"intake_id": intake_id, "rationale": rationale},
                actor_id=str(actor_id),
                correlation_id=intake.get("correlation_id"),
                causation_id=intake_id,
            )
        response = {"intake": updated, "case": case}
        complete_idempotent_operation(
            self.db, workspace_id=workspace_id, operation=operation,
            key=idempotency_key, request_payload=request_body, response=response,
        )
        self.db.commit()
        return response

    @staticmethod
    def _normalize_intake_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
        intake_source = str(payload.get("intake_source") or "INTERNAL_USER").upper()
        if intake_source == "EXTERNAL_REQUEST":
            raise ValueError("External participation must enter through an authorized IEAN request; direct IIS intake is unavailable")
        if intake_source not in ALLOWED_INTAKE_SOURCES:
            raise ValueError("Unsupported intake_source")
        case_type = str(payload.get("case_type") or "").strip().upper()
        if not case_type or len(case_type) > 64:
            raise ValueError("case_type is required and must be at most 64 characters")
        title = str(payload.get("title") or "").strip()
        summary = str(payload.get("summary") or "").strip()
        purpose = str(payload.get("purpose") or "").strip()
        if len(title) < 5 or len(title) > 300:
            raise ValueError("title must contain between 5 and 300 characters")
        if len(summary) < 12 or len(summary) > 10_000:
            raise ValueError("summary must contain between 12 and 10000 characters")
        if len(purpose) < 8 or len(purpose) > 2_000:
            raise ValueError("purpose must contain between 8 and 2000 characters")
        classification = str(payload.get("classification") or CaseClassification.CONFIDENTIAL.value).upper()
        if classification not in {item.value for item in CaseClassification}:
            raise ValueError("Unsupported case classification")
        claim_id = validate_positive_integer(payload.get("claim_id"), "claim_id", optional=True)
        claim_version = validate_positive_integer(
            payload.get("claim_version"),
            "claim_version",
            optional=True,
            maximum=2_147_483_647,
        )
        if (claim_id is None) != (claim_version is None):
            raise ValueError("claim_id and claim_version must be provided together")
        referral_id = payload.get("referral_id")
        if referral_id is not None:
            referral_id = validate_opaque_id(referral_id, "referral_id")
        subject_reference = payload.get("subject_reference") or {}
        scope = payload.get("scope") or {}
        initial_questions = payload.get("initial_questions") or []
        evidence_limitations = payload.get("evidence_limitations") or []
        iec_source_context_selection = normalize_iec_source_context_selection(payload.get("iec_source_context"))
        if subject_reference:
            if referral_id:
                # Keep the originating referral's existing canonical-reference
                # contract intact. The owner-backed resolver below still decides
                # whether the primary subject is authoritative for case creation.
                subject_reference = normalize_subject_reference(
                    subject_reference, "subject_reference"
                )
                subject_resolution_status = "PENDING"
            else:
                subject_input = dict(subject_reference)
                selected_profile_id = iec_source_context_selection.get("institutional_profile_id")
                if selected_profile_id:
                    selected_type = str(subject_input.get("type") or "").strip().upper()
                    if selected_type not in {"INSTITUTION", "ACCOUNT"}:
                        raise ValueError(
                            "IEC source context is supported for Institution and Account primary subjects only."
                        )
                    if selected_type == "INSTITUTION":
                        submitted_profile_id = subject_input.get("id")
                        if submitted_profile_id not in (None, "") and str(submitted_profile_id).strip() != selected_profile_id:
                            raise ValueError(
                                "The IEC source-context profile must match the Institution selected as the primary subject."
                            )
                        # The profile selection is an explicit canonical IEC identity
                        # supplied by the user, so it can safely become the resolver's
                        # candidate ID; it is not treated as resolved until IEC confirms it.
                        subject_input["id"] = selected_profile_id
                subject_reference, subject_resolution_status = normalize_intake_subject_reference(
                    subject_input
                )
        elif not referral_id:
            raise ValueError("subject_reference with a type and canonical ID or reported label is required for internal intake")
        else:
            subject_resolution_status = "PENDING"
        if not isinstance(scope, Mapping):
            raise ValueError("scope must be an object")
        if not isinstance(initial_questions, list) or not all(isinstance(item, str) for item in initial_questions):
            raise ValueError("initial_questions must be a list of strings")
        if not isinstance(evidence_limitations, list) or not all(isinstance(item, str) for item in evidence_limitations):
            raise ValueError("evidence_limitations must be a list of strings")
        composite_snapshot_id = payload.get("composite_snapshot_id")
        if composite_snapshot_id is not None:
            composite_snapshot_id = validate_opaque_id(composite_snapshot_id, "composite_snapshot_id")
        if claim_id is not None and composite_snapshot_id is None and not referral_id:
            raise ValueError("composite_snapshot_id is required when claim_id and claim_version are supplied")
        idempotency_key = validate_opaque_id(payload.get("idempotency_key"), "idempotency_key")
        if len(idempotency_key) < 8:
            raise ValueError("idempotency_key must contain at least 8 characters")
        if len(initial_questions) > 100 or len(evidence_limitations) > 100:
            raise ValueError("initial_questions and evidence_limitations allow at most 100 entries")
        if any(len(item.strip()) > 2000 for item in initial_questions + evidence_limitations):
            raise ValueError("initial_questions and evidence_limitations entries may not exceed 2000 characters")
        return {
            "referral_id": referral_id,
            "intake_source": intake_source,
            "case_type": case_type,
            "title": title,
            "summary": summary,
            "purpose": purpose,
            "classification": classification,
            "subject_reference": json_safe(dict(subject_reference)),
            "subject_resolution_status": subject_resolution_status,
            "iec_source_context_selection": iec_source_context_selection,
            "iec_source_context": {},
            "scope": json_safe(dict(scope)),
            "claim_id": claim_id,
            "claim_version": claim_version,
            "composite_snapshot_id": composite_snapshot_id,
            "initial_questions": [item.strip() for item in initial_questions if item.strip()],
            "evidence_limitations": [item.strip() for item in evidence_limitations if item.strip()],
            "idempotency_key": idempotency_key,
        }
