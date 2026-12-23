import type { ProviderFormDefinition } from "../../types";

export const tradeStationFormDefinition: ProviderFormDefinition = {
    provider: "TradeStation",
    engine: "desktop_engine",
    title: "TradeStation Account Connection",
    description:
        "Create a named connection, then authorize TTL directly with TradeStation. After authorization, choose the exact account to bind. TTL manages application credentials and encrypted token rotation; no customer password, client secret, access token, refresh token, or credential reference is entered here.",
    fields: [],
};

export default tradeStationFormDefinition;
