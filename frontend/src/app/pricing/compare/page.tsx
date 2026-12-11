import type { Metadata } from "next";
import Link from "next/link";
import PlanComparison from "@/components/billing/PlanComparison";

export const metadata: Metadata = {
  title: "Compare Plans",
  description: "Compare Trading Truth Layer plan access, services, operational availability and external trust capabilities.",
  alternates: { canonical: "https://www.tradingtruthlayer.com/pricing/compare" },
  openGraph: {
    type: "website",
    title: "Compare Plans | Trading Truth Layer",
    description: "Detailed comparison of Trading Truth Layer plan capabilities and service availability.",
    url: "https://www.tradingtruthlayer.com/pricing/compare",
    siteName: "Trading Truth Layer",
    locale: "en_US",
  },
};

export default function PricingComparisonPage() {
  return (
    <main className="mx-auto w-full max-w-[1320px] space-y-8 px-5 py-10 sm:px-8 sm:py-14 lg:px-10">
      <header className="relative isolate overflow-hidden rounded-[28px] border border-slate-800 bg-[#061326] px-6 py-8 text-white shadow-[0_20px_70px_rgba(2,8,23,0.16)] sm:px-9 sm:py-10 lg:px-12">
        <div aria-hidden="true" className="pointer-events-none absolute -right-24 -top-28 -z-10 h-80 w-80 rounded-full bg-blue-500/15 blur-3xl" />
        <p className="text-[10px] font-bold uppercase tracking-[0.24em] text-blue-200/75">Plan comparison</p>
        <h1 className="mt-4 text-3xl font-semibold tracking-tight text-white sm:text-4xl">Compare plan capabilities</h1>
        <p className="mt-3 max-w-4xl text-sm leading-7 text-slate-300 sm:text-base sm:leading-8">Review domain and page access, service availability, external trust capabilities and claim coverage across Sandbox, Professional, Firm and Institutional plans.</p>
        <Link href="/pricing" className="mt-5 inline-flex rounded-xl border border-white/25 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-white/10">Back to plans and pricing</Link>
      </header>
      <PlanComparison />
    </main>
  );
}
