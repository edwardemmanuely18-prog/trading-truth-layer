import Link from "next/link";
import type { PublicLegalDocument } from "@/lib/public-legal-documents/types";

type PublicLegalDocumentShellProps = {
  document: PublicLegalDocument;
};

function formatDate(value: string | null): string {
  if (!value) return "Not assigned";
  const parsed = new Date(`${value.slice(0, 10)}T00:00:00.000Z`);
  if (Number.isNaN(parsed.getTime())) return "Not assigned";
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(parsed);
}

function formatScope(value: string): string {
  if (value === "GLOBAL_PLATFORM_SCOPE") return "Global platform scope";
  if (value === "UNCONFIRMED") return "Pending confirmation";
  return value.replaceAll("_", " ");
}

function DocumentStatus({ status }: { status: PublicLegalDocument["lifecycleStatus"] }) {
  const label = status === "EFFECTIVE" ? "Effective" : status.replaceAll("_", " ");
  const tone = status === "EFFECTIVE"
    ? "border-emerald-300/40 bg-emerald-300/10 text-emerald-100"
    : status === "DRAFT"
      ? "border-amber-300/40 bg-amber-300/10 text-amber-100"
      : "border-slate-300/30 bg-white/[0.06] text-slate-200";
  return (
    <span className={`inline-flex items-center rounded-full border px-3 py-1 text-[10px] font-bold uppercase tracking-[0.18em] ${tone}`}>
      {label}
    </span>
  );
}

export function PublicLegalDocumentShell({ document }: PublicLegalDocumentShellProps) {
  const isDraft = document.lifecycleStatus === "DRAFT";
  const isEffective = document.lifecycleStatus === "EFFECTIVE";

  return (
    <main className="mx-auto w-full max-w-[1180px] px-5 py-10 sm:px-8 sm:py-14 lg:px-10">
      <nav aria-label="Breadcrumb" className="mb-7 flex flex-wrap items-center gap-2 text-xs font-medium text-slate-500">
        <Link href="/" className="transition hover:text-blue-700">Home</Link>
        <span aria-hidden="true">/</span>
        <Link href="/pricing" className="transition hover:text-blue-700">Public information</Link>
        <span aria-hidden="true">/</span>
        <span aria-current="page" className="text-slate-700">{document.title}</span>
      </nav>

      <header className="relative isolate overflow-hidden rounded-[28px] border border-slate-800 bg-[#061326] px-6 py-8 text-white shadow-[0_20px_70px_rgba(2,8,23,0.16)] sm:px-9 sm:py-10 lg:px-11">
        <div aria-hidden="true" className="pointer-events-none absolute -right-24 -top-28 -z-10 h-80 w-80 rounded-full bg-blue-500/15 blur-3xl" />
        <div aria-hidden="true" className="pointer-events-none absolute -bottom-36 left-1/3 -z-10 h-72 w-72 rounded-full bg-cyan-400/10 blur-3xl" />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[10px] font-bold uppercase tracking-[0.24em] text-blue-200/75">
            Public document · {document.documentKey.replaceAll("_", " ")}
          </p>
          <DocumentStatus status={document.lifecycleStatus} />
        </div>
        <h1 className="mt-6 max-w-4xl text-3xl font-semibold tracking-tight text-white sm:text-4xl lg:text-[42px]">
          {document.title}
        </h1>
        <p className="mt-4 max-w-3xl text-sm leading-7 text-slate-300 sm:text-base sm:leading-8">
          {document.summary}
        </p>
        <dl className="mt-8 grid gap-3 border-t border-white/10 pt-6 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-white/10 bg-white/[0.04] px-4 py-3">
            <dt className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Document revision</dt>
            <dd className="mt-1.5 text-sm font-semibold text-white">{document.version} · {document.lifecycleStatus}</dd>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/[0.04] px-4 py-3">
            <dt className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Effective date</dt>
            <dd className="mt-1.5 text-sm font-semibold text-white">{formatDate(document.effectiveAt)}</dd>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/[0.04] px-4 py-3">
            <dt className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Last updated</dt>
            <dd className="mt-1.5 text-sm font-semibold text-white">{formatDate(document.lastUpdatedAt)}</dd>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/[0.04] px-4 py-3">
            <dt className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Scope</dt>
            <dd className="mt-1.5 text-sm font-semibold text-white">{formatScope(document.jurisdictionScope)}</dd>
          </div>
        </dl>
      </header>

      {isDraft ? (
        <section role="note" aria-label="Draft document notice" className="mt-6 rounded-2xl border border-amber-300 bg-amber-50 px-5 py-4 text-amber-950 sm:px-6">
          <div className="flex items-start gap-3">
            <span aria-hidden="true" className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-amber-200 text-sm font-bold">!</span>
            <div>
              <h2 className="text-sm font-bold">Controlled draft — not effective</h2>
              <p className="mt-1.5 text-sm leading-6 text-amber-900">
                This document is a working draft and is not the current effective policy.
              </p>
            </div>
          </div>
        </section>
      ) : null}

      <div className="mt-8 grid gap-8 lg:grid-cols-[minmax(0,1fr)_280px] lg:items-start">
        <article className="min-w-0 rounded-[24px] border border-slate-200 bg-white px-5 py-7 shadow-[0_10px_35px_rgba(15,23,42,0.04)] sm:px-8 sm:py-9">
          <div className="max-w-none">
            {document.introduction.map((block, index) => {
              if (block.type === "list") {
                return (
                  <ul key={`intro-list-${index}`} className="mb-6 space-y-2.5 pl-5 text-[14px] leading-7 text-slate-700 marker:text-blue-600">
                    {block.items.map((item, itemIndex) => (
                      <li key={`intro-item-${itemIndex}`} className="pl-1">{item}</li>
                    ))}
                  </ul>
                );
              }
              return (
                <p key={`intro-paragraph-${index}`} className="mb-5 text-[15px] leading-8 text-slate-700 last:mb-0">
                  {block.text}
                </p>
              );
            })}
            {document.sections.map((section) => (
              <section key={section.id} id={section.id} className="scroll-mt-28 border-t border-slate-100 pt-7 first:mt-8 first:border-t-0 first:pt-0 sm:pt-8">
                <h2 className="text-xl font-semibold tracking-tight text-slate-950 sm:text-[22px]">{section.title}</h2>
                <div className="mt-4 space-y-4">
                  {section.blocks.map((block, blockIndex) => {
                    if (block.type === "list") {
                      return (
                        <ul key={`${section.id}-list-${blockIndex}`} className="space-y-2.5 pl-5 text-[14px] leading-7 text-slate-700 marker:text-blue-600">
                          {block.items.map((item, itemIndex) => (
                            <li key={`${section.id}-item-${itemIndex}`} className="pl-1">{item}</li>
                          ))}
                        </ul>
                      );
                    }
                    return (
                      <p key={`${section.id}-paragraph-${blockIndex}`} className="text-[14px] leading-7 text-slate-700">{block.text}</p>
                    );
                  })}
                </div>
              </section>
            ))}
          </div>
        </article>

        <aside className="space-y-5 lg:sticky lg:top-8">
          <nav aria-label="On this page" className="rounded-[22px] border border-slate-200 bg-white p-5 shadow-[0_10px_35px_rgba(15,23,42,0.04)]">
            <h2 className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">On this page</h2>
            <ol className="mt-4 space-y-2.5">
              {document.sections.map((section, index) => (
                <li key={section.id}>
                  <a href={`#${section.id}`} className="group flex gap-2 text-[12px] leading-5 text-slate-600 transition hover:text-blue-700">
                    <span className="w-5 shrink-0 font-semibold tabular-nums text-slate-400 group-hover:text-blue-600">{String(index + 1).padStart(2, "0")}</span>
                    <span>{section.title.replace(/^\d+\.\s*/, "")}</span>
                  </a>
                </li>
              ))}
            </ol>
          </nav>

          <section className="rounded-[22px] border border-slate-200 bg-slate-50 p-5">
            <h2 className="text-sm font-semibold text-slate-900">Document control</h2>
            <p className="mt-2 text-xs leading-5 text-slate-600">
              {isEffective
                ? `Published ${formatDate(document.publishedAt)} and effective from ${formatDate(document.effectiveAt)}. The content fingerprint identifies this exact revision.`
                : `Draft prepared ${formatDate(document.draftPreparedOn)}. Content fingerprint is calculated from the canonical UTF-8 source file.`}
            </p>
            <p className="mt-3 break-all font-mono text-[9px] leading-4 text-slate-500" title={document.contentSha256}>SHA-256 · {document.contentSha256}</p>
          </section>

          <section className="rounded-[22px] border border-slate-800 bg-[#061326] p-5 text-white">
            <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-blue-200/75">Trading Truth Layer</p>
            <p className="mt-2 text-sm leading-6 text-slate-300">Questions about the Platform or this published document can be directed to the TTL support contact.</p>
            <a href="mailto:support@tradingtruthlayer.com" className="mt-4 inline-flex text-sm font-semibold text-white underline decoration-blue-400 underline-offset-4 transition hover:text-blue-200">Contact support</a>
          </section>
        </aside>
      </div>

      <footer className="mt-9 flex flex-wrap items-center justify-between gap-4 border-t border-slate-200 pt-6">
        <p className="text-xs text-slate-500">Trading Truth Layer · Public document</p>
        <Link href="/" className="inline-flex items-center rounded-full border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700 transition hover:border-blue-400 hover:text-blue-700">Return to home</Link>
      </footer>
    </main>
  );
}
