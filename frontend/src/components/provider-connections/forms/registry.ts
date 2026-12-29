import type {
    ProviderEngine,
    ProviderFormDefinition,
    ProviderFormProps,
} from "./types";

import {
    getDesktopProviderFormDefinition,
} from "./desktop_engine/DesktopEngineProviderForm";

import {
    getGatewayProviderFormDefinition,
} from "./gateway/GatewayEngineProviderForm";


// ============================================================================
// Provider Key Normalization
// ============================================================================

export function normalizeProviderKey(
    provider: string,
): string {
    return provider
        .trim()
        .toLowerCase()
        .replace(/[-_]+/g, " ")
        .replace(/\s+/g, " ");
}


// ============================================================================
// Canonical Provider Ownership
// ============================================================================

const DESKTOP_PROVIDERS = new Set([
    "metatrader 5",
    "mt5",

    "metatrader 4",
    "mt4",

    "ctrader",
    "c trader",

    "ninjatrader",

    "tradestation",

    "sierra chart",

    "quantower",

    "multicharts",
    "multi charts",

    "motivewave",

    "trading technologies",
    "tt",
]);

const GATEWAY_PROVIDERS = new Set([
    "fix",

    "interactive brokers",
    "ibkr",
    "interactive brokers gateway",
    "ibkr gateway",
    "interactive brokers desktop",
    "ibkr desktop",
    "ibkr desktop",

    "interactive brokers gateway",
    "interactive_brokers_gateway",
    "tws",
    "trader workstation",
    "trader workstation (tws)",

    "rest",
    "rest api",

    "websocket",
    "websocket api",

    "grpc",
    "grpc services",

    "openapi",
    "openapi services",
]);


// ============================================================================
// Provider Engine Resolution
// ============================================================================

export function getProviderEngine(
    provider: string,
): ProviderEngine {
    const key = normalizeProviderKey(
        provider,
    );

    if (
        DESKTOP_PROVIDERS.has(key)
    ) {
        return "desktop_engine";
    }

    if (
        GATEWAY_PROVIDERS.has(key)
    ) {
        return "gateway";
    }

    /*
     * Unknown providers are intentionally kept on Desktop Engine for
     * backward compatibility with the existing Desktop provider workflow.
     *
     * Gateway is never selected implicitly for an unknown provider.
     */
    return "desktop_engine";
}


// ============================================================================
// Provider Form Definition
// ============================================================================

export function getProviderFormDefinition(
    provider: string,
    engine: ProviderEngine = getProviderEngine(
        provider,
    ),
): ProviderFormDefinition {

    switch (engine) {

        case "desktop_engine":
            return getDesktopProviderFormDefinition(
                provider,
            );

        case "gateway":
            return getGatewayProviderFormDefinition(
                provider,
            );

        case "financial":
            return {
                provider,
                engine,
                title:
                    `${provider} Financial Configuration`,
                description:
                    "No provider-specific Financial Engine form is registered yet.",
                fields: [],
            };
    }
}


// ============================================================================
// Initial Form Values
// ============================================================================

export function getInitialProviderFormValues(
    provider: string,
    engine: ProviderEngine = getProviderEngine(
        provider,
    ),
): Record<string, string> {

    const definition =
        getProviderFormDefinition(
            provider,
            engine,
        );

    return Object.fromEntries(
        definition.fields.map(
            (field) => [
                field.name,
                field.defaultValue ?? "",
            ],
        ),
    );
}


// ============================================================================
// Provider Configuration Validation
// ============================================================================

export function validateProviderConfiguration(
    provider: string,
    values: Record<string, string>,
    engine: ProviderEngine = getProviderEngine(
        provider,
    ),
): string | null {

    const definition =
        getProviderFormDefinition(
            provider,
            engine,
        );

    // ------------------------------------------------------------------------
    // Required fields
    // ------------------------------------------------------------------------

    for (
        const field
        of definition.fields
    ) {

        if (
            field.required &&
            !(values[field.name] ?? "").trim()
        ) {
            return `${field.label} is required.`;
        }
    }

    // ------------------------------------------------------------------------
    // Desktop-specific validation
    // ------------------------------------------------------------------------

    if (
        engine === "desktop_engine" &&
        normalizeProviderKey(provider) ===
            normalizeProviderKey("MotiveWave")
    ) {
        const connectionMode =
            (values["connection_mode"] ?? "")
                .trim()
                .toLowerCase();

        if (
            connectionMode !== "local" &&
            connectionMode !== "remote"
        ) {
            return "MotiveWave connection mode must be Local or TTL Cloud Rendezvous.";
        }

        // MotiveWave is a PAIRING_AGENT. The bridge endpoint is selected by
        // the backend provisioning definition and is intentionally not a
        // user-supplied frontend credential. Requiring bridge_endpoint here
        // incorrectly classified MotiveWave as a Local Desktop Bridge.
        //
        // pairing_token is also optional at creation time because the backend
        // generates the connection-scoped pairing credential after creation.
    }

    return null;
}


// ============================================================================
// Shared Provider Form Contract
// ============================================================================

export type {
    ProviderFormProps,
};