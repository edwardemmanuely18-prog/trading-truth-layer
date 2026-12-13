import Link from "next/link";

type Props = {
    engineLabel: string;
    provider: string;
    backHref: string;
};

export default function ProviderSetupUnavailable({
    engineLabel,
    provider,
    backHref,
}: Props) {
    return (
        <section className="mx-auto max-w-3xl rounded-xl border border-amber-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-7" role="status">
            <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-amber-700">
                Provider setup unavailable
            </p>
            <h1 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
                This provider cannot be configured yet
            </h1>
            <p className="mt-2 text-sm leading-6 text-slate-600">
                <strong>{provider || "No provider selected"}</strong> is not enabled for connection creation in the current {engineLabel} workflow. Its provider-specific setup and operational contract must be completed before TTL can accept credentials or create a connection.
            </p>
            <p className="mt-3 text-xs leading-5 text-slate-500">
                No connection was created and no provider credentials were submitted. Return to the engine and choose a provider with an enabled setup workflow.
            </p>
            <div className="mt-5">
                <Link
                    href={backHref}
                    className="inline-flex min-h-10 items-center justify-center rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
                >
                    Back to {engineLabel}
                </Link>
            </div>
        </section>
    );
}
