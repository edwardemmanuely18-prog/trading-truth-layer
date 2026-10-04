import "./globals.css";
import type { Metadata } from "next";
import Link from "next/link";
import { AuthProvider } from "../components/AuthProvider";
import PaddleLoader from "../components/PaddleLoader";

export const metadata: Metadata = {
  metadataBase: new URL("https://www.tradingtruthlayer.com"),
  alternates: {
    canonical: "https://www.tradingtruthlayer.com",
  },
  title: {
    default: "Trading Truth Layer",
    template: "%s | Trading Truth Layer",
  },
  description:
    "Institutional Trading Trust Infrastructure for verification, investigations, governance, due diligence, capital allocation readiness, public trust systems, and independently verifiable trading performance.",
  icons: {
    icon: "/favicon.ico",
    shortcut: "/favicon.ico",
    apple: "/icon.png",
  },
  openGraph: {
    title: "Trading Truth Layer",
    description:
      "Institutional Trading Trust Infrastructure for verification, investigations, governance, due diligence, capital allocation readiness, public trust systems, and independently verifiable trading performance.",
    url: "https://www.tradingtruthlayer.com",
    siteName: "Trading Truth Layer",
    images: [{ url: "/logo.png", width: 1200, height: 630, alt: "Trading Truth Layer Logo" }],
    locale: "en_US",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Trading Truth Layer",
    description:
      "Institutional Trading Trust Infrastructure for verification, investigations, governance, due diligence, capital allocation readiness, public trust systems, and independently verifiable trading performance.",
    images: ["/logo.png"],
  },
};

const platformLinks = [
  ["Workspace", "/"],
  ["Guidebooks", "/guidebooks"],
  ["Pricing", "/pricing"],
] as const;

const legalLinks = [
  ["Terms", "/terms"],
  ["Privacy", "/privacy"],
  ["Refund", "/refund"],
  ["Risk Disclosure", "/risk"],
] as const;

const systemLinks = [
  "Evidence Registry",
  "Claim Operations",
  "Verification",
  "Investigation",
  "Public Trust",
] as const;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify({
              "@context": "https://schema.org",
              "@type": "Organization",
              name: "Trading Truth Layer",
              url: "https://www.tradingtruthlayer.com",
              logo: "https://www.tradingtruthlayer.com/logo.png",
              description:
                "Institutional Trading Trust Infrastructure providing verification, governance, due diligence, allocator reports, investigation systems and independently verifiable trading performance.",
              email: "support@tradingtruthlayer.com",
            }),
          }}
        />
      </head>
      <body
        className="m-0 bg-slate-50 text-slate-950 antialiased selection:bg-slate-900 selection:text-white"
        style={{
          fontFamily:
            "Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, sans-serif",
        }}
      >
        <AuthProvider>
          <PaddleLoader />
          <div className="flex min-h-screen flex-col">
            <div className="min-h-0 flex-1">{children}</div>

            <footer className="relative overflow-hidden border-t border-slate-800 bg-[#020617] text-white">
              <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-slate-600 to-transparent" />
              <div className="mx-auto max-w-[1480px] px-6 py-14 sm:px-8 lg:px-10">
                <div className="grid gap-10 lg:grid-cols-[1.55fr_1fr_0.9fr_1.1fr]">
                  <div className="min-w-0">
                    <div className="flex items-center gap-3">
                      <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-slate-700 bg-slate-900 text-[11px] font-bold tracking-[0.22em] text-slate-100">TTL</div>
                      <div>
                        <div className="text-sm font-semibold tracking-[-0.01em]">Trading Truth Layer</div>
                        <div className="mt-1 text-[9px] font-semibold uppercase tracking-[0.24em] text-slate-500">Institutional trust infrastructure</div>
                      </div>
                    </div>
                    <p className="mt-5 max-w-xl text-sm leading-7 text-slate-400">
                      Infrastructure for verification, evidence intelligence, investigations, governance, due diligence, allocator readiness, public trust systems, and independently verifiable trading records.
                    </p>
                    <div className="mt-6 flex flex-wrap items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                      <span className="rounded-md border border-slate-800 bg-slate-900/70 px-2.5 py-1.5">Evidence first</span>
                      <span className="rounded-md border border-slate-800 bg-slate-900/70 px-2.5 py-1.5">Canonical state</span>
                      <span className="rounded-md border border-slate-800 bg-slate-900/70 px-2.5 py-1.5">Governed lifecycle</span>
                    </div>
                  </div>

                  <div>
                    <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-600">Platform systems</div>
                    <div className="mt-4 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-1">
                      {systemLinks.map((label) => (
                        <div key={label} className="flex items-center gap-2 text-sm text-slate-300">
                          <span className="h-1.5 w-1.5 rounded-full bg-slate-600" aria-hidden="true" />
                          {label}
                        </div>
                      ))}
                    </div>
                  </div>

                  <div>
                    <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-600">Platform & legal</div>
                    <div className="mt-4 space-y-2.5">
                      {platformLinks.map(([label, href]) => (
                        <Link key={href} href={href} className="block text-sm text-slate-300 transition hover:text-white">{label}</Link>
                      ))}
                      <div className="my-3 h-px bg-slate-800" />
                      {legalLinks.map(([label, href]) => (
                        <Link key={href} href={href} className="block text-sm text-slate-300 transition hover:text-white">{label}</Link>
                      ))}
                    </div>
                  </div>

                  <div>
                    <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-600">Operating posture</div>
                    <div className="mt-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
                      <div className="flex items-center gap-2 text-sm font-semibold">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
                        Infrastructure software
                      </div>
                      <p className="mt-2 text-xs leading-5 text-slate-400">
                        TTL does not provide brokerage, investment advisory, portfolio management, custody, financial advice, or trade execution services.
                      </p>
                    </div>
                    <div className="mt-4 text-xs text-slate-500">support@tradingtruthlayer.com</div>
                  </div>
                </div>

                <div className="mt-10 flex flex-col gap-3 border-t border-slate-800 pt-5 text-xs text-slate-500 sm:flex-row sm:items-center sm:justify-between">
                  <span>© 2026 Trading Truth Layer. All rights reserved.</span>
                  <span className="font-medium tracking-[0.08em] text-slate-600">INSTITUTIONAL TRUST INFRASTRUCTURE</span>
                </div>
              </div>
            </footer>
          </div>
        </AuthProvider>
      </body>
    </html>
  );
}
