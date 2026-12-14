import type { ProviderFormDefinition } from "../../types";

export const quantowerFormDefinition: ProviderFormDefinition = {
    provider: "Quantower",
    engine: "desktop_engine",
    title: "Quantower Desktop Connection",
    description:
        "Connect through the TTL Quantower native desktop bridge. TTL manages the local bridge endpoint automatically. Specify the native account to keep multi-account evidence isolated.",
    fields: [
        {
            name: "account_id",
            label: "Quantower Account ID",
            placeholder: "Enter the native Quantower account ID",
            required: true,
            description:
                "Use the exact Quantower account ID. Account selection is connection-scoped and is used for financials, orders, executions, trades, positions, history, and activity evidence.",
        },
        {
            name: "account_name",
            label: "Account Name",
            placeholder: "Optional native account name",
            description:
                "Optional label used as a secondary native-account match when the provider exposes the account name.",
        },
    ],
    agentWorkflow: {
        discovery: "The Agent detects Quantower and probes the existing local TTL bridge health endpoint.",
        readiness: "A healthy bridge response does not substitute for an authenticated Quantower session or explicit account scope.",
        authentication: "The existing TTL Quantower bridge/native API and server-managed session token remain authoritative.",
    },
};

export default quantowerFormDefinition;
