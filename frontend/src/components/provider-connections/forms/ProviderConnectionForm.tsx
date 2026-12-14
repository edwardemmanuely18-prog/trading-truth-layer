"use client";

import type {
    ProviderFieldDefinition,
    ProviderFormDefinition,
    ProviderFormProps,
} from "./types";

function Field({
    definition,
    value,
    onChange,
}: {
    definition: ProviderFieldDefinition;
    value: string;
    onChange: (value: string) => void;
}) {
    const fieldId = "provider-field-" + definition.name.replace(/[^a-zA-Z0-9_-]/g, "-");
    const inputClass =
        "min-h-10 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-blue-400 focus:ring-2 focus:ring-blue-100";

    return (
        <div className="min-w-0">
            <label htmlFor={fieldId} className="mb-1.5 block text-xs font-semibold text-slate-700">
                {definition.label}
                {definition.required ? <span className="ml-1 text-rose-600">*</span> : null}
            </label>
            {definition.type === "select" ? (
                <select
                    id={fieldId}
                    value={value}
                    onChange={(event) => onChange(event.target.value)}
                    className={inputClass}
                >
                    {(definition.options ?? []).map((option) => (
                        <option key={option.value} value={option.value}>
                            {option.label}
                        </option>
                    ))}
                </select>
            ) : (
                <input
                    id={fieldId}
                    type={definition.type ?? "text"}
                    inputMode={definition.type === "number" ? "numeric" : undefined}
                    value={value}
                    placeholder={definition.placeholder}
                    required={definition.required}
                    autoComplete={definition.sensitive ? "new-password" : "off"}
                    onChange={(event) => onChange(event.target.value)}
                    className={inputClass}
                />
            )}
            {definition.description ? (
                <p className="mt-1.5 text-[10px] leading-4 text-slate-500">
                    {definition.description}
                </p>
            ) : null}
        </div>
    );
}

export default function ProviderConnectionForm({
    definition,
    values,
    onChange,
    credentialReference = "",
    onCredentialReferenceChange,
}: ProviderFormProps & {
    definition: ProviderFormDefinition;
}) {
    return (
        <div className="space-y-4">
            <div>
                <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">
                    {definition.engine === "desktop_engine" ? "Desktop adapter configuration" : definition.engine === "gateway" ? "Gateway adapter configuration" : "Financial adapter configuration"}
                </p>
                <h3 className="mt-1 text-sm font-semibold text-slate-950">{definition.title}</h3>
                <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{definition.description}</p>
            </div>

            {definition.agentWorkflow ? (
                <section className="rounded-lg border border-blue-200 bg-blue-50/60 p-3.5">
                    <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-800">Windows Agent · provider integration</p>
                    <div className="mt-2 grid gap-3 md:grid-cols-3">
                        <div>
                            <p className="text-[10px] font-semibold text-slate-800">Discovery</p>
                            <p className="mt-1 text-[10px] leading-4 text-slate-600">{definition.agentWorkflow.discovery}</p>
                        </div>
                        <div>
                            <p className="text-[10px] font-semibold text-slate-800">Readiness</p>
                            <p className="mt-1 text-[10px] leading-4 text-slate-600">{definition.agentWorkflow.readiness}</p>
                        </div>
                        <div>
                            <p className="text-[10px] font-semibold text-slate-800">Authentication</p>
                            <p className="mt-1 text-[10px] leading-4 text-slate-600">{definition.agentWorkflow.authentication}</p>
                        </div>
                    </div>
                </section>
            ) : null}

            {definition.credentialReference && onCredentialReferenceChange ? (
                <section className="rounded-lg border border-amber-200 bg-amber-50/60 p-3.5">
                    <label htmlFor="provider-credential-reference" className="block text-xs font-semibold text-slate-800">
                        {definition.credentialReference.label}
                        {definition.credentialReference.required ? <span className="ml-1 text-rose-600">*</span> : null}
                    </label>
                    <p className="mt-1 text-[10px] leading-4 text-slate-600">
                        {definition.credentialReference.description}
                    </p>
                    <input
                        id="provider-credential-reference"
                        type="text"
                        value={credentialReference}
                        onChange={(event) => onCredentialReferenceChange(event.target.value)}
                        placeholder={definition.credentialReference.placeholder ?? "env://TTL_PROVIDER_CREDENTIALS"}
                        required={definition.credentialReference.required}
                        autoComplete="off"
                        spellCheck={false}
                        aria-label={definition.credentialReference.label}
                        className="mt-2.5 min-h-10 w-full rounded-lg border border-amber-200 bg-white px-3 py-2 font-mono text-xs text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-amber-500 focus:ring-2 focus:ring-amber-100"
                    />
                    <p className="mt-1.5 text-[9px] leading-4 text-slate-500">
                        Enter the reference name only. Never paste a password, API key, client secret or access token into this field.
                    </p>
                </section>
            ) : null}

            {definition.fields.length > 0 ? (
                <div className="grid gap-3 md:grid-cols-2">
                    {definition.fields.map((field) => (
                        <Field
                            key={field.name}
                            definition={field}
                            value={values[field.name] ?? ""}
                            onChange={(value) => onChange({ ...values, [field.name]: value })}
                        />
                    ))}
                </div>
            ) : (
                definition.emptyState ?? null
            )}
        </div>
    );
}
