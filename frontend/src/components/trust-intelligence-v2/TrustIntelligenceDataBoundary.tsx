"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type TrustIntelligenceDomainResponse, type TrustIntelligenceSubdomainResponse, type TrustIntelligenceSubdomainSlug } from "@/lib/api";
import { EmptyState } from "./TrustIntelligencePrimitives";
import { asRecord, stringValue } from "./TrustIntelligenceUtils";
import type { UnknownRecord } from "./TrustIntelligenceTypes";

export type DomainPayload = UnknownRecord & {
  domain?: unknown; contract_version?: unknown; workspace_id?: unknown; claim_id?: unknown; version_number?: unknown;
  availability?: unknown; state?: unknown; canonical_state?: unknown; subdomains?: unknown; graphs?: unknown;
  pillar_intelligence?: unknown; pillar_relationships?: unknown; analytical_intelligence?: unknown; institutional_monitoring?: unknown; workspace_claim_monitoring?: unknown;
  temporal_context?: unknown; limitations?: unknown; provenance?: unknown; metadata?: unknown; overview_contract?: unknown;
};
export type SubdomainPayload = UnknownRecord & {
  domain?: unknown; contract_version?: unknown; workspace_id?: unknown; claim_id?: unknown; version_number?: unknown;
  subdomain?: unknown; canonical_state?: unknown; graphs?: unknown; metadata?: unknown;
};

function normalizeDomain(response: TrustIntelligenceDomainResponse): DomainPayload {
  const value = asRecord(response);
  const nested = asRecord(value.data);
  return Object.keys(nested).length ? { ...value, ...nested } : value;
}
function normalizeSubdomain(response: TrustIntelligenceSubdomainResponse): SubdomainPayload {
  const value = asRecord(response);
  const nested = asRecord(value.data);
  return Object.keys(nested).length ? { ...value, ...nested } : value;
}
function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string") return error;
  if (error && typeof error === "object") {
    const record = error as Record<string, unknown>;
    return stringValue(record.detail ?? record.message, "Unable to load the governed Institutional Trust state.");
  }
  return "Unable to load the governed Institutional Trust state.";
}

export function useTrustIntelligenceDomain(workspaceId: number) {
  const [data, setData] = useState<DomainPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    if (!Number.isInteger(workspaceId) || workspaceId < 1) { setData(null); setError("Invalid workspace identifier."); setLoading(false); return; }
    setLoading(true); setError(null);
    try { setData(normalizeDomain(await api.getTrustIntelligence(workspaceId))); }
    catch (cause) { setData(null); setError(errorMessage(cause)); }
    finally { setLoading(false); }
  }, [workspaceId]);
  useEffect(() => { void load(); }, [load]);
  return { data, error, loading, reload: load };
}

export function useTrustIntelligenceSubdomain(workspaceId: number, slug: TrustIntelligenceSubdomainSlug, pageIndex = 0) {
  const [data, setData] = useState<SubdomainPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    if (!Number.isInteger(workspaceId) || workspaceId < 1) { setData(null); setError("Invalid workspace identifier."); setLoading(false); return; }
    setLoading(true); setError(null);
    try {
      const pageSize = 100;
      setData(normalizeSubdomain(await api.getTrustIntelligenceSubdomain(
        workspaceId,
        slug,
        slug === "revalidation" ? {
          eventOffset: Math.max(0, pageIndex) * pageSize,
          requestOffset: Math.max(0, pageIndex) * pageSize,
          pageSize,
        } : undefined,
      )));
    }
    catch (cause) { setData(null); setError(errorMessage(cause)); }
    finally { setLoading(false); }
  }, [workspaceId, slug, pageIndex]);
  useEffect(() => { void load(); }, [load]);
  return { data, error, loading, reload: load };
}

export function PageLoading({ label = "Loading governed institutional state…" }: { label?: string }) {
  return <div className="space-y-4"><div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">{Array.from({ length: 5 }).map((_, index) => <div key={index} className="h-24 animate-pulse rounded-2xl bg-slate-200/70" />)}</div><div className="h-72 animate-pulse rounded-2xl bg-slate-200/60" /><div className="text-xs text-slate-500">{label}</div></div>;
}

export function PageError({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5"><div className="text-sm font-semibold text-rose-950">Institutional Trust is temporarily unavailable</div><p className="mt-1 text-sm leading-6 text-rose-800">{message}</p>{onRetry ? <button type="button" onClick={onRetry} className="mt-4 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800">Retry</button> : null}</div>;
}

export function NoCanonicalState({ scope }: { scope: string }) {
  return <EmptyState title="Governed state is not yet established" description={`The ${scope} is available, but there is not yet enough governed state to establish the institutional synthesis. The interface preserves that uncertainty rather than inferring it in the browser.`} />;
}

export function unwrapSubdomainData(payload: SubdomainPayload | null): UnknownRecord {
  if (!payload) return {};
  const nested = asRecord(payload.subdomain);
  if (Object.keys(nested).length) return nested;
  const data = asRecord(payload.data);
  if (Object.keys(data).length) return data;
  return payload;
}
export function unwrapDomainSubdomains(payload: DomainPayload | null): UnknownRecord { return asRecord(payload?.subdomains); }
export function payloadWorkspace(payload: UnknownRecord): string { return stringValue(payload.workspace_id, "—"); }
