import type { TTLDomainKey } from "./domainCatalog";
import type { DomainAccessLevel } from "./accessLevels";
import type { ElevatedPermissionAction } from "./elevatedPermissions";

export type MembershipStatus = "active" | "suspended" | "revoked";

/**
 * API/UI lifecycle projection. Persistence retains the legacy database
 * status="pending" and uses sent_at to distinguish an issued invitation.
 */
export type InvitationStatus =
  | "draft"
  | "pending_invitation"
  | "invitation_sent"
  | "accepted"
  | "expired"
  | "revoked";

export type AccessProfileType = "system" | "custom";
export type AccessProfileStatus = "active" | "archived";
export type AccessProfileVersionStatus = "draft" | "published" | "retired";
export type AssignmentStatus =
  | "proposed"
  | "pending"
  | "active"
  | "suspended"
  | "revoked"
  | "expired";

export type AccessScopeKind =
  | "workspace"
  | "institution"
  | "fund"
  | "strategy"
  | "account"
  | "claim"
  | "investigation"
  | "record";

export interface DomainAccessSelection {
  domain: TTLDomainKey;
  accessLevel: DomainAccessLevel;
}

export interface AccessScopeSelection {
  scopeKind: AccessScopeKind;
  resourceKind?: string | null;
  resourceId?: string | null;
  domain?: TTLDomainKey | null;
  effectiveAt?: string | null;
  expiresAt?: string | null;
}

export interface ElevatedPermissionSelection {
  domain: TTLDomainKey;
  action: ElevatedPermissionAction;
  scope: AccessScopeSelection;
  reason: string;
  expiresAt?: string | null;
}

export interface AccessProfileReference {
  profileKey: string;
  profileCode: string;
  name: string;
  profileType: AccessProfileType;
  versionKey: string;
  versionNumber: number;
}

export interface MemberIdentityDraft {
  fullName: string;
  email: string;
  organizationalDesignation?: string | null;
  department?: string | null;
  membershipDescription?: string | null;
}

/** This describes configured intent, not active authorization. */
export interface PendingMemberAccessConfiguration {
  identity: MemberIdentityDraft;
  profile?: AccessProfileReference | null;
  domainAccess: DomainAccessSelection[];
  elevatedPermissions: ElevatedPermissionSelection[];
  scopes: AccessScopeSelection[];
  invitationExpiresAt: string;
  invitationMessage?: string | null;
}
