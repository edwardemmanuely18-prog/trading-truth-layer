import type {
    ProviderFormDefinition,
} from "../../types";

export const ninjaTraderFormDefinition: ProviderFormDefinition = {
    provider: "NinjaTrader",
    engine: "desktop_engine",

    title: "NinjaTrader Desktop Connection",

    description:
        "Connect TTL to NinjaTrader Desktop through the installed local TTL AddOn. "
        + "The workstation Agent provisions a per-user protected key for local discovery. "
        + "Account selection remains explicit and is never silently substituted.",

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
                + "The AddOn exposes read-only data on the local loopback interface; "
                + "the workstation Agent provisions a separate DPAPI-protected local key.",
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
        authentication: "The workstation Agent provisions a separate DPAPI CurrentUser key for local AddOn discovery. The engine bridge still requires the canonical Provider Connection credential path; no local key is synchronized to cloud inventory or collected in this form.",
    },
};

export default ninjaTraderFormDefinition;
