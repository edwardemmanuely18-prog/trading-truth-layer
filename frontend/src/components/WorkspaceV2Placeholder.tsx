import Link from "next/link";
import Navbar from "./Navbar";

type WorkspaceV2PlaceholderLink = {
  href: string;
  label: string;
  description: string;
};

type WorkspaceV2PlaceholderProps = {
  domainLabel: string;
  title: string;
  summary: string;
  responsibility: string;
  statusLabel: string;
  statusDescription: string;
  upstreamDomains: string[];
  plannedResponsibilities?: string[];
  relatedLinks?: WorkspaceV2PlaceholderLink[];
};

export default function WorkspaceV2Placeholder({
  domainLabel,
  title,
  summary,
  responsibility,
  statusLabel,
  statusDescription,
  upstreamDomains,
  plannedResponsibilities = [],
  relatedLinks = [],
}: WorkspaceV2PlaceholderProps) {
  return (
    <>
      <Navbar />
      <main className="mx-auto w-full max-w-[1500px] px-4 py-7 sm:px-6 lg:px-8">
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <span className="rounded-md border border-blue-200 bg-blue-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.16em] text-blue-800">
                TTL Institutional Platform
              </span>
              <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                {domainLabel}
              </span>
            </div>
            <span className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-[10px] font-bold uppercase tracking-[0.12em] text-amber-800">
              Implementation pending
            </span>
          </div>
  
          <div className="mt-6 max-w-4xl">
            <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">
              Domain capability roadmap
            </p>
            <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
              {title}
            </h1>
            <p className="mt-3 max-w-3xl text-sm leading-7 text-slate-600">
              {summary}
            </p>
          </div>
  
          <div className="mt-7 grid gap-4 lg:grid-cols-[minmax(0,1.25fr)_minmax(280px,0.75fr)]">
            <section className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
              <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-slate-700">
                Institutional responsibility
              </h2>
              <p className="mt-3 text-sm leading-7 text-slate-700">
                {responsibility}
              </p>
              {plannedResponsibilities.length > 0 ? (
                <>
                  <h3 className="mt-5 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">
                    Planned scope
                  </h3>
                  <ul className="mt-2 space-y-2">
                    {plannedResponsibilities.map((item) => (
                      <li key={item} className="flex gap-2 text-sm leading-6 text-slate-600">
                        <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-slate-400" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </>
              ) : null}
            </section>
  
            <aside className="rounded-xl border border-amber-200 bg-amber-50/70 p-5">
              <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-amber-900">
                Implementation status
              </h2>
              <p className="mt-3 text-sm font-semibold text-slate-900">{statusLabel}</p>
              <p className="mt-2 text-sm leading-6 text-slate-700">
                {statusDescription}
              </p>
              <div className="mt-5 border-t border-amber-200 pt-4">
                <h3 className="text-[10px] font-bold uppercase tracking-[0.14em] text-amber-900">
                  Canonical upstream domains
                </h3>
                <ul className="mt-2 space-y-1.5">
                  {upstreamDomains.map((item) => (
                    <li key={item} className="text-xs leading-5 text-slate-700">
                      {item}
                    </li>
                  ))}
                </ul>
              </div>
            </aside>
          </div>
  
          {relatedLinks.length > 0 ? (
            <section className="mt-6">
              <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-slate-600">
                {domainLabel} navigation
              </h2>
              <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {relatedLinks.map((item) => (
                  <Link
                    key={item.href}
                    href={item.href}
                    className="rounded-xl border border-slate-200 bg-white p-4 transition hover:border-slate-300 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                  >
                    <span className="block text-sm font-semibold text-slate-900">
                      {item.label}
                    </span>
                    <span className="mt-1 block text-xs leading-5 text-slate-500">
                      {item.description}
                    </span>
                    <span className="mt-3 block text-[10px] font-bold uppercase tracking-[0.12em] text-blue-800">
                      Module roadmap
                    </span>
                  </Link>
                ))}
              </div>
            </section>
          ) : null}
  
          <div className="mt-7 rounded-lg border border-slate-200 bg-white px-4 py-3">
            <p className="text-xs leading-5 text-slate-500">
              This is an implementation placeholder. It does not create, modify, verify, publish or expose institutional records. No operational data, metrics or actions are represented as available.
            </p>
          </div>
        </section>
      </main>
    </>
  );
}
