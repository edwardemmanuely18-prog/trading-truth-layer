export type ImmediateUcsMaterializationProgress<TClaimType extends string> = {
  workspace_id: number;
  claim_id: number;
  version_number: number;
  claim_type: TClaimType;
  status: "QUEUED";
  operation_id: null;
  progress_percent: 0;
  stage: "Submitting request";
  stage_index: 0;
  stage_count: 12;
  message: string;
};

export function createImmediateUcsMaterializationProgress<
  TClaimType extends string,
>(input: {
  workspaceId: number;
  claimId: number;
  versionNumber: number;
  claimType: TClaimType;
}): ImmediateUcsMaterializationProgress<TClaimType> {
  return {
    workspace_id: input.workspaceId,
    claim_id: input.claimId,
    version_number: input.versionNumber,
    claim_type: input.claimType,
    status: "QUEUED",
    operation_id: null,
    progress_percent: 0,
    stage: "Submitting request",
    stage_index: 0,
    stage_count: 12,
    message:
      "Sending the materialization request. Authoritative server progress will appear when the operation is accepted.",
  };
}


/**
 * Wait until the browser has crossed a paint boundary after a React state
 * update. A single requestAnimationFrame callback runs before paint; resolving
 * there can resume the awaiting async function before pixels are presented.
 * Two frames allow the browser to paint the optimistic banner between them.
 */
export function waitForBrowserPaint(
  scheduleAnimationFrame: (callback: FrameRequestCallback) => number,
): Promise<void> {
  return new Promise((resolve) => {
    scheduleAnimationFrame(() => {
      scheduleAnimationFrame(() => resolve());
    });
  });
}
