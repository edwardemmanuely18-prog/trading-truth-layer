import type { ProviderFormDefinition } from "../../types";

export const metaTrader4FormDefinition: ProviderFormDefinition = {
    provider: "MetaTrader 4",
    engine: "desktop_engine",
    title: "MetaTrader 4 Native Expert Advisor",
    description:
        "Connect an existing authenticated MetaTrader 4 terminal using a personalized, read-only MQL4 Expert Advisor. Broker credentials remain inside MT4 and are never entered into TTL.",
    fields: [],
    emptyState: (
        <div className="rounded-lg border border-blue-200 bg-blue-50/70 p-3.5">
            <p className="text-xs font-semibold text-blue-950">No broker credentials required</p>
            <p className="mt-1 text-[10px] leading-4 text-blue-900">
                Create the connection to generate its personalized <strong>TTLBridge.mq4</strong> download. Compile it in MetaEditor, install it under <strong>MQL4/Experts</strong>, and attach it to the already-authenticated MT4 terminal. Copy the HTTPS origin from the generated EA's <strong>BridgeURL</strong> input and add it under <strong>Tools → Options → Expert Advisors → Allow WebRequest</strong>, then run <strong>Verify</strong> on the saved connection. The EA has read-only access and its pairing credential is embedded in the download.
            </p>
        </div>
    ),
};

export default metaTrader4FormDefinition;
