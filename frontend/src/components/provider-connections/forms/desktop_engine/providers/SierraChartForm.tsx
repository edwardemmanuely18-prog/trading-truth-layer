import type {
    ProviderFormDefinition,
} from "../../types";

export const sierraChartFormDefinition: ProviderFormDefinition = {
    provider: "Sierra Chart",
    engine: "desktop_engine",

    title: "Sierra Chart Desktop Connection",

    description:
        "Connect TTL to Sierra Chart through the native DTC evidence bridge. " +
        "TTL manages the DTC transport configuration in the backend. " +
        "Select the Sierra Chart trade account that this connection will " +
        "use for evidence acquisition and synchronization.",

    fields: [
        {
            name: "account_id",
            label: "Sierra Chart Account ID",
            placeholder: "Enter the native Sierra trade account ID",
            required: true,
            description:
                "Required when Sierra Chart exposes multiple trade accounts. " +
                "This account ID is persisted by TTL and used to scope " +
                "orders, executions, positions, history, and financial evidence " +
                "to the selected native Sierra account.",
        },

        {
            name: "account_name",
            label: "Sierra Chart Account Name",
            placeholder: "Optional native account name",
            required: false,
            description:
                "Optional native Sierra Chart account name. Use this when " +
                "you want TTL to retain both the account ID and the provider's " +
                "displayed account name.",
        },
    ],
    agentWorkflow: {
        discovery: "The Agent detects Sierra Chart and checks whether the configured local DTC listener accepts a TCP connection.",
        readiness: "Listener reachability does not complete DTC logon; the existing DTC protocol handshake must succeed.",
        authentication: "TTL retains its existing DTC configuration and adapter; DTC credentials stay within the approved provider/TTL boundary.",
    },
};

export default sierraChartFormDefinition;