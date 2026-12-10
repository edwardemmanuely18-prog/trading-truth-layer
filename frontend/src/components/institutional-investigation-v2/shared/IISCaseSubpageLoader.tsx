"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useParams } from "next/navigation";
import CaseWorkspaceShell from "../cases/CaseWorkspaceShell";
import { useIISAccessPurpose } from "../domain/IISDomainShell";
import {
  classifyIISFailure, getIISFailureMessage, IISAccessDeniedState,
  IISAccessPurposeRequiredState, IISAuthenticationState, IISErrorState,
  IISLoadingState, IISNotFoundState,
} from "./IISStates";
import { institutionalInvestigationV2Api, type IISCaseApiContext } from "@/lib/institutional-investigation-v2-api";

type ActiveModule = "scope-plan" | "governance-access" | "evidence-coordination" | "temporal-reconstruction" | "investigative-analysis" | "findings-conclusions" | "recommendations-actions" | "reporting-closure";
type CaseDetail = Awaited<ReturnType<typeof institutionalInvestigationV2Api.getCase>>;

export default function IISCaseSubpageLoader({
  activeModule,
  children,
}: {
  activeModule: ActiveModule;
  children: (args: { workspaceId: number; context: IISCaseApiContext; detail: CaseDetail; reload: () => void }) => ReactNode;
}) {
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
      setDetail(null); setError(null); return;
    }
    setLoading(true); setError(null); setDetail(null);
    const context = { workspaceId, investigationId, accessPurpose };
    try { setDetail(await institutionalInvestigationV2Api.getCase(context)); }
    catch (loadError) { setError(loadError); setDetail(null); }
    finally { setLoading(false); }
  }, [workspaceId, investigationId, accessPurpose]);

  useEffect(() => { void load(); }, [load, retryKey]);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1 || !investigationId) return <IISNotFoundState title="Invalid investigation route" />;
  if (accessPurpose.trim().length < 8) return <IISAccessPurposeRequiredState />;
  if (loading && !detail) return <IISLoadingState label="Loading authorized investigation case" />;
  if (error) {
    const kind = classifyIISFailure(error);
    if (kind === "access_denied") return <IISAccessDeniedState title="Case access denied" description="The request was denied by the mandatory IIS case-access policy. Workspace membership does not grant access to this investigation." error={error} />;
    if (kind === "authentication") return <IISAuthenticationState />;
    if (kind === "not_found") return <IISNotFoundState title="Investigation case not found or not visible" />;
    return <IISErrorState message={getIISFailureMessage(error)} onRetry={load} />;
  }
  if (!detail) return <IISLoadingState label="Preparing case workspace" />;
  const context = { workspaceId, investigationId, accessPurpose };
  return <CaseWorkspaceShell workspaceId={workspaceId} record={detail.case} activeModule={activeModule}>{children({ workspaceId, context, detail, reload: () => setRetryKey((value) => value + 1) })}</CaseWorkspaceShell>;
}
