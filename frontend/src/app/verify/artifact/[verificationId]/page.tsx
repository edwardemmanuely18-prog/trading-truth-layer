import { notFound } from "next/navigation";
import PublicArtifactIntegrityCheck from "@/components/public-verification/PublicArtifactIntegrityCheck";

interface PageProps {
  params: Promise<{ verificationId: string }>;
}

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

type ArtifactVerificationResponse = {
  verification_id: string;
  artifact_integrity: PublicArtifactIntegrityProof;
};

const RAW_API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8001";
const NORMALIZED_API_BASE_URL = RAW_API_BASE_URL.replace(/\/+$/, "").replace(/\/api$/i, "");
const API_BASE_URL = `${NORMALIZED_API_BASE_URL}/api`;

async function loadArtifactVerification(verificationId: string): Promise<ArtifactVerificationResponse> {
  const response = await fetch(
    `${API_BASE_URL}/public/verify/artifact/${encodeURIComponent(verificationId)}`,
    { cache: "no-store" },
  );
  if (response.status === 404) notFound();
  if (!response.ok) throw new Error("TTL artifact verification service is unavailable.");
  return (await response.json()) as ArtifactVerificationResponse;
}

export default async function PublicArtifactVerificationPage({ params }: PageProps) {
  const { verificationId } = await params;
  const result = await loadArtifactVerification(verificationId);
  return (
    <main className="min-h-screen bg-slate-100 px-4 py-10 sm:px-6">
      <div className="mx-auto max-w-5xl overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
        <header className="border-b border-slate-200 px-6 py-7 sm:px-9">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">TTL · Independent artifact verification</div>
          <h1 className="mt-3 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">{result.artifact_integrity.artifact_type === "ALLOCATOR_DUE_DILIGENCE_REPORT" ? "Allocator report integrity verification" : "Report artifact verification"}</h1>
          <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
            This page verifies the exact registered PDF artifact, its Ed25519 manifest signature, signing-key trust state and SHA-256 fingerprint. It does not publish the report, grant document access or assess the truth of its conclusions.
          </p>
        </header>
        <section className="px-6 py-7 sm:px-9">
          <PublicArtifactIntegrityCheck proof={result.artifact_integrity ?? null} proofs={[]} />
          <div className="mt-6 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm leading-6 text-amber-950">
            The QR code is an opaque locator to this proof record. A successful artifact check does not publish the PDF, authorize external document access, or establish the truth of the underlying claim.
          </div>
        </section>
      </div>
    </main>
  );
}
