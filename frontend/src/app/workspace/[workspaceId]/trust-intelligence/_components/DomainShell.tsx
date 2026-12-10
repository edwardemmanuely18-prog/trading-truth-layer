"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { TI_NAVIGATION } from "./config";
import { formatTimestamp, stringValue, tone } from "./data";
import type { TrustIntelligenceSubdomainSlug } from "@/lib/api";

type Props = {
  workspaceId: number;
  current?: "overview" | TrustIntelligenceSubdomainSlug;
  title: string;
  description: string;
  state?: unknown;
  generatedAt?: unknown;
  children: ReactNode;
};

function stateClass(value: unknown): string {
  const t = tone(value);
  if (t === "positive") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (t === "caution") return "border-amber-200 bg-amber-50 text-amber-900";
  if (t === "negative") return "border-rose-200 bg-rose-50 text-rose-800";
  return "border-slate-200 bg-slate-50 text-slate-700";
}

export default function DomainShell({
  workspaceId,
  current,
  title,
  description,
  state,
  generatedAt,
  children,
}: Props) {
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const workspacePreferences = { timezone, locale, dateFormat };
  const base = `/workspace/${workspaceId}/trust-intelligence`;

  return (
    <main className="mx-auto w-full max-w-[1680px] px-4 py-5 sm:px-6 lg:px-8 lg:py-7">
      <div className="overflow-hidden rounded-[30px] border border-slate-200 bg-white shadow-[0_24px_80px_-44px_rgba(15,23,42,0.35)]">
        <header className="border-b border-slate-200 bg-[linear-gradient(135deg,#ffffff_0%,#f8fafc_62%,#eef6ff_100%)] px-5 py-6 sm:px-7 lg:px-10 lg:py-8">
          <div className="flex flex-col gap-6 xl:flex-row xl:items-start xl:justify-between">
            <div className="max-w-5xl">
              <div className="flex flex-wrap items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                <span>Institutional Intelligence</span>
                <span className="text-slate-300">/</span>
                <span>Trust Intelligence</span>
              </div>
              <h1 className="mt-2 text-3xl font-semibold tracking-[-0.035em] text-slate-950 sm:text-4xl">
                {title}
              </h1>
              <p className="mt-3 max-w-4xl text-sm leading-6 text-slate-600 sm:text-[15px]">
                {description}
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              <span className={`rounded-full border px-3 py-1.5 text-xs font-semibold ${stateClass(state)}`}>
                {stringValue(state, "State pending")}
              </span>
              {generatedAt ? (
                <span className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-500">
                  As of {formatTimestamp(generatedAt, workspacePreferences)}
                </span>
              ) : null}
            </div>
          </div>

          <div className="mt-7 overflow-x-auto border-t border-slate-200 pt-4">
            <nav className="flex min-w-max items-center gap-1.5" aria-label="Trust Intelligence navigation">
              <Link
                href={base}
                className={`rounded-xl px-3 py-2 text-xs font-semibold transition-colors ${
                  current === "overview"
                    ? "bg-slate-950 text-white shadow-sm"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-950"
                }`}
              >
                Overview
              </Link>
              {TI_NAVIGATION.map((item) => (
                <Link
                  key={item.slug}
                  href={`${base}/${item.slug}`}
                  className={`rounded-xl px-3 py-2 text-xs font-semibold transition-colors ${
                    current === item.slug
                      ? "bg-slate-950 text-white shadow-sm"
                      : "text-slate-600 hover:bg-slate-100 hover:text-slate-950"
                  }`}
                >
                  {item.shortLabel}
                </Link>
              ))}
            </nav>
          </div>
        </header>

        <section className="px-5 py-6 sm:px-7 lg:px-10 lg:py-9">{children}</section>
      </div>
    </main>
  );
}
