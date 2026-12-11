"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import CaseWorkspaceShell from "@/components/institutional-investigation-v2/cases/CaseWorkspaceShell";
import CaseOverview from "@/components/institutional-investigation-v2/cases/CaseOverview";
import { useIISAccessPurpose } from "@/components/institutional-investigation-v2/domain/IISDomainShell";
import {
  classifyIISFailure,
  getIISFailureMessage,
  IISAccessDeniedState,
  IISAccessPurposeRequiredState,
  IISAuthenticationState,
  IISErrorState,
  IISLoadingState,
  IISNotFoundState,
} from "@/components/institutional-investigation-v2/shared/IISStates";
import { institutionalInvestigationV2Api } from "@/lib/institutional-investigation-v2-api";
import type { IISCaseApiContext } from "@/lib/institutional-investigation-v2-api";

type CaseDetail = Awaited<ReturnType<typeof institutionalInvestigationV2Api.getCase>>;

export default function InstitutionalInvestigationV2CasePage() {
  const params = useParams<{ workspaceId: string; investigationId: string }>();
  const workspaceId = Number(params.workspaceId);
  const investigationId = String(params.investigationId || "");
  const { accessPurpose } = useIISAccessPurpose();
  const [detail, setDetail] = useState<CaseDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [retryKey, setRetryKey] = useState(0);

  const load = useCallback(async () => {
    if (accessPurpose.trim().length < 8) {
      setDetail(null);
      setError(null);
      return;
    }
    setLoading(true);
    setError(null);
    setDetail(null);
    const context: IISCaseApiContext = { workspaceId, investigationId, accessPurpose };
    try {
      const result = await institutionalInvestigationV2Api.getCase(context);
      setDetail(result);
    } catch (loadError) {
      setError(loadError);
      setDetail(null);
    } finally {
      setLoading(false);
    }
  }, [workspaceId, investigationId, accessPurpose, retryKey]);

  useEffect(() => { void load(); }, [load]);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1 || !investigationId) return <IISNotFoundState title="Invalid investigation route" />;
  if (accessPurpose.trim().length < 8) return <IISAccessPurposeRequiredState />;
  if (loading && !detail) return <IISLoadingState label="Loading authorized investigation case" />;
  if (error) {
    const kind = classifyIISFailure(error);
    if (kind === "access_denied") return <IISAccessDeniedState title="Case access denied" description="The case-detail request was denied by the mandatory IIS case-access policy. Workspace membership does not grant access to this investigation." error={error} />;
    if (kind === "authentication") return <IISAuthenticationState />;
    if (kind === "not_found") return <IISNotFoundState title="Investigation case not found or not visible" />;
    return <IISErrorState message={getIISFailureMessage(error)} onRetry={() => setRetryKey((value) => value + 1)} />;
  }
  if (!detail) return <IISLoadingState label="Preparing case workspace" />;

  return (
    <CaseWorkspaceShell workspaceId={workspaceId} record={detail.case}>
      <CaseOverview detail={detail} />
    </CaseWorkspaceShell>
  );
}
