import type {
    ProviderFormDefinition,
    ProviderFormProps,
} from "../types";

import ProviderConnectionForm from "../ProviderConnectionForm";

import interactiveBrokersFormDefinition from "./providers/InteractiveBrokersForm";
import binanceFormDefinition from "./providers/BinanceForm";
import tradeStationFormDefinition from "./providers/TradeStationForm";
import bybitFormDefinition from "./providers/BybitForm";
import krakenFormDefinition from "./providers/KrakenForm";

// Only real broker/provider connection forms belong in this registry.
// FIX, REST, WebSocket, gRPC and OpenAPI remain Gateway transport profiles;
// TWS is an IBKR host mode, not a separate provider identity.
const DEFINITIONS: ProviderFormDefinition[] = [
    interactiveBrokersFormDefinition,
    binanceFormDefinition,
    tradeStationFormDefinition,
    bybitFormDefinition,
    krakenFormDefinition,
];

const ALIASES: Record<string, string> = {
    fix: "fix",

    "interactive brokers": "interactive_brokers",
    "interactive brokers gateway": "interactive_brokers",
    "interactive brokers desktop": "interactive_brokers",
    "ibkr desktop": "interactive_brokers",
    ibkr: "interactive_brokers",
    "ibkr gateway": "interactive_brokers",

    binance: "binance",
    "binance spot": "binance",

    tradestation: "tradestation",
    "trade station": "tradestation",
    "trade station api": "tradestation",

    bybit: "bybit",
    "bybit v5": "bybit",

    kraken: "kraken",
    "kraken spot": "kraken",

    tws: "tws",
    "trader workstation": "tws",
    "trader workstation (tws)": "tws",

    rest: "rest",
    "rest api": "rest",

    websocket: "websocket",
    "websocket api": "websocket",

    grpc: "grpc",
    "grpc services": "grpc",

    openapi: "openapi",
    "openapi services": "openapi",
};

export function getGatewayProviderFormDefinition(
    provider: string,
): ProviderFormDefinition {
    const key =
        ALIASES[provider.trim().toLowerCase()]
        ?? provider.trim().toLowerCase();

    return (
        DEFINITIONS.find(
            (definition) =>
                definition.provider.trim().toLowerCase() === key,
        )
        ?? {
            provider,
            engine: "gateway",
            title: `${provider} Gateway Configuration`,
            description:
                "This provider is not part of the active Gateway Engine frontend catalogue.",
            fields: [],
            emptyState: (
                <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-sm leading-6 text-amber-800">
                    Gateway provider configuration is unavailable for this
                    provider. Desktop Engine providers are not duplicated here.
                </div>
            ),
        }
    );
}

export function GatewayEngineProviderForm(
    props: ProviderFormProps,
) {
    return (
        <ProviderConnectionForm
            {...props}
            definition={getGatewayProviderFormDefinition(props.provider)}
        />
    );
}

export default GatewayEngineProviderForm;