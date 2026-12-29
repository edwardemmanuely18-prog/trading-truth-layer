export const WORKSPACE_EVIDENCE_UPDATED_EVENT = "ttl:workspace-evidence-updated";
export const WORKSPACE_EVIDENCE_UPDATED_STORAGE_KEY = "ttl_workspace_evidence_updated";

export type WorkspaceEvidenceUpdatedDetail = {
  workspaceId: number;
  source: "provider-connection" | "evidence-acquisition" | "evidence-registry";
};

function workspaceIdFromPath(path: string): number | null {
  const match = path.match(/(?:^|\\/)workspaces\\/(\\d+)(?:\\/|$)/i);
  if (!match) return null;
  const value = Number(match[1]);
  return Number.isSafeInteger(value) && value > 0 ? value : null;
}

/**
 * Publish a successful operation so open Evidence Acquisition pages refresh
 * without requiring a manual reload. The storage event propagates to other tabs.
 */
export function publishWorkspaceEvidenceUpdated(
  detail: WorkspaceEvidenceUpdatedDetail,
): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<WorkspaceEvidenceUpdatedDetail>(
    WORKSPACE_EVIDENCE_UPDATED_EVENT,
    { detail },
  ));
  try {
    window.localStorage.setItem(
      WORKSPACE_EVIDENCE_UPDATED_STORAGE_KEY,
      JSON.stringify({ ...detail, timestamp: Date.now() }),
    );
  } catch {
    // Same-tab event and polling remain available if storage is restricted.
  }
}

/**
 * Call only after a successful mutating API request.
 */
export function publishWorkspaceEvidenceUpdatedFromRequest(
  path: string,
  method: string,
): void {
  if (["GET", "HEAD", "OPTIONS"].includes(method.toUpperCase())) return;
  const workspaceId = workspaceIdFromPath(path);
  if (!workspaceId) return;

  const normalizedPath = path.toLowerCase();
  let source: WorkspaceEvidenceUpdatedDetail["source"] | null = null;
  if (normalizedPath.includes("/provider-connections")) {
    source = "provider-connection";
  } else if (normalizedPath.includes("/evidence-acquisition")) {
    source = "evidence-acquisition";
  } else if (normalizedPath.includes("/evidence-registry")) {
    source = "evidence-registry";
  }
  if (source) publishWorkspaceEvidenceUpdated({ workspaceId, source });
}
