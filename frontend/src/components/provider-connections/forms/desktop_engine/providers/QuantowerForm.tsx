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
};

export default quantowerFormDefinition;
