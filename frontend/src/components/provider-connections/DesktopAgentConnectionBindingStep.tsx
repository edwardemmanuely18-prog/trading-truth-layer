"use client";

import { useCallback, useState } from "react";
import DesktopAgentProviderSelectionPanel, {
    type DesktopAgentProviderSelection,
} from "@/components/provider-connections/DesktopAgentProviderSelectionPanel";
import {
    bindDesktopAgentToProviderConnection,
    getProviderConnection,
} from "@/lib/api";

type Props = {
    workspaceId: number;
    provider: string;
    connectionId: string | null;
};

export default function DesktopAgentConnectionBindingStep({
    workspaceId,
    provider,
    connectionId,
}: Props) {
    const [selection, setSelection] = useState<DesktopAgentProviderSelection | null>(null);
    const [binding, setBinding] = useState(false);
    const [bound, setBound] = useState(false);
    const [error, setError] = useState("");
    const [notice, setNotice] = useState("");

    const changeSelection = useCallback((next: DesktopAgentProviderSelection | null) => {
        setSelection(next);
        setBound(false);
        setError("");
        setNotice("");
    }, []);

    async function bindSelection() {
        if (!connectionId || !selection || binding) return;
        if (selection.account_selection_required && !selection.account_ref) {
            setError("Select the exact account reported for this installation before binding.");
            return;
        }

        setBinding(true);
        setError("");
        setNotice("");
        try {
            // Read the canonical saved connection first. Never replace a prior
            // Agent/install/account binding without explicit operator consent.
            const current = await getProviderConnection(workspaceId, connectionId);
            const replaceExisting = Boolean(current.desktop_agent_binding);
            if (replaceExisting && !window.confirm(
                "Replace the existing Windows Agent, installation and account binding for this Provider Connection?",
            )) {
                setBinding(false);
                return;
            }

            await bindDesktopAgentToProviderConnection(workspaceId, connectionId, {
                agent_id: selection.agent_id,
                installation_id: selection.installation_id,
                account_ref: selection.account_ref,
                inventory_sha256: selection.inventory_sha256,
                replace_existing: replaceExisting,
            });
            setBound(true);
            setNotice(
                "The selected computer, installation and account are now recorded in Provider Source Context. This is discovery provenance only; provider authentication, verification and evidence acquisition remain separate.",
            );
        } catch (caught) {
            setError(
                caught instanceof Error
                    ? caught.message
                    : "The Agent selection could not be bound to this Provider Connection.",
            );
        } finally {
            setBinding(false);
        }
    }

    const selectionReady = Boolean(
        selection &&
        (!selection.account_selection_required || selection.account_ref),
    );

    return (
        <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
            <div>
                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">
                    Stage 5 · Provider Connection setup
                </p>
                <h3 className="mt-1 text-sm font-semibold text-slate-950">
                    Select the approved computer and exact terminal account
                </h3>
                <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">
                    Choose an active workspace Agent, the exact {provider} installation, and its account when one is reported. TTL validates the current inventory digest before saving opaque references and privacy-minimized discovery provenance.
                </p>
            </div>

            <div className="mt-4">
                <DesktopAgentProviderSelectionPanel
                    workspaceId={workspaceId}
                    provider={provider}
                    onSelectionChange={changeSelection}
                />
            </div>

            {error ? (
                <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-900" role="alert">
                    {error}
                </div>
            ) : null}
            {notice ? (
                <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs leading-5 text-emerald-900" role="status">
                    {notice}
                </div>
            ) : null}

            {connectionId ? (
                <div className="mt-4 flex flex-wrap items-center gap-3">
                    <button
                        type="button"
                        onClick={() => void bindSelection()}
                        disabled={!selectionReady || binding}
                        className="inline-flex min-h-10 items-center justify-center rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                        {binding ? "Saving selection…" : bound ? "Binding saved" : "Bind selected computer"}
                    </button>
                    <p className="text-[10px] leading-4 text-slate-500">
                        {selectionReady
                            ? "The connection exists. Save this selection before Verify or Synchronize."
                            : "Select an installation and, when available, its exact account before binding."}
                    </p>
                </div>
            ) : (
                <p className="mt-3 text-[10px] leading-4 text-slate-500">
                    Select the terminal here, then create the Provider Connection above. The saved selection can be bound immediately after creation.
                </p>
            )}
        </section>
    );
}
