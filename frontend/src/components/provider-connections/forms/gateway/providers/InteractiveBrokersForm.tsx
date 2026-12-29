import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "interactive_brokers",
    engine: "gateway",
    title: "Interactive Brokers Gateway",
    description:
        "Connect your already-authenticated IB Gateway or Trader Workstation through the TTL-managed local bridge. Leave Gateway Host empty for the standard paired connection. The bridge connects to 127.0.0.1 locally and initiates an encrypted outbound HTTPS connection to TTL. No IBKR username, password, MFA code, VPN, router configuration, or public socket exposure is required. IBKR Desktop is not a supported TWS API host. Advanced direct private-network connections can still specify a host.",
    fields: [
        {
            name: "host",
            label: "Gateway Host (advanced direct connection only)",
            placeholder: "Leave empty to use TTL-managed bridge pairing",
            required: false,
            description:
                "Only populate this for an institutionally managed private-network connection. Never expose the TWS API socket publicly.",
        },
        {
            name: "port",
            label: "Local IB Gateway API Port",
            type: "number",
            defaultValue: "4002",
            placeholder: "4002",
            required: true,
            description: "Use the socket port configured in IB Gateway or TWS API settings (for example 4002 for Paper).",
        },
        {
            name: "client_id",
            label: "API Client ID",
            type: "number",
            defaultValue: "1",
            placeholder: "1",
            required: true,
            description: "Use a client ID that is not already in use by another API client.",
        },
    ],
};

export const interactiveBrokersFormDefinition = definition;
export default definition;
