import type { ProviderFormDefinition } from "../../types";

export const tradeStationFormDefinition: ProviderFormDefinition = {
    provider: "TradeStation",
    engine: "desktop_engine",
    title: "TradeStation Desktop Connection",
    description:
        "Connect using TTL-managed TradeStation OAuth. Enter the exact account ID to bind to this connection; TTL checks it against the accounts permitted to the authenticated OAuth identity before accepting the connection. OAuth secrets and refresh tokens remain server-managed.",
    fields: [
        {
            name: "client_id",
            label: "OAuth Client ID",
            placeholder: "Provider-issued public application ID",
            required: true,
        },
        {
            name: "account_id",
            label: "TradeStation Account ID",
            placeholder: "Exact provider-issued account ID",
            description: "TTL verifies this exact ID against the accounts returned by the OAuth identity. It will not choose the first account automatically.",
            required: true,
        },
    ],
    credentialReference: {
        label: "Server-side TradeStation credential reference",
        required: true,
        placeholder: "env://TTL_TRADESTATION_CREDENTIALS",
        description:
            "Backend env JSON bundle must provide client_secret and refresh_token. The public client_id and selected account_id are supplied above as non-secret connection settings. No access token or refresh token is entered in TTL.",
    },
    agentWorkflow: {
        discovery: "The Agent detects the local TradeStation application and process.",
        readiness: "Application detection is not provider authorization; the existing TradeStation OAuth/API integration must authorize the identity.",
        authentication: "OAuth client secrets and token lifecycle remain backend managed; the account remains scoped through the existing adapter.",
    },
};

export default tradeStationFormDefinition;
