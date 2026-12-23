"use client";

import { useRef, useState } from "react";

type PublicArtifactIntegrityProof = {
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

type ComparisonState =
  | { status: "idle" }
  | { status: "checking"; fileName: string }
  | { status: "match"; fileName: string; sha256: string; byteLength: number }
  | { status: "mismatch"; fileName: string; sha256?: string; byteLength: number; reason: string }
  | { status: "error"; fileName: string; message: string };

const MAX_FILE_BYTES = 100 * 1024 * 1024;
const SHA256_PATTERN = /^[a-f0-9]{64}$/i;

function formatBytes(value: number): string {
  if (!Number.isFinite(value) || value < 0) return "Not available";
  if (value < 1024) return `${value} bytes`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDate(value: string | null): string {
  if (!value) return "Not supplied";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Not supplied";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
    timeZone: "UTC",
  }).format(parsed) + " UTC";
}

function toHex(buffer: ArrayBuffer): string {
  return Array.from(new Uint8Array(buffer), (value) => value.toString(16).padStart(2, "0")).join("");
}

function ArtifactIntegrityProofCard({
  proof,
}: {
  proof: PublicArtifactIntegrityProof | null;
}) {
  const [comparison, setComparison] = useState<ComparisonState>({ status: "idle" });
  const requestSequence = useRef(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const proofIsTrusted = Boolean(
    proof &&
      proof.verification_status === "VERIFIED" &&
      proof.signature_valid === true &&
      proof.signing_key_trusted_at_issuance === true &&
      proof.signature_algorithm.toUpperCase() === "ED25519" &&
      SHA256_PATTERN.test(proof.manifest_sha256) &&
      proof.content_sha256 &&
      SHA256_PATTERN.test(proof.content_sha256) &&
      Number.isSafeInteger(proof.byte_length) &&
      (proof.byte_length ?? 0) >= 0 &&
      proof.media_type?.toLowerCase() === "application/pdf" &&
      [
        "PTL_VERIFICATION_CERTIFICATE",
        "PTL_INSTITUTIONAL_CLAIM_REPORT",
        "PTL_ALLOCATOR_DUE_DILIGENCE_REPORT",
      ].includes(proof.artifact_role),
  );

  async function handleFileSelection(file: File | null) {
    const sequence = ++requestSequence.current;
    setComparison({ status: "idle" });
    if (!file) return;

    if (!file.name.toLowerCase().endsWith(".pdf") || (file.type && file.type.toLowerCase() !== "application/pdf")) {
      setComparison({ status: "error", fileName: file.name, message: "Select the original PDF for this registered report artifact." });
      return;
    }

    if (file.size > MAX_FILE_BYTES) {
      setComparison({ status: "error", fileName: file.name, message: "This browser check supports PDF files up to 100 MB. The file was not read." });
      return;
    }

    if (!proofIsTrusted || !proof?.content_sha256 || proof.byte_length === null) {
      setComparison({ status: "error", fileName: file.name, message: "A complete, trusted public artifact proof is not available for comparison." });
      return;
    }

    if (file.size !== proof.byte_length) {
      setComparison({
        status: "mismatch",
        fileName: file.name,
        byteLength: file.size,
        reason: `File size differs from the registered ${formatBytes(proof.byte_length)}. SHA-256 was not calculated.`,
      });
      return;
    }

    if (!globalThis.crypto?.subtle) {
      setComparison({ status: "error", fileName: file.name, message: "Browser SHA-256 is unavailable. Use a modern browser in a secure context and try again." });
      return;
    }

    setComparison({ status: "checking", fileName: file.name });
    try {
      const fileBytes = await file.arrayBuffer();
      if (sequence !== requestSequence.current) return;
      const digest = await globalThis.crypto.subtle.digest("SHA-256", fileBytes);
      if (sequence !== requestSequence.current) return;
      const actualHash = toHex(digest);
      const expectedHash = proof.content_sha256.trim().toLowerCase();
      if (actualHash === expectedHash) {
        setComparison({ status: "match", fileName: file.name, sha256: actualHash, byteLength: file.size });
      } else {
        setComparison({
          status: "mismatch",
          fileName: file.name,
          sha256: actualHash,
          byteLength: file.size,
          reason: "The selected PDF fingerprint does not match the registered artifact fingerprint.",
        });
      }
    } catch {
      if (sequence === requestSequence.current) {
        setComparison({ status: "error", fileName: file.name, message: "The browser could not read or hash this file. The file was not uploaded." });
      }
    }
  }

  if (!proof) {
    return (
      <div className="mt-5 rounded-2xl border border-slate-200 bg-slate-50 p-5 sm:p-6" aria-live="polite">
        <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Public artifact proof</div>
        <h3 className="mt-2 text-lg font-semibold text-slate-900">No public artifact proof is available</h3>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
          This certificate page does not currently carry an active public artifact-verification proof. This does not change the status of the canonical claim record and does not authorize document distribution.
        </p>
      </div>
    );
  }

  if (!proofIsTrusted) {
    return (
      <div className="mt-5 rounded-2xl border border-amber-300 bg-amber-50 p-5 sm:p-6" role="status" aria-live="polite">
        <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-800">Public artifact proof</div>
        <h3 className="mt-2 text-lg font-semibold text-amber-950">Artifact proof could not be verified</h3>
        <p className="mt-2 text-sm leading-6 text-amber-900">The registered proof is incomplete or is not currently trusted. Local file comparison is unavailable.</p>
      </div>
    );
  }

  return (
    <div className="mt-5 rounded-2xl border border-slate-300 bg-white p-5 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-emerald-700">Registered artifact proof</div>
          <h3 className="mt-2 text-lg font-semibold text-slate-950">{proof.artifact_type === "ALLOCATOR_DUE_DILIGENCE_REPORT" ? "Allocator due-diligence report PDF integrity" : proof.artifact_type === "INSTITUTIONAL_CLAIM_REPORT" ? "Institutional claim report PDF integrity" : "Verification-certificate PDF integrity"}</h3>
          <p className="mt-1 text-xs text-slate-500">Artifact version {proof.artifact_version ?? "Not supplied"}</p>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">TTL has verified the registered Ed25519 manifest and the signing-key trust state. To confirm that a saved PDF copy is byte-for-byte identical to this registered report version, select it below for a local SHA-256 comparison.</p>
        </div>
        <span className="rounded-full border border-emerald-300 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-800">SIGNATURE VERIFIED</span>
      </div>

      <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl bg-slate-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Report type</div><div className="mt-1 text-sm font-semibold text-slate-900">{proof.artifact_type === "ALLOCATOR_DUE_DILIGENCE_REPORT" ? "Allocator due-diligence report" : proof.artifact_type === "INSTITUTIONAL_CLAIM_REPORT" ? "Institutional claim report" : "Verification certificate"}</div></div>
        <div className="rounded-xl bg-slate-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Algorithm</div><div className="mt-1 text-sm font-semibold text-slate-900">{proof.signature_algorithm}</div></div>
        <div className="rounded-xl bg-slate-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Registered size</div><div className="mt-1 text-sm font-semibold text-slate-900">{formatBytes(proof.byte_length ?? 0)}</div></div>
        <div className="rounded-xl bg-slate-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Media type</div><div className="mt-1 text-sm font-semibold text-slate-900">PDF</div></div>
        <div className="rounded-xl bg-slate-50 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Proof recorded</div><div className="mt-1 text-sm font-semibold text-slate-900">{formatDate(proof.created_at)}</div></div>
      </div>

      <div className="mt-4 space-y-3">
        <div>
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Registered PDF SHA-256</div>
          <code className="mt-1 block break-all rounded-lg border border-slate-200 bg-slate-50 px-3 py-3 text-xs leading-5 text-slate-800">{proof.content_sha256}</code>
        </div>
        <div>
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Signed manifest SHA-256</div>
          <code className="mt-1 block break-all rounded-lg border border-slate-200 bg-slate-50 px-3 py-3 text-xs leading-5 text-slate-800">{proof.manifest_sha256}</code>
        </div>
      </div>

      <div className="mt-5 rounded-xl border border-slate-200 p-4 sm:p-5">
        <div className="text-sm font-semibold text-slate-950">Compare a local PDF copy</div>
        <p className="mt-1 text-sm leading-6 text-slate-600">Choose the PDF saved on your device. Its size and SHA-256 are checked in this browser only; the file contents are never sent to TTL.</p>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <label className="inline-flex cursor-pointer items-center rounded-lg bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-slate-700">
            Select PDF
            <input
              ref={inputRef}
              type="file"
              accept="application/pdf,.pdf"
              className="sr-only"
              disabled={comparison.status === "checking"}
              onChange={(event) => {
                const selected = event.currentTarget.files?.[0] ?? null;
                event.currentTarget.value = "";
                void handleFileSelection(selected);
              }}
            />
          </label>
          {comparison.status === "checking" ? <span className="text-sm text-slate-600" role="status" aria-live="polite">Calculating SHA-256 locally…</span> : null}
        </div>

        {comparison.status === "match" ? (
          <div className="mt-4 rounded-xl border border-emerald-300 bg-emerald-50 p-4" role="status" aria-live="polite">
            <div className="text-sm font-bold text-emerald-900">MATCH — FILE FINGERPRINT CONFIRMED</div>
            <p className="mt-1 text-sm leading-6 text-emerald-900">The selected PDF has the same byte length and SHA-256 fingerprint as the registered artifact.</p>
            <p className="mt-2 break-all text-xs text-emerald-800">{comparison.fileName} · {formatBytes(comparison.byteLength)}</p>
            <code className="mt-2 block break-all text-xs text-emerald-900">{comparison.sha256}</code>
          </div>
        ) : null}

        {comparison.status === "mismatch" ? (
          <div className="mt-4 rounded-xl border border-rose-300 bg-rose-50 p-4" role="alert" aria-live="assertive">
            <div className="text-sm font-bold text-rose-900">MISMATCH — FILE DOES NOT MATCH</div>
            <p className="mt-1 text-sm leading-6 text-rose-900">{comparison.reason}</p>
            <p className="mt-2 break-all text-xs text-rose-800">{comparison.fileName} · {formatBytes(comparison.byteLength)}</p>
            {comparison.sha256 ? <code className="mt-2 block break-all text-xs text-rose-900">Calculated SHA-256: {comparison.sha256}</code> : null}
          </div>
        ) : null}

        {comparison.status === "error" ? (
          <div className="mt-4 rounded-xl border border-amber-300 bg-amber-50 p-4" role="alert" aria-live="assertive">
            <div className="text-sm font-bold text-amber-950">COMPARISON UNAVAILABLE</div>
            <p className="mt-1 text-sm leading-6 text-amber-900">{comparison.message}</p>
          </div>
        ) : null}
      </div>

      <p className="mt-4 text-xs leading-5 text-slate-500">{proof.scope_notice} A matching fingerprint confirms byte-for-byte identity with the registered PDF; it does not assess the truth or quality of the underlying claim.</p>
      <p className="mt-2 text-[11px] leading-5 text-slate-500">Privacy: the selected file is read locally by your browser. No upload, file transfer, filename transmission or storage operation is performed by this comparison.</p>
    </div>
  );
}


export default function PublicArtifactIntegrityCheck({
  proof,
  proofs,
}: {
  proof: PublicArtifactIntegrityProof | null;
  proofs?: PublicArtifactIntegrityProof[];
}) {
  const resolvedProofs = proofs?.length ? proofs : proof ? [proof] : [];
  if (resolvedProofs.length === 0) {
    return <ArtifactIntegrityProofCard proof={null} />;
  }
  return (
    <div className="mt-5 space-y-4">
      {resolvedProofs.map((item, index) => (
        <ArtifactIntegrityProofCard
          key={`${item.manifest_sha256}:${item.artifact_version ?? index}`}
          proof={item}
        />
      ))}
    </div>
  );
}
