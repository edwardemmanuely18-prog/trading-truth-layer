import Image from "next/image";
import { notFound } from "next/navigation";

interface PageProps {
  params: Promise<{ reportId: string }>;
}

type PublicReportVerificationResponse = {
  report: {
    report_id: string;
    report_series_id: string;
    report_type: string;
    report_title: string;
    report_version: number;
    public_summary: string;
    disclosure_mode: "SUMMARY_ONLY" | "REDACTED_SUMMARY";
    generated_at: string;
    published_at: string;
  };
  publication: {
    status: "PUBLISHED";
    disclosure_mode: string;
    document_access: "NOT_AUTHORIZED";
  };
  artifact_integrity: {
    verification_status: "VERIFIED" | "NOT_VERIFIED";
    signature_valid: boolean | null;
    signing_key_trusted_at_issuance: boolean | null;
    signature_algorithm: string | null;
    manifest_sha256: string | null;
    content_sha256: string | null;
    byte_length: number | null;
    media_type: string | null;
    artifact_role: string | null;
    artifact_status: "NOT_REVOKED" | "REVOKED" | "UNRESOLVED";
  };
  notices: string[];
};

const RAW_API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8001";
const NORMALIZED_API_BASE_URL = RAW_API_BASE_URL.replace(/\/+$/, "").replace(/\/api$/i, "");
const API_BASE_URL = `${NORMALIZED_API_BASE_URL}/api`;

export const dynamic = "force-dynamic";

async function loadPublicReportVerification(reportId: string): Promise<PublicReportVerificationResponse> {
  const response = await fetch(
    `${API_BASE_URL}/public/verify/report/${encodeURIComponent(reportId)}`,
    { cache: "no-store" },
  );
  if (response.status === 404) notFound();
  if (!response.ok) throw new Error("TTL public report verification service is unavailable.");
  return (await response.json()) as PublicReportVerificationResponse;
}

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Not available";
  return new Intl.DateTimeFormat("en", {
    dateStyle: "long",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(date);
}

function formatBytes(value: number | null): string {
  if (value === null || !Number.isFinite(value) || value < 0) return "Not available";
  if (value < 1024) return `${value} bytes`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(2)} KB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

function StatusPill({ verified }: { verified: boolean }) {
  return verified ? (
    <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold tracking-wide text-emerald-800">
      VERIFIED
    </span>
  ) : (
    <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-semibold tracking-wide text-amber-900">
      NOT VERIFIED
    </span>
  );
}

function Fingerprint({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
      <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</div>
      <div className="mt-2 break-all font-mono text-xs leading-5 text-slate-800">{value || "Not available"}</div>
    </div>
  );
}

export default async function PublicReportVerificationPage({ params }: PageProps) {
  const { reportId } = await params;
  const result = await loadPublicReportVerification(reportId);
  const verified = result.artifact_integrity.verification_status === "VERIFIED";
  const report = result.report;
  const proof = result.artifact_integrity;

  return (
    <main className="min-h-screen bg-slate-100 px-4 py-10 sm:px-6">
      <div className="mx-auto max-w-5xl overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
        <header className="border-b border-slate-200 px-6 py-7 sm:px-9">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
            Trading Truth Layer · Public Report Registry
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
              {report.report_title}
            </h1>
            <StatusPill verified={verified} />
          </div>
          <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
            This page presents the authorized public summary of one immutable TTL report version and verifies the exact linked Artifact Integrity record.
          </p>
          <div className="mt-5 flex flex-wrap gap-x-6 gap-y-2 text-xs text-slate-500">
            <span>Report ID: <strong className="font-mono text-slate-800">{report.report_id}</strong></span>
            <span>Type: <strong className="text-slate-800">{report.report_type.replace(/_/g, " ")}</strong></span>
            <span>Version: <strong className="text-slate-800">{report.report_version}</strong></span>
          </div>
        </header>

        <div className="grid gap-6 px-6 py-7 sm:px-9 lg:grid-cols-[1.2fr_0.8fr]">
          <section>
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
              Authorized report summary
            </div>
            <p className="mt-3 whitespace-pre-wrap text-sm leading-7 text-slate-700">
              {report.public_summary}
            </p>
            <div className="mt-6 grid gap-3 sm:grid-cols-2">
              <div className="rounded-xl border border-slate-200 p-4">
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Generated</div>
                <div className="mt-2 text-sm font-medium text-slate-900">{formatDate(report.generated_at)}</div>
              </div>
              <div className="rounded-xl border border-slate-200 p-4">
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Published</div>
                <div className="mt-2 text-sm font-medium text-slate-900">{formatDate(report.published_at)}</div>
              </div>
              <div className="rounded-xl border border-slate-200 p-4">
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Publication state</div>
                <div className="mt-2 text-sm font-medium text-slate-900">{result.publication.status}</div>
              </div>
              <div className="rounded-xl border border-slate-200 p-4">
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Disclosure</div>
                <div className="mt-2 text-sm font-medium text-slate-900">{report.disclosure_mode.replace(/_/g, " ")}</div>
              </div>
            </div>
          </section>

          <aside className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
              Artifact Integrity
            </div>
            <div className="mt-3 flex items-center justify-between gap-3">
              <span className="text-sm font-semibold text-slate-900">Cryptographic verification</span>
              <StatusPill verified={verified} />
            </div>
            <dl className="mt-5 space-y-4 text-sm">
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Digital signature</dt>
                <dd className="text-right font-medium text-slate-900">
                  {proof.signature_valid === null ? "Not established" : proof.signature_valid ? "Valid" : "Invalid"}
                </dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Signing-key trust</dt>
                <dd className="text-right font-medium text-slate-900">
                  {proof.signing_key_trusted_at_issuance === null
                    ? "Not established"
                    : proof.signing_key_trusted_at_issuance ? "Trusted at issuance" : "Not trusted"}
                </dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Signature algorithm</dt>
                <dd className="font-medium text-slate-900">{proof.signature_algorithm || "Not available"}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Artifact lifecycle</dt>
                <dd className="font-medium text-slate-900">{proof.artifact_status.replace(/_/g, " ")}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Content size</dt>
                <dd className="font-medium text-slate-900">{formatBytes(proof.byte_length)}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-slate-500">Media type</dt>
                <dd className="font-medium text-slate-900">{proof.media_type || "Not available"}</dd>
              </div>
            </dl>
            <div className="mt-6 border-t border-slate-200 pt-5">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                Public report verification QR
              </div>
              <div className="mt-3 flex flex-col items-center rounded-xl border border-slate-200 bg-white p-4">
                <Image
                  src={`${API_BASE_URL}/public/verify/report/${encodeURIComponent(report.report_id)}/qr`}
                  alt={`QR code linking to TTL Public Report Verification for report ${report.report_id}`}
                  width={224}
                  height={224}
                  priority
                  unoptimized
                  className="h-56 w-56 max-w-full object-contain"
                />
                <p className="mt-3 max-w-xs text-center text-xs leading-5 text-slate-600">
                  Scan to open this exact report identity and recheck its live publication and Artifact Integrity status.
                </p>
              </div>
              <p className="mt-3 text-[11px] leading-5 text-slate-500">
                This QR is a public locator, not a cryptographic proof and not permission to download the report.
              </p>
            </div>
          </aside>
        </div>

        <section className="border-t border-slate-200 px-6 py-7 sm:px-9">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
            Integrity fingerprints
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <Fingerprint label="Signed manifest SHA-256" value={proof.manifest_sha256} />
            <Fingerprint label="Content SHA-256" value={proof.content_sha256} />
          </div>
        </section>

        <section className="border-t border-slate-200 px-6 py-6 sm:px-9">
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-950">
            <strong>Document access is not authorized.</strong> This registry page verifies the report's public disclosure record and linked artifact integrity. It does not provide the original PDF, expose internal evidence or establish the truth of the report's conclusions.
          </div>
          <ul className="mt-5 space-y-2 text-xs leading-5 text-slate-500">
            {result.notices.map((notice, index) => <li key={`${index}-${notice}`}>{notice}</li>)}
          </ul>
        </section>

        <footer className="border-t border-slate-200 bg-slate-50 px-6 py-4 text-[10px] text-slate-500 sm:px-9">
          TTL Public Report Registry · Report identity and claim-certificate identity are separate verification domains.
        </footer>
      </div>
    </main>
  );
}
