"use client";

import Link from "next/link";
import { useMemo } from "react";
import { useFeedbackStaffWorkspace } from "@/components/feedback-centre/FeedbackStaffWorkspaceShell";
import {
  feedbackCapabilityDescription,
  feedbackCapabilityLabel,
} from "@/lib/feedback-centre-presentation";

const BASE = "/internal/feedback-operations";

export default function FeedbackStaffWorkspaceHome() {
  const { access } = useFeedbackStaffWorkspace();
  const active = useMemo(
    () => access.capabilities.filter((item) => item.active),
    [access],
  );
  const has = (code: string) => active.some((item) => item.code === code);
  const manager = has("feedback.access.manage");

  const modules = [
    {
      href: BASE + "/operations",
      label: "Feedback Operations",
      description: "Receive new customer submissions, triage cases, assign ownership and manage authorized customer workflows.",
      available: has("feedback.triage"),
      status: "Requires feedback.triage",
    },
    {
      href: BASE + "/intelligence",
      label: "Feedback Intelligence",
      description: "Review aggregate reporting, product-area trends, recurring themes and eligible investigation insights.",
      available: has("feedback.analytics.read") || has("feedback.investigate"),
      status: "Requires analytics or investigation access",
    },
    {
      href: BASE + "/access",
      label: "Staff Access",
      description: manager
        ? "Review other staff requests, administer active grants and maintain the access audit trail."
        : "Request capabilities, track approvals and review your own active permissions.",
      available: true,
      status: manager ? "Access manager" : "Available to verified staff",
    },
  ];

  const pendingCount = access.grants.filter((grant) => grant.grant_status === "PENDING").length;

  return (
    <section className="space-y-6">
      <header className="rounded-2xl bg-[#071426] px-6 py-7 text-white shadow-sm sm:px-8">
        <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-sky-200">TTL · Internal governance</div>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">TTL Staff Workspace</h1>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
          One place to receive, investigate and manage customer feedback. Available sections and actions are determined by your independently approved staff capabilities.
        </p>
        <div className="mt-5 flex flex-wrap gap-2">
          <span className="rounded-full border border-white/15 bg-white/10 px-3 py-1.5 text-xs font-semibold text-white">
            {active.length} active capabilities
          </span>
          <span className="rounded-full border border-white/15 bg-white/10 px-3 py-1.5 text-xs font-semibold text-white">
            {pendingCount} pending access requests
          </span>
          {manager ? (
            <span className="rounded-full border border-emerald-300/30 bg-emerald-400/10 px-3 py-1.5 text-xs font-semibold text-emerald-200">
              Independent access manager
            </span>
          ) : null}
        </div>
      </header>

      <section>
        <div className="mb-3">
          <h2 className="text-base font-semibold text-slate-950">Your authorized sections</h2>
          <p className="mt-1 text-xs leading-5 text-slate-500">
            Only sections supported by your active grants are shown. Individual actions remain subject to their own permissions.
          </p>
        </div>
        <div className="grid gap-3 xl:grid-cols-2">
          {modules.filter((module) => module.available).map((module, index) => (
            <Link
              key={module.href}
              href={module.href}
              className="group rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-slate-400 hover:shadow-md"
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400">Section {index + 1}</span>
                  <h3 className="mt-2 text-base font-semibold text-slate-950">{module.label}</h3>
                </div>
                <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[10px] font-semibold text-emerald-800">
                  {module.status}
                </span>
              </div>
              <p className="mt-2 text-sm leading-6 text-slate-600">{module.description}</p>
              <span className="mt-4 inline-flex text-sm font-semibold text-slate-900 group-hover:underline">
                Open section →
              </span>
            </Link>
          ))}
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-950">Active staff capabilities</h2>
            <p className="mt-1 text-xs text-slate-500">Your currently effective platform grants.</p>
          </div>
          <Link href={BASE + "/access"} className="text-xs font-semibold text-slate-700 underline underline-offset-4">
            Manage access
          </Link>
        </div>
        {active.length ? (
          <div className="mt-4 grid gap-2 md:grid-cols-2">
            {active.map((item) => (
              <div key={item.code} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-3">
                <div className="text-sm font-semibold text-slate-900">{feedbackCapabilityLabel(item.code)}</div>
                <p className="mt-1 text-xs leading-5 text-slate-600">{feedbackCapabilityDescription(item.code, item.description)}</p>
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-4 rounded-xl border border-dashed border-slate-300 px-4 py-6 text-center text-sm text-slate-500">
            You do not have active operational capabilities yet. Open Staff Access to submit a request for independent review.
          </p>
        )}
      </section>
    </section>
  );
}
