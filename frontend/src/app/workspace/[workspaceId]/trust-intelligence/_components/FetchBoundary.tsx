"use client";

import { useEffect, useState } from "react";

import {
  api,
  type TrustIntelligenceDomainResponse,
  type TrustIntelligenceSubdomainResponse,
  type TrustIntelligenceSubdomainSlug,
} from "@/lib/api";

export function useTrustIntelligenceDomain(workspaceId: number) {
  const [data, setData] = useState<TrustIntelligenceDomainResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;

    if (!Number.isInteger(workspaceId) || workspaceId < 1) {
      setError("Invalid workspace identifier.");
      setLoading(false);
      return () => {
        active = false;
      };
    }

    setLoading(true);
    setError(null);

    void api
      .getTrustIntelligence(workspaceId)
      .then((result) => {
        if (!active) return;
        setData(result);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setError(reason instanceof Error ? reason.message : "Trust Intelligence could not be loaded.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [workspaceId]);

  return { data, error, loading };
}

export function useTrustIntelligenceSubdomain(
  workspaceId: number,
  subdomain: TrustIntelligenceSubdomainSlug,
) {
  const [data, setData] = useState<TrustIntelligenceSubdomainResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;

    if (!Number.isInteger(workspaceId) || workspaceId < 1) {
      setError("Invalid workspace identifier.");
      setLoading(false);
      return () => {
        active = false;
      };
    }

    setLoading(true);
    setError(null);

    void api
      .getTrustIntelligenceSubdomain(workspaceId, subdomain)
      .then((result) => {
        if (!active) return;
        setData(result);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setError(reason instanceof Error ? reason.message : "The requested Trust Intelligence surface could not be loaded.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [workspaceId, subdomain]);

  return { data, error, loading };
}

export function PageLoading() {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      {[0, 1, 2, 3].map((item) => (
        <div key={item} className="h-28 animate-pulse rounded-2xl border border-slate-200 bg-slate-100" />
      ))}
    </div>
  );
}

export function PageError({ message }: { message: string }) {
  return (
    <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5">
      <div className="text-sm font-semibold text-rose-900">Trust Intelligence surface unavailable</div>
      <div className="mt-1 text-sm leading-6 text-rose-800">{message}</div>
      <div className="mt-3 text-xs leading-5 text-rose-700">
        This surface does not synthesize or substitute institutional state in the browser. Resolve the canonical backend read path and reload.
      </div>
    </div>
  );
}
