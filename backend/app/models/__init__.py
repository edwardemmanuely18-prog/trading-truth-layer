from app.models.workspace import Workspace
from app.models.trade import Trade
from app.models.claim_schema import ClaimSchema
from app.models.import_batch import ImportBatch
from app.models.audit_event import AuditEvent
from app.models.user import User
from app.models.workspace_membership import WorkspaceMembership
from app.models.workspace_invite import WorkspaceInvite
from app.models.claim_dispute import ClaimDispute
from app.models.broker_connection import BrokerConnection
from app.models.broker_adapter import BrokerAdapter
from app.models.import_job import ImportJob
from app.models.sync_job import SyncJob
from app.models.account_snapshot import (
    AccountSnapshot,
)

from app.models.open_position import (
    OpenPosition,
)

from app.models.broker_account import (
    BrokerAccount,
)

from app.models.claim_schema_preset import (
    ClaimSchemaPreset,
)
from app.models.integrity_scan import IntegrityScan
from app.models.integrity_alert import IntegrityAlert
from app.models.broker_credential import (
    BrokerCredential,
)

from app.models.import_preview_session import (
    ImportPreviewSession,
)

from app.models.ingestion_session import (
    IngestionSession,
)

from app.models.trade_tag import (
    TradeTag,
)

from app.models.trade_tag_map import (
    TradeTagMap,
)

from app.models.review_statement import (
    ReviewStatement,
)
from app.models.workspace_preferences import (
    WorkspacePreferences,
)
from app.models.currency_rate import (
    CurrencyRate,
)
from app.models.provider_connection import ProviderConnectionModel
from app.models.provider_enrollment import (
    ProviderEnrollmentModel,
    ProviderAuthorizationModel,
    ProviderConnectorModel,
    ProviderAccountDiscoverySnapshotModel,
    ProviderConnectionAccountBindingModel,
    ProviderConnectorCommandModel,
)
from app.models.evidence_registry import EvidenceRegistryModel
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot import UCSClaimSnapshot
from app.models.claim_governance import UCSClaimGovernanceRecord
from app.models.ucs_audit_event import UCSAuditEvent

from app.models.external_participant import (
    ExternalParticipant,
)

from app.models.iean_evidence_request import (
    IEANEvidenceRequest,
)

from app.models.iean_invitation import (
    IEANInvitation,
)

from app.models.iean_submission import (
    IEANSubmission,
)

from app.models.iean_submission_session import (
    IEANSubmissionSession,
)

from app.models.authorization_v2_grant import AuthorizationV2Grant

from app.models.workspace_founder_bootstrap import WorkspaceFounderBootstrap


__all__ = [
    "Workspace",
    "Trade",
    "ClaimSchema",
    "ClaimSchemaPreset",
    "ImportBatch",
    "AuditEvent",
    "User",
    "WorkspaceMembership",
    "WorkspaceInvite",
    "ClaimDispute",
    "BrokerConnection",
    "BrokerAdapter",
    "ImportJob",
    "SyncJob",
    "AccountSnapshot",
    "OpenPosition",
    "BrokerAccount",
    "IntegrityScan",
    "IntegrityAlert",
    "BrokerCredential",
    "ImportPreviewSession",
    "IngestionSession",
    "TradeTag",
    "TradeTagMap",
    "ReviewStatement",
    "WorkspacePreferences",
    "CurrencyRate",
    "ProviderConnectionModel",
    "EvidenceRegistryModel",
    "UCSClaim",
    "UCSClaimSnapshot",
    "UCSClaimGovernanceRecord",
    "UCSAuditEvent",
    "ExternalParticipant",
    "IEANEvidenceRequest",
    "IEANInvitation",
    "IEANSubmission",
    "IEANSubmissionSession",
    "AuthorizationV2Grant",
    "WorkspaceFounderBootstrap",
    "IECInstitutionalProfileModel",
    "IECSourceNodeModel",
    "IECSourceRelationshipModel",
    "IECAuthorizationGrantModel",
    "IECConnectionEventModel",
    "IECCoverageSnapshotModel",
    "IECInstitutionalSystemConnectionModel",
    "IECEventDeliveryOutboxModel",
    "IECInstitutionalAcquisitionCheckpointModel",
    "ProviderEnrollmentModel",
    "ProviderAuthorizationModel",
    "ProviderConnectorModel",
    "ProviderAccountDiscoverySnapshotModel",
    "ProviderConnectionAccountBindingModel",
    "ProviderConnectorCommandModel",
]

from app.models.institutional_evidence_connectivity import (
    IECInstitutionalProfileModel,
    IECSourceNodeModel,
    IECSourceRelationshipModel,
    IECAuthorizationGrantModel,
    IECConnectionEventModel,
    IECEventDeliveryOutboxModel,
    IECCoverageSnapshotModel,
)

# IEC institutional-system connection profile ORM registration.
from app.models.institutional_evidence_connectivity import (
    IECInstitutionalSystemConnectionModel,
    IECInstitutionalAcquisitionCheckpointModel,
)

# BEGIN MARKET ENVIRONMENT V2 ORM REGISTRATION
from app.services.market_environment.models import (
    MarketEnvironmentSource, MarketEnvironmentConnector, MarketEnvironmentDataset,
    MarketEnvironmentSeries, MarketEnvironmentObservation, MarketEnvironmentRelease,
    MarketEnvironmentDimension, MarketEnvironmentIndicator, MarketEnvironmentState,
    MarketEnvironmentClaimContextSnapshot, MarketEnvironmentAcquisitionRun, MarketEnvironmentAuditEvent,
)
__all__ += [
    "MarketEnvironmentSource", "MarketEnvironmentConnector", "MarketEnvironmentDataset",
    "MarketEnvironmentSeries", "MarketEnvironmentObservation", "MarketEnvironmentRelease",
    "MarketEnvironmentDimension", "MarketEnvironmentIndicator", "MarketEnvironmentState",
    "MarketEnvironmentClaimContextSnapshot", "MarketEnvironmentAcquisitionRun", "MarketEnvironmentAuditEvent",
]
# END MARKET ENVIRONMENT V2 ORM REGISTRATION

# P0-B internal-user authentication, MFA and server-managed sessions.
from app.models.user_session import UserSession
from app.models.user_mfa_authenticator import UserMFAAuthenticator
from app.models.user_mfa_recovery_code import UserMFARecoveryCode
from app.models.user_auth_challenge import UserAuthChallenge
from app.models.user_auth_throttle import UserAuthThrottle

__all__ += [
    "UserSession",
    "UserMFAAuthenticator",
    "UserMFARecoveryCode",
    "UserAuthChallenge",
    "UserAuthThrottle",
]

# P0-B.2 internal-user WebAuthn/passkey credential registry.
from app.models.user_webauthn_credential import UserWebAuthnCredential
__all__ += ["UserWebAuthnCredential"]

# P0-C2.3B — password verifiers and one-time auth tokens use separate RLS scopes.
from app.models.user_auth_secret import UserAuthSecret
from app.models.user_email_verification_token import UserEmailVerificationToken
from app.models.user_password_reset_token import UserPasswordResetToken
__all__ += ["UserAuthSecret", "UserEmailVerificationToken", "UserPasswordResetToken"]

# Administration V2 canonical access-governance model registration.
from app.models.workspace_access_profile import WorkspaceAccessProfile
from app.models.workspace_access_profile_version import WorkspaceAccessProfileVersion
from app.models.workspace_access_profile_domain_grant import WorkspaceAccessProfileDomainGrant
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.models.workspace_access_review import WorkspaceAccessReview

__all__ += [
    "WorkspaceAccessProfile",
    "WorkspaceAccessProfileVersion",
    "WorkspaceAccessProfileDomainGrant",
    "WorkspaceMemberAccessAssignment",
    "WorkspaceAccessScopeAssignment",
    "WorkspaceDomainAccessGrant",
    "WorkspaceElevatedPermissionGrant",
    "WorkspaceAccessReview",
]


# Public Legal Documents V2 — immutable user acceptance evidence.
from app.models.user_document_acceptance import UserDocumentAcceptance
__all__ += ["UserDocumentAcceptance"]

# Workspace Settings V2 institutional profile configuration.
from app.models.workspace_institutional_profile_v2 import WorkspaceInstitutionalProfileV2
__all__ += ["WorkspaceInstitutionalProfileV2"]

# Notifications V2 — persistent event receipts and workspace/member preferences.
from app.models.notifications_v2 import (
    NotificationEventReceiptV2,
    WorkspaceNotificationPolicyV2,
    UserNotificationPreferenceV2,
)
__all__ += [
    "NotificationEventReceiptV2",
    "WorkspaceNotificationPolicyV2",
    "UserNotificationPreferenceV2",
]

# Notifications V2 durable inbox, delivery outbox and immutable attempt ledger.
from app.models.notifications_delivery_v2 import (
    NotificationInboxItemV2,
    NotificationDeliveryOutboxV2,
    NotificationDeliveryAttemptV2,
)
__all__ += [
    "NotificationInboxItemV2",
    "NotificationDeliveryOutboxV2",
    "NotificationDeliveryAttemptV2",
]


# Public Trust Layer profile subjects and draft publication foundation.
from app.models.public_trust_layer_v2 import (
    PTLSubjectV2,
    PTLSubjectRelationshipV2,
    PTLProfileConfigurationV2,
    PTLPublicationV2,
    PTLPublicationSnapshotV2,
)
__all__ += [
    "PTLSubjectV2",
    "PTLSubjectRelationshipV2",
    "PTLProfileConfigurationV2",
    "PTLPublicationV2",
    "PTLPublicationSnapshotV2",
]

# PTL publication, sharing and disclosure governance records.
from app.models.public_trust_layer_v2 import (
    PTLPublicationDisclosureSnapshotV2,
    PTLPublicationApprovalV2,
    PTLPublicationRevisionV2,
    PTLRecipientGrantV2,
    PTLRecipientGrantEventV2,
    PTLPublicationGovernanceEventV2,
    PTLRecipientAccessEventV2,
)
__all__ += [
    "PTLPublicationDisclosureSnapshotV2",
    "PTLPublicationApprovalV2",
    "PTLPublicationRevisionV2",
    "PTLRecipientGrantV2",
    "PTLRecipientGrantEventV2",
    "PTLPublicationGovernanceEventV2",
    "PTLRecipientAccessEventV2",
]
# PTL Canonical Recipient Registry V2.
from app.models.ptl_recipient_registry_v2 import (
    PTLRecipientEntityV2,
    PTLWorkspaceRecipientRegistrationV2,
    PTLWorkspaceRecipientEventV2,
)
__all__ += [
    "PTLRecipientEntityV2",
    "PTLWorkspaceRecipientRegistrationV2",
    "PTLWorkspaceRecipientEventV2",
]
# PTL Institution-linked Fund and Strategy discovery/reconciliation persistence.
from app.models.ptl_entity_discovery_v2 import (
    PTLEntityDiscoveryRunV2,
    PTLEntityDiscoveryCandidateV2,
    PTLEntitySourceIdentifierV2,
    PTLEntityEvidenceObservationV2,
    PTLSourceRelationshipObservationV2,
    PTLEntityDiscoveryDecisionV2,
)
__all__ += [
    "PTLEntityDiscoveryRunV2",
    "PTLEntityDiscoveryCandidateV2",
    "PTLEntitySourceIdentifierV2",
    "PTLEntityEvidenceObservationV2",
    "PTLSourceRelationshipObservationV2",
    "PTLEntityDiscoveryDecisionV2",
]
# TTL Task 1 Batch 2 B2-07 — ORM mappings for the preinstalled API/dispatch ledgers.
from app.models.api_client_dispatch_v2 import (
    TTLAPIClientV2,
    TTLAPIClientEventV2,
    TTLAPIClientRequestLedgerV2,
    TTLAPIClientRequestEventV2,
    TTLExternalDispatchOutboxV2,
    TTLExternalDispatchAttemptV2,
    TTLExternalDispatchAttemptEventV2,
)
__all__ += [
    "TTLAPIClientV2",
    "TTLAPIClientEventV2",
    "TTLAPIClientRequestLedgerV2",
    "TTLAPIClientRequestEventV2",
    "TTLExternalDispatchOutboxV2",
    "TTLExternalDispatchAttemptV2",
    "TTLExternalDispatchAttemptEventV2",
]
# TTL Task 1 Batch 2 B2-07 — API-client credential ORM registration.
from app.models.api_client_credentials_v2 import (
    TTLAPIClientCredentialEventV2,
    TTLAPIClientCredentialV2,
)
__all__ += [
    "TTLAPIClientCredentialEventV2",
    "TTLAPIClientCredentialV2",
]
# DG02C immutable UCS snapshot revision and durable request model registration.
from app.models.ucs_claim_snapshot_revision import (
    UCSClaimSnapshotRequest,
    UCSClaimSnapshotRevision,
    UCSClaimSnapshotRequestEvent,
    UCSClaimSnapshotCurrent,
    UCSClaimSnapshotAvailable,
)
__all__ += [
    "UCSClaimSnapshotRequest",
    "UCSClaimSnapshotRevision",
    "UCSClaimSnapshotRequestEvent",
    "UCSClaimSnapshotCurrent",
    "UCSClaimSnapshotAvailable",
]
# TI workspace-history append-only read-model sidecar.
from app.models.ucs_ti_history_projection import UCSClaimTIHistoryProjection
__all__ += ["UCSClaimTIHistoryProjection"]

# TI materialized-claim compressed Overview/Subdomain read-model sidecar.
from app.models.ucs_ti_materialized_state_projection import UCSClaimTIMaterializedStateProjection
__all__ += ["UCSClaimTIMaterializedStateProjection"]

# TTL Trust Intelligence workspace-level compressed projection and refresh queue.
from app.models.ucs_ti_workspace_projection import (
    UCSWorkspaceIntelligenceProjection,
    UCSWorkspaceIntelligenceProjectionHead,
    UCSWorkspaceIntelligenceProjectionRefreshQueue,
)
__all__ += [
    "UCSWorkspaceIntelligenceProjection",
    "UCSWorkspaceIntelligenceProjectionHead",
    "UCSWorkspaceIntelligenceProjectionRefreshQueue",
]


# Feedback Centre V1 — workspace-scoped customer feedback and platform operations.
from app.models.feedback_centre_v1 import (
    FeedbackCategoryV1,
    FeedbackItemV1,
    FeedbackMessageV1,
    FeedbackEventV1,
    FeedbackAssignmentV1,
    FeedbackDecisionV1,
    FeedbackLinkV1,
    FeedbackAttachmentV1,
    FeedbackPlatformAccessGrantV1,
    FeedbackSecurityPayloadV1,
    FeedbackAIAssessmentV1,
)
__all__ += [
    "FeedbackCategoryV1", "FeedbackItemV1", "FeedbackMessageV1", "FeedbackEventV1",
    "FeedbackAssignmentV1", "FeedbackDecisionV1", "FeedbackLinkV1",
    "FeedbackAttachmentV1", "FeedbackPlatformAccessGrantV1",
    "FeedbackSecurityPayloadV1", "FeedbackAIAssessmentV1",
]


# PTL recipient-bound private artifact file access governance.
from app.models.ptl_recipient_file_access_v2 import (
    PTLArtifactAccessRequestV2,
    PTLArtifactAccessGrantV2,
    PTLArtifactAccessEventV2,
)
__all__ += [
    "PTLArtifactAccessRequestV2",
    "PTLArtifactAccessGrantV2",
    "PTLArtifactAccessEventV2",
]

# Durable ECB currency synchronization audit ledger.
from app.models.currency_sync_run import CurrencySyncRun
__all__.append("CurrencySyncRun")


# Workspace Public Trust & Verification Preferences V2.
from app.models.workspace_public_trust_preferences_v2 import WorkspacePublicTrustPreferencesV2
__all__ += ["WorkspacePublicTrustPreferencesV2"]
