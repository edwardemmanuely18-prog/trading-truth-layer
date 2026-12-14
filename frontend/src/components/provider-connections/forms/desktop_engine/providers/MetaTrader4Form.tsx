import type { ProviderFormDefinition } from "../../types";

export const metaTrader4FormDefinition: ProviderFormDefinition = {
    provider: "MetaTrader 4",
    engine: "desktop_engine",
    title: "MetaTrader 4 Desktop Bridge",
    description:
        "MT4 uses a connection-scoped TTL bridge. Broker login credentials stay in the customer's MT4 terminal and are never entered into this form.",
    fields: [],
    agentWorkflow: {
        discovery: "MT4 uses discovery to locate the terminal; the existing connection-scoped TTLBridge.mq4 remains the authenticated data boundary.",
        readiness: "A running MT4 process is not a healthy pairing. The existing Test Paired Connection action must confirm the bridge session.",
        authentication: "Broker credentials remain inside the customer’s MT4 terminal; TTL provisions only a connection-scoped bridge credential.",
    },
    emptyState: (
        <div className="rounded-lg border border-blue-200 bg-blue-50/70 p-3.5">
            <p className="text-xs font-semibold text-blue-950">No broker credentials required</p>
            <p className="mt-1 text-[10px] leading-4 text-blue-900">
                Create the connection to generate its personalized <strong>TTLBridge.mq4</strong> download. Install it in MT4 under <strong>MQL4/Experts</strong>, attach it to the intended terminal, then run <strong>Test Paired Connection</strong>. The pairing credential is embedded in the download.
            </p>
        </div>
    ),
};

export default metaTrader4FormDefinition;
