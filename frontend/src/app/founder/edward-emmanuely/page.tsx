import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";

const SITE_URL = "https://www.tradingtruthlayer.com";
const PROFILE_PATH = "/founder/edward-emmanuely";
const PROFILE_URL = `${SITE_URL}${PROFILE_PATH}`;
const PORTRAIT_URL = `${SITE_URL}/images/edward-emmanuely.webp`;
const LINKEDIN_URL = "https://www.linkedin.com/in/edward-emmanuely/";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: "Edward Emmanuely | Founder of Trading Truth Layer",
  description:
    "Meet Edward Emmanuely, founder of Trading Truth Layer, developing institutional evidence and verification infrastructure for capital markets.",
  alternates: {
    canonical: PROFILE_URL,
  },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      "max-image-preview": "large",
    },
  },
  openGraph: {
    type: "profile",
    url: PROFILE_URL,
    siteName: "Trading Truth Layer",
    title: "Edward Emmanuely | Founder of Trading Truth Layer",
    description:
      "Technology entrepreneur and founder of Trading Truth Layer, an initiative developing institutional evidence and verification infrastructure for capital markets.",
    images: [
      {
        url: PORTRAIT_URL,
        width: 640,
        height: 640,
        alt: "Edward Emmanuely, founder of Trading Truth Layer",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "Edward Emmanuely | Founder of Trading Truth Layer",
    description:
      "Technology entrepreneur and founder of Trading Truth Layer.",
    images: [PORTRAIT_URL],
  },
};

const identityGraph = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "WebSite",
      "@id": `${SITE_URL}/#website`,
      url: `${SITE_URL}/`,
      name: "Trading Truth Layer",
      publisher: { "@id": `${SITE_URL}/#organization` },
    },
    {
      "@type": "Organization",
      "@id": `${SITE_URL}/#organization`,
      name: "Trading Truth Layer",
      url: `${SITE_URL}/`,
      description:
        "An institutional evidence and verification infrastructure initiative for capital markets, designed to connect institutional information with governed claims, traceable evidence and claim-specific verification.",
      founder: { "@id": `${PROFILE_URL}#person` },
    },
    {
      "@type": "ProfilePage",
      "@id": `${PROFILE_URL}#webpage`,
      url: PROFILE_URL,
      name: "Edward Emmanuely | Founder of Trading Truth Layer",
      isPartOf: { "@id": `${SITE_URL}/#website` },
      mainEntity: { "@id": `${PROFILE_URL}#person` },
    },
    {
      "@type": "Person",
      "@id": `${PROFILE_URL}#person`,
      name: "Edward Emmanuely",
      url: PROFILE_URL,
      image: PORTRAIT_URL,
      jobTitle: "Founder",
      description:
        "Edward Emmanuely is a technology entrepreneur and founder of Trading Truth Layer. His work focuses on developing institutional evidence and verification infrastructure for capital markets.",
      sameAs: [LINKEDIN_URL],
      worksFor: { "@id": `${SITE_URL}/#organization` },
    },
  ],
};

const milestones = [
  {
    date: "February 2026",
    title: "Trading Truth Layer founded",
    description:
      "TTL began as a trading-verification initiative focused on connecting trading records to claims that could be examined against supporting evidence.",
  },
  {
    date: "Product evolution",
    title: "A broader institutional infrastructure direction",
    description:
      "The product direction expanded toward institutional evidence acquisition, evidence governance, claim operations, claim-specific verification, market context, trust intelligence, investigation and controlled external disclosure.",
  },
];

const focusAreas = [
  {
    number: "01",
    title: "Institutional evidence infrastructure",
    description:
      "Connecting information from supported sources while preserving source context, provenance and record relationships.",
  },
  {
    number: "02",
    title: "Claims and verification",
    description:
      "Defining what is being represented, preserving claim scope and connecting the representation to its applicable evidence and verification process.",
  },
  {
    number: "03",
    title: "Financial technology and systems development",
    description:
      "Building software and operating workflows for complex information, controls and institutional use cases.",
  },
  {
    number: "04",
    title: "Institutional examination and transparency",
    description:
      "Supporting structured examination of evidence, limitations, historical context and unresolved questions.",
  },
];

function ArrowIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 20 20"
      className="h-4 w-4"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M3.5 10h12M10 4.5 15.5 10 10 15.5" />
    </svg>
  );
}

export default function EdwardEmmanuelyFounderPage() {
  const safeJsonLd = JSON.stringify(identityGraph).replace(/</g, "\\u003c");

  return (
    <main className="min-h-screen overflow-hidden bg-white text-slate-950">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: safeJsonLd }}
      />

      <header className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/95 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-5 py-3.5 sm:px-8">
          <Link
            href="/"
            className="flex min-w-0 items-center gap-3"
            aria-label="Trading Truth Layer home"
          >
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#020817] text-[11px] font-extrabold tracking-[0.18em] text-white ring-1 ring-blue-500/30">
              TTL
            </span>
            <span className="min-w-0">
              <span className="block text-sm font-bold tracking-tight text-slate-950">
                Trading Truth Layer
              </span>
              <span className="mt-0.5 block text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">
                Institutional evidence · verification · trust
              </span>
            </span>
          </Link>

          <nav aria-label="Primary navigation" className="hidden items-center gap-6 md:flex">
            <Link href="/" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">
              Home
            </Link>
            <Link href="/how-it-works" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">
              How It Works
            </Link>
            <Link href="/guidebooks" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">
              Guidebooks
            </Link>
            <Link href="/pricing" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">
              Pricing
            </Link>
          </nav>

          <Link
            href={LINKEDIN_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex shrink-0 items-center gap-2 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-800 transition hover:border-blue-300 hover:bg-blue-50 sm:px-4 sm:text-sm"
          >
            LinkedIn <ArrowIcon />
          </Link>
        </div>
        <div className="border-t border-slate-100 md:hidden">
          <nav aria-label="Mobile navigation" className="mx-auto flex max-w-7xl gap-5 overflow-x-auto px-5 py-2.5 text-xs font-medium text-slate-600 sm:px-8">
            <Link href="/" className="whitespace-nowrap hover:text-blue-700">Home</Link>
            <Link href="/how-it-works" className="whitespace-nowrap hover:text-blue-700">How It Works</Link>
            <Link href="/guidebooks" className="whitespace-nowrap hover:text-blue-700">Guidebooks</Link>
            <Link href="/pricing" className="whitespace-nowrap hover:text-blue-700">Pricing</Link>
          </nav>
        </div>
      </header>

      <section className="relative isolate border-b border-slate-200 bg-[#F8FAFD]">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 -z-10 bg-[radial-gradient(circle_at_78%_14%,rgba(59,130,246,0.14),transparent_30%),radial-gradient(circle_at_8%_88%,rgba(14,165,233,0.08),transparent_27%)]"
        />
        <div className="mx-auto grid max-w-7xl gap-12 px-5 py-14 sm:px-8 sm:py-20 lg:grid-cols-[1.1fr_0.9fr] lg:items-center lg:py-24">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full border border-blue-100 bg-white px-3.5 py-2 text-[9px] font-bold uppercase tracking-[0.2em] text-blue-800 shadow-sm">
              <span className="h-1.5 w-1.5 rounded-full bg-blue-600" aria-hidden="true" />
              Founder profile
            </div>
            <h1 className="mt-7 text-4xl font-semibold leading-[1.06] tracking-[-0.055em] text-[#071126] sm:text-5xl lg:text-6xl">
              Edward Emmanuely
            </h1>
            <p className="mt-4 text-lg font-semibold tracking-tight text-blue-800 sm:text-xl">
              Founder of Trading Truth Layer
            </p>
            <p className="mt-6 max-w-2xl text-base leading-8 text-slate-600 sm:text-lg">
              Technology entrepreneur developing institutional evidence and
              verification infrastructure for capital markets.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link
                href="/"
                className="inline-flex items-center gap-2 rounded-xl bg-[#06132D] px-5 py-3.5 text-sm font-semibold text-white shadow-lg shadow-blue-950/10 transition hover:-translate-y-0.5 hover:bg-blue-800"
              >
                Explore Trading Truth Layer <ArrowIcon />
              </Link>
              <Link
                href="/how-it-works"
                className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3.5 text-sm font-semibold text-slate-800 transition hover:border-blue-300 hover:bg-blue-50"
              >
                How It Works
              </Link>
            </div>
            <div className="mt-10 grid max-w-xl grid-cols-2 gap-4 border-t border-slate-200 pt-6 sm:grid-cols-3">
              <div>
                <div className="text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">Role</div>
                <div className="mt-2 text-sm font-semibold text-slate-900">Founder</div>
              </div>
              <div>
                <div className="text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">Founded</div>
                <div className="mt-2 text-sm font-semibold text-slate-900">February 2026</div>
              </div>
              <div className="col-span-2 sm:col-span-1">
                <div className="text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">Based in</div>
                <div className="mt-2 text-sm font-semibold text-slate-900">Dar es Salaam, Tanzania</div>
              </div>
            </div>
          </div>

          <div className="mx-auto w-full max-w-md">
            <div className="relative overflow-hidden rounded-[2rem] border border-slate-200 bg-white p-3 shadow-[0_30px_80px_rgba(15,23,42,0.14)]">
              <Image
                src="/images/edward-emmanuely.webp"
                alt="Edward Emmanuely, founder of Trading Truth Layer"
                width={640}
                height={640}
                priority
                sizes="(max-width: 1024px) 80vw, 400px"
                className="aspect-square w-full rounded-[1.45rem] object-cover"
              />
              <div className="absolute inset-x-3 bottom-3 rounded-b-[1.4rem] bg-gradient-to-t from-slate-950/85 via-slate-950/30 to-transparent px-6 pb-6 pt-16 text-white">
                <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-blue-200">
                  Founder
                </div>
                <div className="mt-1 text-xl font-semibold">Edward Emmanuely</div>
                <div className="mt-1 text-xs text-slate-200">Trading Truth Layer</div>
              </div>
            </div>
            <p className="mt-3 text-center text-[10px] leading-5 text-slate-400">
              Official professional portrait
            </p>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-5 py-16 sm:px-8 sm:py-20">
        <div className="grid gap-10 lg:grid-cols-[0.72fr_1.28fr] lg:gap-16">
          <div>
            <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-700">Professional profile</p>
            <h2 className="mt-3 text-3xl font-semibold tracking-[-0.04em] text-slate-950">Building infrastructure for evidence-led institutional examination.</h2>
          </div>
          <div className="space-y-5 text-sm leading-8 text-slate-600 sm:text-base">
            <p>
              Edward Emmanuely is a technology entrepreneur and the founder of
              Trading Truth Layer (TTL), an initiative developing institutional
              evidence and verification infrastructure for capital markets.
            </p>
            <p>
              Founded in February 2026, Trading Truth Layer initially began as
              a trading-verification initiative and subsequently evolved into
              a broader institutional infrastructure direction.
            </p>
            <p>
              Edward leads TTL&apos;s product direction and development, focusing
              on the challenges institutions face when working with fragmented
              financial information, reconstructing historical records,
              examining investment-related claims and establishing the
              evidence supporting institutional representations.
            </p>
            <p>
              His work brings together product development, systems thinking
              and research into evidence provenance, claim scope, verification
              workflows and institutional examination. His approach emphasizes
              traceability, reproducibility, clear ownership boundaries and
              explicit limitations.
            </p>
            <p>
              Through Trading Truth Layer, his objective is to contribute to
              infrastructure that helps institutions establish what happened,
              examine the evidence supporting financial claims and understand
              what can reasonably be relied upon.
            </p>
          </div>
        </div>
      </section>

      <section className="border-y border-slate-200 bg-slate-50">
        <div className="mx-auto max-w-7xl px-5 py-16 sm:px-8 sm:py-20">
          <div className="max-w-3xl">
            <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-700">Founder journey</p>
            <h2 className="mt-3 text-3xl font-semibold tracking-[-0.04em] text-slate-950 sm:text-4xl">The development of Trading Truth Layer</h2>
            <p className="mt-4 text-sm leading-7 text-slate-600 sm:text-base">
              The public milestones below describe the evolution of the TTL
              initiative, not the incorporation history of a legal entity.
            </p>
          </div>
          <div className="mt-9 grid gap-4 md:grid-cols-2">
            {milestones.map((milestone, index) => (
              <article key={milestone.title} className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                <div className="flex items-center justify-between gap-3">
                  <span className="text-[10px] font-bold uppercase tracking-[0.17em] text-blue-700">{milestone.date}</span>
                  <span className="font-mono text-xs text-slate-400">0{index + 1}</span>
                </div>
                <h3 className="mt-4 text-lg font-semibold text-slate-950">{milestone.title}</h3>
                <p className="mt-3 text-sm leading-7 text-slate-600">{milestone.description}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-5 py-16 sm:px-8 sm:py-20">
        <div className="max-w-3xl">
          <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-700">Professional focus</p>
          <h2 className="mt-3 text-3xl font-semibold tracking-[-0.04em] text-slate-950 sm:text-4xl">Areas of work and interest</h2>
        </div>
        <div className="mt-9 grid gap-4 sm:grid-cols-2">
          {focusAreas.map((area) => (
            <article key={area.number} className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm transition hover:border-blue-200 hover:shadow-md">
              <div className="font-mono text-xs font-semibold text-blue-700">{area.number}</div>
              <h3 className="mt-4 text-lg font-semibold text-slate-950">{area.title}</h3>
              <p className="mt-3 text-sm leading-7 text-slate-600">{area.description}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="bg-[#030A1C] text-white">
        <div className="mx-auto max-w-7xl px-5 py-16 sm:px-8 sm:py-20">
          <div className="grid gap-10 lg:grid-cols-[0.82fr_1.18fr] lg:items-start">
            <div>
              <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-300">Long-term vision</p>
              <h2 className="mt-3 text-3xl font-semibold tracking-[-0.04em] sm:text-4xl">A shared evidence language across capital markets.</h2>
            </div>
            <div className="space-y-5 text-sm leading-8 text-slate-300 sm:text-base">
              <p>
                Edward&apos;s long-term ambition is to help establish Trading Truth
                Layer as a widely recognized and relied-upon institutional
                evidence and verification infrastructure across capital markets.
              </p>
              <p>
                The vision extends beyond providing software to individual
                investment firms. It is to develop shared infrastructure through
                which investment managers, allocators, financial institutions,
                service providers and other market participants can connect
                institutional information to governed claims, traceable evidence
                and defined verification outcomes.
              </p>
              <p>
                In this envisioned ecosystem, an investment manager could share
                an authorized TTL profile when engaging with an allocator. The
                receiving institution could examine the manager&apos;s
                representations, supporting evidence, verification scope,
                relevant context and disclosed limitations through a structured
                environment.
              </p>
              <p>
                The broader ambition is to make requesting and sharing a TTL
                profile increasingly familiar in institutional screening, due
                diligence and ongoing investment oversight, supported by
                interoperable evidence standards, governed disclosure and
                independent institutional examination.
              </p>
              <div className="rounded-2xl border border-blue-300/25 bg-blue-300/[0.07] p-6">
                <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-blue-200">The intended future interaction</div>
                <p className="mt-3 text-xl font-semibold tracking-tight text-white sm:text-2xl">
                  “Can you share your TTL profile?”
                </p>
                <p className="mt-2 text-sm leading-7 text-slate-300">
                  A familiar request for a structured, authorized view of an
                  institution&apos;s claims and the evidence available to examine them.
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-5 py-16 sm:px-8 sm:py-20">
        <div className="grid gap-5 md:grid-cols-2">
          <article className="rounded-2xl border border-slate-200 bg-white p-6">
            <h2 className="text-lg font-semibold text-slate-950">About Trading Truth Layer</h2>
            <p className="mt-3 text-sm leading-7 text-slate-600">
              TTL is designed to complement brokers, custodians, fund
              administrators, investment managers and other existing systems.
              It does not replace independent auditing, investment management
              or the professional judgment of authorized decision-makers.
            </p>
            <Link href="/how-it-works" className="mt-5 inline-flex items-center gap-2 text-sm font-semibold text-blue-800 hover:text-blue-600">
              Read How It Works <ArrowIcon />
            </Link>
          </article>
          <article className="rounded-2xl border border-slate-200 bg-white p-6">
            <h2 className="text-lg font-semibold text-slate-950">Professional profile</h2>
            <p className="mt-3 text-sm leading-7 text-slate-600">
              Follow Edward&apos;s professional updates and public discussions
              about Trading Truth Layer, financial technology and institutional
              evidence.
            </p>
            <Link
              href={LINKEDIN_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-5 inline-flex items-center gap-2 text-sm font-semibold text-blue-800 hover:text-blue-600"
            >
              View LinkedIn profile <ArrowIcon />
            </Link>
          </article>
        </div>
      </section>

      <footer className="border-t border-slate-200 bg-slate-50">
        <div className="mx-auto flex max-w-7xl flex-col gap-4 px-5 py-8 text-xs text-slate-500 sm:px-8 md:flex-row md:items-center md:justify-between">
          <p>© {new Date().getFullYear()} Trading Truth Layer. All rights reserved.</p>
          <nav aria-label="Footer navigation" className="flex flex-wrap gap-x-5 gap-y-2">
            <Link href="/" className="hover:text-blue-700">TTL Home</Link>
            <Link href="/how-it-works" className="hover:text-blue-700">How It Works</Link>
            <Link href="/pricing" className="hover:text-blue-700">Pricing</Link>
          </nav>
        </div>
        <p className="mx-auto max-w-7xl px-5 pb-7 text-[10px] leading-5 text-slate-400 sm:px-8">
          Product capabilities depend on the released version, supported
          integrations, customer configuration and applicable authorization.
          A claim-specific verification output is not a blanket endorsement
          or an investment recommendation.
        </p>
      </footer>
    </main>
  );
}
