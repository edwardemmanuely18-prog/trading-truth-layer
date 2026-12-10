import type { Metadata } from "next";
import PricingCatalogue from "@/components/billing/PricingCatalogue";

export const metadata: Metadata = {
  title: "Pricing",
  description: "Review Trading Truth Layer plans for governed evidence operations, claim verification and institutional trust infrastructure.",
  alternates: { canonical: "https://www.tradingtruthlayer.com/pricing" },
  openGraph: {
    type: "website",
    title: "Pricing | Trading Truth Layer",
    description: "Choose the Trading Truth Layer plan that fits your operating model.",
    url: "https://www.tradingtruthlayer.com/pricing",
    siteName: "Trading Truth Layer",
    locale: "en_US",
  },
  twitter: {
    card: "summary",
    title: "Pricing | Trading Truth Layer",
    description: "Choose the Trading Truth Layer plan that fits your operating model.",
  },
};

export default function PricingPage() {
  return (
    <main className="mx-auto w-full max-w-[1320px] px-5 py-10 sm:px-8 sm:py-14 lg:px-10">
      <header className="relative isolate overflow-hidden rounded-[28px] border border-slate-800 bg-[#061326] px-6 py-9 text-white shadow-[0_20px_70px_rgba(2,8,23,0.16)] sm:px-9 sm:py-11 lg:px-12">
        <div aria-hidden="true" className="pointer-events-none absolute -right-24 -top-28 -z-10 h-80 w-80 rounded-full bg-blue-500/15 blur-3xl" />
        <div aria-hidden="true" className="pointer-events-none absolute -bottom-36 left-1/3 -z-10 h-72 w-72 rounded-full bg-cyan-400/10 blur-3xl" />
        <p className="text-[10px] font-bold uppercase tracking-[0.24em] text-blue-200/75">Commercial overview</p>
        <h1 className="mt-5 text-3xl font-semibold tracking-tight text-white sm:text-4xl lg:text-[42px]">Plans and pricing</h1>
        <p className="mt-4 max-w-4xl text-sm leading-7 text-slate-300 sm:text-base sm:leading-8">Trading Truth Layer gives trading professionals and institutions a governed way to organize evidence, verify claims and present trusted operational records. Choose the plan that fits your team and operating scope.</p>
      </header>
      <PricingCatalogue />
    </main>
  );
}
