import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "interactive_brokers",
    engine: "gateway",
    title: "Interactive Brokers Gateway",
    description:
        "Connect your already-authenticated IB Gateway or Trader Workstation through the TTL-managed local bridge. Leave Gateway Host empty for the standard paired connection. The bridge connects to 127.0.0.1 on your computer and initiates outbound encrypted HTTPS to TTL. No IBKR username, password, MFA code, VPN, router port-forwarding, public API socket, or TTL Windows Agent is used. IBKR Desktop is not a supported TWS API host. An explicit private host remains available for advanced direct-network deployments.",
    fields: [
        {
            name: "host",
            label: "Gateway Host (advanced direct connection only)",
            placeholder: "Leave empty to use the TTL paired bridge",
            required: false,
            description:
                "Only enter a host for an institutionally managed private-network direct connection. Never expose the IBKR API socket publicly.",
        },
        {
            name: "port",
            label: "Local IB Gateway / TWS API Port",
            type: "number",
            defaultValue: "4002",
            placeholder: "4002",
            required: true,
            description:
                "Use the exact local port configured in your chosen application. IB Gateway commonly uses 4002 for Paper and 4001 for Live; TWS commonly uses 7497 for Paper and 7496 for Live. Confirm the actual setting in IBKR.",
        },
        {
            name: "client_id",
            label: "API Client ID",
            type: "number",
            defaultValue: "1",
            placeholder: "1",
            required: true,
            description:
                "Use a client ID that is not already in use by another API client.",
        },
    ],
};

export const interactiveBrokersFormDefinition = definition;
export default definition;
