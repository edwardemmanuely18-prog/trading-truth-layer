import type {
    ProviderFormDefinition,
    ProviderFormProps,
} from "../types";

import ProviderConnectionForm from "../ProviderConnectionForm";

import swiftFormDefinition from "./providers/SwiftForm";

const DEFINITIONS: ProviderFormDefinition[] = [
    swiftFormDefinition,
];

const ALIASES: Record<string, string> = {
    swift: "swift",
    "swift api": "swift",
    "swift api connection": "swift",
};

export function getFinancialProviderFormDefinition(
    provider: string,
): ProviderFormDefinition {
    const normalizedProvider =
        provider.trim().toLowerCase();

    const key =
        ALIASES[normalizedProvider] ??
        normalizedProvider;

    return (
        DEFINITIONS.find(
            (definition) =>
                definition.provider.trim().toLowerCase() ===
                key,
        ) ??
        {
            provider,
            engine: "financial",
            title: `${provider} Financial Configuration`,
            description:
                "This Financial provider is not part of the active Financial Engine frontend catalogue.",
            fields: [],
            emptyState: (
                <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-sm leading-6 text-amber-800">
                    Financial provider configuration is unavailable for this
                    provider. The Financial Engine exposes only explicitly
                    registered provider adapters and their provider-specific
                    credential contracts.
                </div>
            ),
        }
    );
}

export function FinancialProviderForm(
    props: ProviderFormProps,
) {
    const definition =
        getFinancialProviderFormDefinition(
            props.provider,
        );

    return (
        <ProviderConnectionForm
            {...props}
            definition={definition}
            credentialReference={props.credentialReference}
            onCredentialReferenceChange={props.onCredentialReferenceChange}
        />
    );
}

export default FinancialProviderForm;