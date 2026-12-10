"use client";

import { useParams } from "next/navigation";
import WorkspaceInvitationAcceptance from "../../../components/administration-access-v2/invitations/WorkspaceInvitationAcceptance";

/** V2 compatibility entry for previously issued /invite/[token] links. */
export default function InviteTokenCompatibilityPage() {
  const params = useParams<{ token?: string | string[] }>();
  const rawToken = params?.token;
  const token = Array.isArray(rawToken) ? rawToken[0] : rawToken;

  // The shared V2 component moves the token into session-scoped pending state
  // (or a URL fragment fallback) and replaces this token-bearing path with the
  // canonical /invites/accept route before any acceptance is attempted.
  return <WorkspaceInvitationAcceptance initialToken={token ?? null} />;
}
