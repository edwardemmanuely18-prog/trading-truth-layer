import Link from "next/link";
import type { ReactNode } from "react";

type AccountSecurityTab = "sessions" | "passkeys";

type AccountSecurityShellProps = {
  activeTab: AccountSecurityTab;
  title: string;
  description: string;
  children: ReactNode;
};

const navigation: Array<{ id: AccountSecurityTab; label: string; href: string }> = [
  { id: "sessions", label: "Sessions & Devices", href: "/security/sessions" },
  { id: "passkeys", label: "Passkeys", href: "/security/passkeys" },
];

export function AccountSecurityShell({
  activeTab,
  title,
  description,
  children,
}: AccountSecurityShellProps) {
  return (
    <main className="min-h-screen bg-slate-50 px-4 py-8 sm:px-6 sm:py-12">
      <div className="mx-auto max-w-5xl space-y-7">
        <header className="space-y-3">
          <div className="text-xs font-semibold uppercase tracking-[0.18em] text-slate-500">
            Trading Truth Layer <span className="px-1 text-slate-300">/</span> Account Security
          </div>
          <div className="max-w-3xl">
            <h1 className="text-3xl font-bold tracking-tight text-slate-950 sm:text-4xl">{title}</h1>
            <p className="mt-2 text-sm leading-6 text-slate-600 sm:text-base">{description}</p>
          </div>
          <nav aria-label="Account security" className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
            {navigation.map((item) => {
              const active = item.id === activeTab;
              return (
                <Link
                  key={item.id}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={[
                    "rounded-xl px-4 py-2.5 text-sm font-semibold transition",
                    active
                      ? "bg-slate-950 text-white shadow-sm"
                      : "border border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-100",
                  ].join(" ")}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </header>
        {children}
        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-5 text-xs text-slate-500">
          <span>Account-level security controls</span>
          <Link href="/" className="font-semibold text-slate-700 underline underline-offset-4">
            Return to TTL
          </Link>
        </footer>
      </div>
    </main>
  );
}
