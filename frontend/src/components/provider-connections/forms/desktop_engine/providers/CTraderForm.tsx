import type { ProviderFormDefinition } from "../../types";

export const cTraderFormDefinition: ProviderFormDefinition = {
    provider: "cTrader",
    engine: "desktop_engine",
    title: "cTrader OAuth Authorization",
    description:
        "Authorize your cTrader identity through Trading Truth Layer. Application credentials are managed by TTL; authorization tokens are exchanged, encrypted and rotated server-side. Only read-only account access is requested.",
    fields: [],
    agentWorkflow: {
        discovery: "The Agent detects the local cTrader application and running process only.",
        readiness: "Local detection does not authorize a cTrader identity; TTL’s existing Spotware OAuth callback remains authoritative.",
        authentication: "OAuth client credentials and access/refresh tokens stay in TTL’s backend-managed encrypted lifecycle; account selection follows authorization.",
    },
    emptyState: (
        <div className="rounded-xl border border-blue-200 bg-blue-50 p-5 text-sm leading-6 text-blue-900">
            <div className="font-semibold">OAuth-managed credentials</div>
            <p className="mt-2">
                Access tokens, refresh tokens and token lifetimes are obtained automatically after Spotware authorization. Do not paste provider tokens into TTL. Select the authorized demo or live account explicitly after the callback.
            </p>
        </div>
    ),
};

export default cTraderFormDefinition;
