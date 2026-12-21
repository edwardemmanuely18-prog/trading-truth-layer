import Image from "next/image";
import Link from "next/link";

function navClass(active: boolean) {
  return active
    ? "inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-900 bg-slate-950 px-3.5 py-2 text-xs font-semibold text-white shadow-sm"
    : "inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-950";
}

/**
 * Public-only navigation for the Guidebook Centre.
 *
 * Intentionally independent of AuthProvider, workspace context, notification
 * runtime, workspace entitlements and all internal domain navigation.
 */
export default function GuidebooksPublicNavbar() {
  return (
    <header data-ttl-public-guidebooks-navbar="true" className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex w-full max-w-[1500px] flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6 lg:px-8">
        <Link href="/" className="flex min-w-0 items-center gap-3" aria-label="Trading Truth Layer home">
          <span className="grid h-11 w-[74px] shrink-0 place-items-center">
            <Image
              src="/ttl-brand-mark.png"
              alt="TTL"
              width={74}
              height={42}
              className="h-auto w-[74px] object-contain"
              priority
            />
          </span>
          <span className="min-w-0">
            <span className="block truncate text-[15px] font-bold tracking-tight text-slate-950">Trading Truth Layer</span>
            <span className="mt-0.5 block truncate text-[9px] font-semibold uppercase tracking-[0.22em] text-slate-500">Institutional Trading Trust Infrastructure</span>
          </span>
        </Link>
        <nav aria-label="Public website navigation" className="flex flex-wrap items-center gap-2">
          <Link href="/" className={navClass(false)}>Home</Link>
          <Link href="/how-it-works" className={navClass(false)}>How It Works</Link>
          <Link href="/guidebooks" aria-current="page" className={navClass(true)}>Guidebooks</Link>
        </nav>
        <span className="hidden items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[9px] font-bold uppercase tracking-[0.14em] text-emerald-700 sm:inline-flex">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
          Public knowledge
        </span>
      </div>
    </header>
  );
}
