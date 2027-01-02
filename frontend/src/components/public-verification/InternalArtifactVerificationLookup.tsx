"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/AuthProvider";
import {
  apiFetch,
  getStoredActiveWorkspaceId,
  isApiError,
} from "@/lib/api";
import PublicArtifactIntegrityCheck from "@/components/public-verification/PublicArtifactIntegrityCheck";

type IntegrityProof = {
  verification_status: string;
  signature_valid: boolean;
  signing_key_trusted_at_issuance: boolean;
  signature_algorithm: string;
  manifest_sha256: string;
  content_sha256: string | null;
  byte_length: number | null;
  media_type: string | null;
  artifact_role: string;
  artifact_type?: string;
  artifact_version?: number;
  created_at: string | null;
  scope_notice: string;
};

type ClaimVerification = {
  certificate_id: string;
  verification_record_status: string;
  claim: {
    claim_id: number | null;
    claim_type: string;
    name: string;
    version: number;
    claim_hash: string | null;
  };
  lifecycle: {
    status: string;
    visibility: string;
    verified_at: string | null;
    locked_at: string | null;
  };
  verification: {
    state: string | null;
    band: string | null;
    score: number | null;
    maximum: number | null;
    generated_at: string | null;
    limitations?: string[];
  };
  evidence_basis: {
    evidence_count: number;
    source_count: number;
    quality: string | null;
  };
};

type ArtifactRecord = {
  artifact_id: string;
  artifact_version: number;
  artifact_type: string;
  title: string;
  file_name: string;
  media_type: string;
  byte_length: number;
  content_sha256: string;
  publication_authorized: boolean;
  external_access_enabled: boolean;
};

type ArtifactResponse = {
  artifact: ArtifactRecord;
  artifact_integrity?: IntegrityProof | null;
  integrity_verification?: Record<string, unknown>;
  claim_verification?: ClaimVerification | null;
  verification_mode?: string;
  document_access?: string;
};

type LegacyLookupResponse = {
  verification_target: {
    workspace_id: number;
    artifact_id: string;
    artifact_version: number;
    artifact_type: string;
    certificate_id: string | null;
  };
  publication_authorized: false;
  external_access_enabled: false;
  document_access: "NOT_AUTHORIZED";
};

type Props = {
  workspaceId?: number;
  artifactId?: string;
  artifactVersion?: number;
  certificateId?: string | null;
  legacyReference?: string;
  legacyKind?: "claim" | "artifact";
};

function formatBytes(value: number): string {
  if (!Number.isFinite(value) || value < 0) return "Not available";
  if (value < 1024) return `${value} bytes`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

function displayClaimState(value: unknown): string {
  return typeof value === "string" && value.trim()
    ? value.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase())
    : "Not supplied";
}

function ErrorPanel({ title, message }: { title: string; message: string }) {
  return (
    <div className="rounded-2xl border border-amber-300 bg-amber-50 p-5" role="alert">
      <h2 className="text-base font-semibold text-amber-950">{title}</h2>
      <p className="mt-2 text-sm leading-6 text-amber-900">{message}</p>
    </div>
  );
}

export default function InternalArtifactVerificationLookup({
  workspaceId,
  artifactId,
  artifactVersion,
  certificateId = null,
  legacyReference,
  legacyKind = "artifact",
}: Props) {
  const { user, workspaces, loading: authLoading, isAuthenticated } = useAuth();
  const [result, setResult] = useState<ArtifactResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ title: string; message: string } | null>(null);

  const requestedPath = useMemo(() => {
    if (workspaceId && artifactId && artifactVersion) {
      const query = certificateId
        ? `?certificate_id=${encodeURIComponent(certificateId)}`
        : "";
      return `/verify/internal/artifact/${workspaceId}/${artifactId}/${artifactVersion}${query}`;
    }
    const value = legacyReference ?? "";
    return legacyKind === "claim"
      ? `/verify/claim/${encodeURIComponent(value)}`
      : `/verify/artifact/${encodeURIComponent(value)}`;
  }, [workspaceId, artifactId, artifactVersion, certificateId, legacyReference, legacyKind]);

  useEffect(() => {
    if (authLoading) return;
    if (!isAuthenticated) {
      setLoading(false);
      setResult(null);
      setError(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);
    setResult(null);

    async function loadExact(workspace: number, id: string, version: number, cert: string | null) {
      const params = new URLSearchParams({ artifact_version: String(version) });
      if (cert) params.set("certificate_id", cert);
      return apiFetch<ArtifactResponse>(
        `/workspaces/${workspace}/public-trust-layer/artifacts/${encodeURIComponent(id)}?${params.toString()}`,
        { cache: "no-store" },
      );
    }

    async function loadLegacy() {
      const memberWorkspaceIds = Array.from(new Set(workspaces.map((item) => item.workspace_id)));
      const preferred = getStoredActiveWorkspaceId();
      const ordered = [
        ...(preferred && memberWorkspaceIds.includes(preferred) ? [preferred] : []),
        ...memberWorkspaceIds.filter((id) => id !== preferred),
      ];
      if (ordered.length === 0) {
        throw new Error("This account does not have an accessible workspace for this verification reference.");
      }

      const candidates: LegacyLookupResponse[] = [];
      for (const workspace of ordered) {
        try {
          const found = await apiFetch<LegacyLookupResponse>(
            `/workspaces/${workspace}/public-trust-layer/artifacts?verification_reference=${encodeURIComponent(legacyReference ?? "")}`,
            { cache: "no-store" },
          );
          candidates.push(found);
        } catch (lookupError) {
          if (isApiError(lookupError) && [401, 403, 404].includes(lookupError.status)) continue;
          throw lookupError;
        }
      }

      if (candidates.length === 0) {
        throw new Error(
          "No matching internal report was found in your accessible workspaces. Sign in with the workspace that generated this report, or regenerate the report to receive a current QR code.",
        );
      }
      if (candidates.length > 1) {
        throw new Error(
          "This older QR reference matches more than one report in your accessible workspaces. Use the QR on a newly generated report, which identifies its exact artifact version.",
        );
      }

      const target = candidates[0].verification_target;
      return loadExact(
        target.workspace_id,
        target.artifact_id,
        target.artifact_version,
        target.certificate_id,
      );
    }

    void (async () => {
      try {
        let loaded: ArtifactResponse;
        if (workspaceId && artifactId && artifactVersion) {
          const member = workspaces.some((item) => item.workspace_id === workspaceId);
          if (!member) {
            throw new Error("You are signed in, but this account is not a member of the workspace that owns this report.");
          }
          loaded = await loadExact(workspaceId, artifactId, artifactVersion, certificateId);
        } else {
          loaded = await loadLegacy();
        }
        if (!cancelled) setResult(loaded);
      } catch (loadError) {
        if (cancelled) return;
        const status = isApiError(loadError) ? loadError.status : null;
        setError({
          title: status === 401 ? "Your session needs to be refreshed" : status === 403 ? "Workspace access is not authorized" : "Verification could not be resolved",
          message: loadError instanceof Error
            ? loadError.message
            : "The internal verification service could not resolve this report.",
        });
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => { cancelled = true; };
  }, [
    authLoading,
    isAuthenticated,
    workspaces,
    workspaceId,
    artifactId,
    artifactVersion,
    certificateId,
    legacyReference,
    legacyKind,
  ]);

  const signInHref = `/login?redirect=${encodeURIComponent(requestedPath)}`;

  return (
    <main className="min-h-screen bg-slate-100 px-4 py-10 sm:px-6">
      <div className="mx-auto max-w-5xl overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
        <header className="border-b border-slate-200 px-6 py-7 sm:px-9">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">Trading Truth Layer · Internal verification</div>
          <h1 className="mt-3 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">Internal report verification</h1>
          <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
            This verification is available to authorized members of the report’s workspace. It checks the exact registered PDF and, where supplied, its canonical TVS claim certificate. It does not publish the report or grant document access.
          </p>
        </header>

        <section className="space-y-5 px-6 py-7 sm:px-9">
          {authLoading || loading ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 text-sm text-slate-600" role="status" aria-live="polite">
              Resolving authenticated workspace verification…
            </div>
          ) : null}

          {!authLoading && !isAuthenticated ? (
            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
              <h2 className="text-base font-semibold text-slate-950">Sign in to verify this internal report</h2>
              <p className="mt-2 text-sm leading-6 text-slate-600">
                This QR belongs to an unpublished internal preview. Sign in with an account that has access to its workspace. No public access or PDF download is enabled by scanning this code.
              </p>
              <Link
                href={signInHref}
                className="mt-4 inline-flex rounded-lg bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
              >
                Sign in to continue
              </Link>
            </div>
          ) : null}

          {error ? <ErrorPanel title={error.title} message={error.message} /> : null}

          {result ? (
            <>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Exact registered artifact</div>
                    <h2 className="mt-1 text-lg font-semibold text-slate-950">{result.artifact.title || result.artifact.artifact_type}</h2>
                    <p className="mt-1 text-sm text-slate-600">{result.artifact.file_name} · version {result.artifact.artifact_version}</p>
                  </div>
                  <span className="rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-900">
                    INTERNAL PREVIEW
                  </span>
                </div>
                <div className="mt-4 grid gap-3 sm:grid-cols-3">
                  <div className="rounded-lg bg-white p-3"><div className="text-[10px] uppercase tracking-wide text-slate-500">PDF size</div><div className="mt-1 text-sm font-semibold text-slate-900">{formatBytes(result.artifact.byte_length)}</div></div>
                  <div className="rounded-lg bg-white p-3"><div className="text-[10px] uppercase tracking-wide text-slate-500">Publication</div><div className="mt-1 text-sm font-semibold text-slate-900">{result.artifact.publication_authorized ? "Authorized" : "Not authorized"}</div></div>
                  <div className="rounded-lg bg-white p-3"><div className="text-[10px] uppercase tracking-wide text-slate-500">External access</div><div className="mt-1 text-sm font-semibold text-slate-900">{result.artifact.external_access_enabled ? "Enabled" : "Disabled"}</div></div>
                </div>
                <div className="mt-3">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Registered PDF SHA-256</div>
                  <code className="mt-1 block break-all rounded-lg border border-slate-200 bg-white px-3 py-3 text-xs leading-5 text-slate-800">{result.artifact.content_sha256}</code>
                </div>
              </div>

              <PublicArtifactIntegrityCheck
                proof={result.artifact_integrity ?? null}
                proofs={[]}
              />

              {result.claim_verification ? (
                <div className="rounded-xl border border-slate-200 p-5">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Canonical TVS claim record</div>
                  <h2 className="mt-2 text-lg font-semibold text-slate-950">{result.claim_verification.claim.name}</h2>
                  <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <div className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] uppercase text-slate-500">Claim</div><div className="mt-1 text-sm font-semibold text-slate-900">#{result.claim_verification.claim.claim_id ?? "—"} · v{result.claim_verification.claim.version}</div></div>
                    <div className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] uppercase text-slate-500">TVS state</div><div className="mt-1 text-sm font-semibold text-slate-900">{displayClaimState(result.claim_verification.verification.state)}</div></div>
                    <div className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] uppercase text-slate-500">TVS band</div><div className="mt-1 text-sm font-semibold text-slate-900">{displayClaimState(result.claim_verification.verification.band)}</div></div>
                    <div className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] uppercase text-slate-500">Lifecycle</div><div className="mt-1 text-sm font-semibold text-slate-900">{displayClaimState(result.claim_verification.lifecycle.status)}</div></div>
                  </div>
                  <p className="mt-3 text-xs leading-5 text-slate-500">TVS verifies the canonical claim record. The separate PDF signature and byte-for-byte identity are shown above; neither proves the factual truth of the claim.</p>
                </div>
              ) : null}

              <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm leading-6 text-amber-950">
                Verification is read-only. The PDF remains an internal preview: publication authorization is false, external access is disabled, and this page does not provide a download link.
              </div>
            </>
          ) : null}
        </section>
      </div>
    </main>
  );
}
