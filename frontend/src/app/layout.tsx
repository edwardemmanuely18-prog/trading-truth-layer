import "./globals.css";
import type { Metadata } from "next";
import Link from "next/link";
import { AuthProvider } from "../components/AuthProvider";
import PaddleLoader from "../components/PaddleLoader";

const SITE_URL = "https://www.tradingtruthlayer.com";
const SITE_DESCRIPTION =
  "Trading Truth Layer is institutional evidence, verification and trust infrastructure connecting supported institutional information to governed evidence, claims, market context, institutional intelligence, investigations and authorized external verification.";

type SocialKind = "linkedin" | "youtube" | "x" | "instagram";

type SocialLink = Readonly<{
  name: string;
  href: string;
  kind: SocialKind;
}>;

// All four official TTL destinations are configured. Keep href required so
// each rendered social mark is always a real, working external link.
const socialLinks: readonly SocialLink[] = [
  {
    name: "LinkedIn",
    href: "https://www.linkedin.com/company/trading-truth-layer/posts/?viewAsMember=true",
    kind: "linkedin",
  },
  {
    name: "YouTube",
    href: "https://www.youtube.com/channel/UCMKf_A0Sy2sMqOib1498iFQ",
    kind: "youtube",
  },
  {
    name: "X",
    href: "https://x.com/TTLTrustLayer",
    kind: "x",
  },
  {
    name: "Instagram",
    href: "https://www.instagram.com/tradingtruthlayer/",
    kind: "instagram",
  },
] as const;

const platformLinks = [
  ["How It Works", "/how-it-works"],
  ["Guidebooks", "/guidebooks"],
  ["Pricing", "/pricing"],
  ["Public Verification", "/leaderboard"],
  ["Workspace Sign In", "/login"],
] as const;

const legalLinks = [
  ["Terms", "/terms"],
  ["Privacy", "/privacy"],
  ["Refund", "/refund"],
  ["Risk Disclosure", "/risk"],
] as const;

const systemLinks = [
  "Dashboard",
  "Evidence Acquisition",
  "Evidence Registry",
  "Claim Operations",
  "Market Environment",
  "Trust Intelligence",
  "Investigation Centre",
  "Public Trust Layer",
  "Administration",
] as const;

function SocialMark({ kind }: { kind: SocialKind }) {
  const common = {
    viewBox: "0 0 24 24",
    className: "h-4 w-4",
    fill: "currentColor",
    "aria-hidden": true as const,
  };

  switch (kind) {
    case "linkedin":
      return <svg {...common}><path d="M19 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2ZM8.3 18H5.7V9.6h2.6V18ZM7 8.5a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3ZM18.3 18h-2.6v-4.1c0-1 0-2.2-1.4-2.2s-1.6 1.1-1.6 2.1V18h-2.6V9.6h2.5v1.1h.1c.4-.7 1.2-1.3 2.5-1.3 2.7 0 3.2 1.8 3.2 4V18Z"/></svg>;
    case "youtube":
      return <svg {...common}><path d="M23.2 7a3 3 0 0 0-2.1-2.1C19.3 4.4 12 4.4 12 4.4s-7.3 0-9.1.5A3 3 0 0 0 .8 7 31 31 0 0 0 .3 12a31 31 0 0 0 .5 5 3 3 0 0 0 2.1 2.1c1.8.5 9.1.5 9.1.5s7.3 0 9.1-.5a3 3 0 0 0 2.1-2.1 31 31 0 0 0 .5-5 31 31 0 0 0-.5-5ZM9.6 15.3V8.7l6.1 3.3-6.1 3.3Z"/></svg>;
    case "x":
      return <svg {...common}><path d="M18.9 2H22l-6.8 7.8L23.2 22h-6.3L12 14.9 5.8 22H2.6l7.3-8.4L1.8 2h6.5l4.5 6.7L18.9 2Zm-1.1 18h1.7L7.3 3.9H5.5L17.8 20Z"/></svg>;
    case "instagram":
      return <svg {...common}><path d="M7.2 2h9.6A5.2 5.2 0 0 1 22 7.2v9.6a5.2 5.2 0 0 1-5.2 5.2H7.2A5.2 5.2 0 0 1 2 16.8V7.2A5.2 5.2 0 0 1 7.2 2Zm0 2A3.2 3.2 0 0 0 4 7.2v9.6A3.2 3.2 0 0 0 7.2 20h9.6a3.2 3.2 0 0 0 3.2-3.2V7.2A3.2 3.2 0 0 0 16.8 4H7.2ZM12 7a5 5 0 1 1 0 10 5 5 0 0 1 0-10Zm0 2a3 3 0 1 0 0 6 3 3 0 0 0 0-6Zm5.3-3.3a1.2 1.2 0 1 1 0 2.4 1.2 1.2 0 0 1 0-2.4Z"/></svg>;
  }
}

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  alternates: {
    canonical: SITE_URL,
  },
  title: {
    default: "Trading Truth Layer | Institutional Evidence, Verification & Trust Infrastructure",
    template: "%s | Trading Truth Layer",
  },
  description: SITE_DESCRIPTION,
  keywords: [
    "institutional evidence",
    "trading verification",
    "investment due diligence",
    "evidence provenance",
    "institutional investigation",
    "trading performance records",
    "financial data infrastructure",
  ],
  icons: {
    icon: "/favicon.ico",
    shortcut: "/favicon.ico",
    apple: "/icon.png",
  },
  openGraph: {
    title: "Trading Truth Layer | Institutional Evidence, Verification & Trust Infrastructure",
    description: SITE_DESCRIPTION,
    url: SITE_URL,
    siteName: "Trading Truth Layer",
    images: [{ url: "/logo.png", width: 1200, height: 630, alt: "Trading Truth Layer" }],
    locale: "en_US",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Trading Truth Layer | Institutional Evidence, Verification & Trust Infrastructure",
    description: SITE_DESCRIPTION,
    images: ["/logo.png"],
  },
};

const organizationJsonLd = {
  "@context": "https://schema.org",
  "@type": "Organization",
  name: "Trading Truth Layer",
  url: SITE_URL,
  logo: `${SITE_URL}/logo.png`,
  description: SITE_DESCRIPTION,
  email: "support@tradingtruthlayer.com",
  sameAs: socialLinks.filter((item) => item.href.length > 0).map((item) => item.href),
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(organizationJsonLd) }}
        />
      </head>
      <body
        className="m-0 bg-white text-slate-950 antialiased selection:bg-blue-700 selection:text-white"
        style={{
          fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, sans-serif",
        }}
      >
        <AuthProvider>
          <PaddleLoader />
          <div className="flex min-h-screen flex-col">
            <div className="min-h-0 flex-1">{children}</div>

            <footer className="relative overflow-hidden border-t border-slate-800 bg-[#020817] text-white">
              <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-blue-500/70 to-transparent" />
              <div className="mx-auto max-w-[1440px] px-5 py-14 sm:px-8 lg:px-10">
                <div className="grid gap-10 lg:grid-cols-[1.45fr_1fr_0.9fr_1.1fr]">
                  <div className="min-w-0">
                    <Link href="/" className="flex items-center gap-3" aria-label="Trading Truth Layer home">
                      <span className="flex h-11 w-11 items-center justify-center rounded-xl border border-blue-400/30 bg-slate-900 text-[11px] font-extrabold tracking-[0.18em] text-white">TTL</span>
                      <span>
                        <span className="block text-sm font-semibold tracking-tight">Trading Truth Layer</span>
                        <span className="mt-1 block text-[9px] font-semibold uppercase tracking-[0.2em] text-blue-300/70">Institutional evidence · verification · trust</span>
                      </span>
                    </Link>
                    <p className="mt-5 max-w-md text-sm leading-7 text-slate-400">
                      Infrastructure connecting institutional information to governed evidence, claims, market context, intelligence, investigation and authorized external trust.
                    </p>
                    <div className="mt-6 flex flex-wrap gap-2 text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">
                      {["Evidence first", "Canonical ownership", "Governed lifecycle"].map((label) => (
                        <span key={label} className="rounded-md border border-slate-700 bg-slate-900/70 px-2.5 py-1.5">{label}</span>
                      ))}
                    </div>
                    <div className="mt-7">
                      <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Connect with TTL</div>
                      <div className="mt-3 flex items-center gap-2.5">
                        {socialLinks.map((social) => (
                          <a
                            key={social.name}
                            href={social.href}
                            target="_blank"
                            rel="noopener noreferrer"
                            aria-label={`Trading Truth Layer on ${social.name} (opens in a new tab)`}
                            title={social.name}
                            className="flex h-10 w-10 items-center justify-center rounded-xl border border-slate-700 bg-slate-900 text-slate-300 transition hover:border-blue-400/60 hover:bg-blue-500/15 hover:text-white"
                          >
                            <SocialMark kind={social.kind} />
                          </a>
                        ))}
                      </div>
                      <p className="mt-2 text-[10px] leading-5 text-slate-500">LinkedIn · YouTube · X · Instagram</p>
                    </div>
                  </div>

                  <div>
                    <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Platform architecture</div>
                    <div className="mt-4 grid gap-2.5">
                      {systemLinks.map((label) => (
                        <div key={label} className="flex items-center gap-2 text-sm text-slate-300">
                          <span className="h-1.5 w-1.5 rounded-full bg-blue-400/70" aria-hidden="true" />
                          {label}
                        </div>
                      ))}
                    </div>
                  </div>

                  <div>
                    <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Explore</div>
                    <div className="mt-4 space-y-3">
                      {platformLinks.map(([label, href]) => (
                        <Link key={href} href={href} className="block text-sm text-slate-300 transition hover:text-white">{label}</Link>
                      ))}
                      <div className="my-4 h-px bg-slate-800" />
                      <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Legal</div>
                      {legalLinks.map(([label, href]) => (
                        <Link key={href} href={href} className="block text-sm text-slate-300 transition hover:text-white">{label}</Link>
                      ))}
                    </div>
                  </div>

                  <div>
                    <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Operating posture</div>
                    <div className="mt-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
                      <div className="flex items-center gap-2 text-sm font-semibold text-white">
                        <span className="h-1.5 w-1.5 rounded-full bg-blue-400" aria-hidden="true" />
                        Infrastructure software
                      </div>
                      <p className="mt-2 text-xs leading-6 text-slate-400">
                        TTL does not provide brokerage, custody, investment advisory, portfolio management, financial advice or trade execution services.
                      </p>
                    </div>
                    <a href="mailto:support@tradingtruthlayer.com" className="mt-4 inline-block text-xs text-slate-400 transition hover:text-white">support@tradingtruthlayer.com</a>
                  </div>
                </div>

                <div className="mt-11 flex flex-col gap-3 border-t border-slate-800 pt-5 text-xs text-slate-500 sm:flex-row sm:items-center sm:justify-between">
                  <span>© {new Date().getFullYear()} Trading Truth Layer. All rights reserved.</span>
                  <span className="font-semibold tracking-[0.12em] text-slate-600">INSTITUTIONAL EVIDENCE · VERIFICATION · TRUST</span>
                </div>
              </div>
            </footer>
          </div>
        </AuthProvider>
      </body>
    </html>
  );
}
