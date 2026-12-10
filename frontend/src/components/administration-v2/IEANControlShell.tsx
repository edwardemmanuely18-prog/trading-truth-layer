"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

type Props = {
  workspaceId: number;
  title: string;
  subtitle: string;
  children: ReactNode;
};

export default function IEANControlShell({ workspaceId, title, subtitle, children }: Props) {
  const pathname = usePathname();
  const root = `/workspace/${workspaceId}/administration`;
  const tabs = [
    { href: root, label: "Control Center", exact: true },
    { href: `${root}/participants`, label: "Participants", exact: false },
    { href: `${root}/evidence-requests`, label: "Evidence Requests", exact: false },
    { href: `/workspace/${workspaceId}/roles`, label: "Roles & Permissions", exact: true },
  ];

  return (
    <main className="min-h-screen bg-slate-50 text-slate-950">
      <div className="mx-auto w-full max-w-[1540px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <header className="overflow-hidden rounded-[28px] border border-slate-200 bg-white shadow-[0_18px_55px_rgba(15,23,42,0.07)]">
          <div className="relative px-5 py-6 sm:px-7 lg:px-9 lg:py-8">
            <div className="absolute inset-y-0 right-0 w-1/3 bg-gradient-to-l from-slate-100/80 to-transparent" aria-hidden="true" />
            <div className="relative">
              <div className="text-[10px] font-bold uppercase tracking-[0.24em] text-slate-400">Administration · IEAN</div>
              <div className="mt-2 flex flex-wrap items-end justify-between gap-4">
                <div className="max-w-4xl">
                  <h1 className="text-2xl font-semibold tracking-[-0.03em] text-slate-950 sm:text-3xl">{title}</h1>
                  <p className="mt-2 text-sm leading-6 text-slate-500 sm:text-[15px]">{subtitle}</p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 text-right">
                  <div className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Workspace</div>
                  <div className="mt-1 text-sm font-semibold text-slate-900">#{workspaceId}</div>
                </div>
              </div>
            </div>
          </div>
          <nav aria-label="IEAN administration" className="flex min-w-0 gap-1 overflow-x-auto border-t border-slate-200 px-4 py-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden sm:px-6">
            {tabs.map((tab) => {
              const active = tab.exact ? pathname === tab.href : pathname === tab.href || pathname.startsWith(`${tab.href}/`);
              return (
                <Link key={tab.href} href={tab.href} aria-current={active ? "page" : undefined}
                  className={active ? "min-w-max rounded-xl bg-slate-950 px-4 py-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-white" : "min-w-max rounded-xl px-4 py-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500 transition hover:bg-slate-100 hover:text-slate-950"}>
                  {tab.label}
                </Link>
              );
            })}
          </nav>
        </header>
        <div className="mt-6">{children}</div>
      </div>
    </main>
  );
}
