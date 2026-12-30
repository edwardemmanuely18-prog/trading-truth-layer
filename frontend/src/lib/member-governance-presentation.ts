export type MemberGovernanceFallbackKind =
  | "checking"
  | "unavailable"
  | "invitation_only"
  | "read_only";

export type MemberGovernanceFallback = {
  kind: MemberGovernanceFallbackKind;
  label: string;
  description: string;
};

type MemberGovernanceFallbackInput = {
  isLoading: boolean;
  authorizationUnavailable: boolean;
  canProposeInvitations: boolean;
};

/**
 * Explain why the Members registry has no administrative controls for the
 * current caller. This is presentation-only: server-side authorization remains
 * authoritative for every mutation.
 */
export function getMemberGovernanceFallback(
  input: MemberGovernanceFallbackInput,
): MemberGovernanceFallback {
  if (input.isLoading) {
    return {
      kind: "checking",
      label: "Checking governance authority",
      description: "TTL is resolving your effective workspace permissions.",
    };
  }

  if (input.authorizationUnavailable) {
    return {
      kind: "unavailable",
      label: "Governance authority unavailable",
      description:
        "TTL could not verify your effective permissions. Governance actions remain hidden until the authorization check succeeds.",
    };
  }

  if (input.canProposeInvitations) {
    return {
      kind: "invitation_only",
      label: "Invitation proposal authority",
      description:
        "You can create and revoke pending invitations, subject to the workspace entitlement. Editing existing member access and changing membership lifecycle require separate Administration: Administer authorization.",
    };
  }

  return {
    kind: "read_only",
    label: "Read-only governance view",
    description:
      "Your current workspace permissions allow registry visibility but do not assign Membership Manage or Administration: Administer authority.",
  };
}
