import type {
    ProviderEngine,
    ProviderFormDefinition,
    ProviderFormProps,
} from "./types";

import {
    assertProviderEngineMatches,
    getProviderEngineFromIdentity,
} from "../../../lib/providerIdentity";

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
// Provider Engine Resolution
// ============================================================================

/**
 * Resolve provider ownership from the shared TTL identity contract.
 *
 * Unknown and cross-engine ambiguous aliases fail closed. Callers restoring a
 * legacy connection (for example TradeStation, IBKR Desktop or the old Desktop
 * Trading Technologies record) must pass the persisted engine as engineHint.
 */
export function getProviderEngine(
    provider: string,
    engineHint?: ProviderEngine,
): ProviderEngine {
    return getProviderEngineFromIdentity(provider, engineHint);
}


// ============================================================================
// Provider Form Definition
// ============================================================================

export function getProviderFormDefinition(
    provider: string,
    engine?: ProviderEngine,
): ProviderFormDefinition {
    let resolvedEngine = engine;
    try {
        resolvedEngine = resolvedEngine ?? getProviderEngine(provider);
        assertProviderEngineMatches(provider, resolvedEngine);
    } catch (error) {
        const message = error instanceof Error
            ? error.message
            : "Provider identity is not valid for this engine.";
        const identity = (() => {
            try {
                return resolveProviderIdentity(provider, engine);
            } catch {
                return null;
            }
        })();
        const unavailableEngine: ProviderEngine = resolvedEngine
            ?? (identity?.engine_id === "gateway"
                ? "gateway"
                : identity?.engine_id === "financial"
                    ? "financial"
                    : "desktop_engine");
        return {
            provider,
            engine: unavailableEngine,
            title: `${provider} Configuration Unavailable`,
            description: message,
            fields: [],
            emptyState: (
                <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-sm leading-6 text-amber-800">
                    This selection is not an available provider connection for
                    the chosen engine. Check the provider name and engine
                    ownership. Gateway transport profiles are configured by
                    the provider adapter, not as standalone providers.
                </div>
            ),
        };
    }

    switch (resolvedEngine) {
        case "desktop_engine":
            return getDesktopProviderFormDefinition(provider);
        case "gateway":
            return getGatewayProviderFormDefinition(provider);
        case "financial":
            return {
                provider,
                engine: resolvedEngine,
                title: `${provider} Financial Configuration`,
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
    engine: ProviderEngine = getProviderEngine(provider),
): Record<string, string> {
    const definition = getProviderFormDefinition(provider, engine);
    return Object.fromEntries(
        definition.fields.map((field) => [
            field.name,
            field.defaultValue ?? "",
        ]),
    );
}


// ============================================================================
// Provider Configuration Validation
// ============================================================================

export function validateProviderConfiguration(
    provider: string,
    values: Record<string, string>,
    engine: ProviderEngine = getProviderEngine(provider),
): string | null {
    const definition = getProviderFormDefinition(provider, engine);

    for (const field of definition.fields) {
        if (field.required && !(values[field.name] ?? "").trim()) {
            return `${field.label} is required.`;
        }
    }

    if (
        engine === "desktop_engine" &&
        normalizeProviderKey(provider) === normalizeProviderKey("MotiveWave")
    ) {
        const connectionMode = (values["connection_mode"] ?? "").trim().toLowerCase();
        if (connectionMode !== "local" && connectionMode !== "remote") {
            return "MotiveWave connection mode must be Local or TTL Cloud Rendezvous.";
        }
        // MotiveWave is a PAIRING_AGENT. The bridge endpoint is provisioned by
        // the backend; it is not a user-supplied frontend credential.
    }

    return null;
}


// ============================================================================
// Shared Provider Form Contract
// ============================================================================

export type {
    ProviderFormProps,
};
