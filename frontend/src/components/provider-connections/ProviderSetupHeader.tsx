import Link from "next/link";

export type ProviderSetupStep = {
    title: string;
    instruction: string;
};

type Props = {
    workspaceId: number;
    engineLabel: string;
    provider: string;
    title: string;
    description: string;
    backHref: string;
    steps: ProviderSetupStep[];
};

export default function ProviderSetupHeader({
    workspaceId,
    engineLabel,
    provider,
    title,
    description,
    backHref,
    steps,
}: Props) {
    return (
        <div className="space-y-4">
            <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
                <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
                    <div className="min-w-0">
                        <Link
                            href={backHref}
                            className="inline-flex min-h-7 items-center text-[10px] font-semibold text-slate-300 transition hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                        >
                            <span aria-hidden="true" className="mr-2">←</span>
                            Back to {engineLabel}
                        </Link>
                        <div className="mt-4 flex flex-wrap items-center gap-2">
                            <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.16em] text-slate-200">
                                Provider setup
                            </span>
                            <span className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                                {engineLabel}
                            </span>
                        </div>
                        <h1 className="mt-3 break-words text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">
                            {title}
                        </h1>
                        <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                            {description}
                        </p>
                    </div>
                    <div className="grid grid-cols-2 gap-2 sm:min-w-[250px] lg:grid-cols-1">
                        <div className="rounded-lg border border-white/10 bg-white/[0.06] px-3 py-2.5">
                            <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Selected provider</p>
                            <p className="mt-1 break-words text-sm font-semibold text-white">{provider || "Not selected"}</p>
                        </div>
                        <div className="rounded-lg border border-white/10 bg-white/[0.06] px-3 py-2.5">
                            <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Workspace</p>
                            <p className="mt-1 text-sm font-semibold text-white">Workspace #{workspaceId}</p>
                        </div>
                    </div>
                </div>
            </header>

            <section aria-labelledby="provider-setup-steps" className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
                <div className="mb-3">
                    <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Setup instructions</p>
                    <h2 id="provider-setup-steps" className="mt-1 text-sm font-semibold text-slate-950">
                        Complete these steps in order
                    </h2>
                </div>
                <ol className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                    {steps.map((step, index) => (
                        <li key={step.title} className="flex min-w-0 gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
                            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-[10px] font-bold tabular-nums text-slate-700">
                                {String(index + 1).padStart(2, "0")}
                            </span>
                            <div className="min-w-0">
                                <p className="text-[10px] font-semibold text-slate-900">{step.title}</p>
                                <p className="mt-1 text-[9px] leading-4 text-slate-500">{step.instruction}</p>
                            </div>
                        </li>
                    ))}
                </ol>
                <p className="mt-3 text-[9px] leading-4 text-slate-500">
                    Only the actions shown on this page and the provider's documented setup steps are required. Provider passwords, API secrets and OAuth tokens must never be pasted into ordinary form fields.
                </p>
            </section>
        </div>
    );
}
