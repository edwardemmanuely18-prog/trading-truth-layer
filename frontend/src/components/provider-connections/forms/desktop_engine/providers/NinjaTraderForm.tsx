import type {
    ProviderFormDefinition,
} from "../../types";

export const ninjaTraderFormDefinition: ProviderFormDefinition = {
    provider: "NinjaTrader",
    engine: "desktop_engine",

    title: "NinjaTrader Desktop Connection",

    description:
        "Connect TTL to NinjaTrader Desktop through the native TTL desktop bridge. "
        + "The bridge endpoint is managed automatically by TTL. "
        + "NinjaTrader accounts are discovered directly from the native platform.",

    fields: [
        {
            name: "connection_mode",

            label: "Connection Mode",

            type: "select",

            defaultValue: "desktop",

            options: [
                {
                    label: "NinjaTrader Desktop",
                    value: "desktop",
                },
            ],

            required: true,

            description:
                "Run NinjaTrader Desktop with the TTL NinjaTrader AddOn installed. "
                + "TTL automatically connects to the local evidence bridge.",
        },

        {
            name: "account_id",

            label: "Account ID",

            placeholder:
                "Optional — leave blank to auto-discover",

            required: false,

            description:
                "Leave blank to allow TTL to discover all NinjaTrader accounts. "
                + "Enter an account ID only when this connection must be restricted "
                + "to one account.",
        },

        {
            name: "account_name",

            label: "Account Name",

            placeholder:
                "Optional — leave blank to auto-discover",

            required: false,

            description:
                "Optional native NinjaTrader account name. Use this only when "
                + "you want this connection scoped to a specific account.",
        },
    ],
    agentWorkflow: {
        discovery: "The Agent detects NinjaTrader and checks the existing local TTL AddOn health endpoint.",
        readiness: "The AddOn health response is distinct from account authentication and account selection.",
        authentication: "The existing NinjaTrader AddOn/bridge authentication and adapter remain authoritative; no API key is collected by the Agent.",
    },
};

export default ninjaTraderFormDefinition;
