/** Safe client-side projection for provider-specific source detail rows. */

export type SourceAdaptiveAttribute = {
  field: string;
  display_label?: string;
  source_container?: string;
  source_reported_value: unknown;
  value_type?: string;
  display_only: true;
  requirement_eligible: false;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

/**
 * Accept only the explicit display-only contract. The backend remains the
 * authority for scope filtering and sensitive-field removal; this is a
 * presentation-side fail-closed check, not a replacement for backend controls.
 */
export function getDisplayOnlySourceAttributes(value: unknown): SourceAdaptiveAttribute[] {
  if (!Array.isArray(value)) return [];

  const attributes: SourceAdaptiveAttribute[] = [];
  for (const candidate of value.slice(0, 100)) {
    if (!isRecord(candidate)) continue;
    const field = typeof candidate.field === "string" ? candidate.field.trim() : "";
    if (
      !field
      || field.length > 128
      || !/^[A-Za-z][A-Za-z0-9_.-]{0,127}$/.test(field)
      || candidate.display_only !== true
      || candidate.requirement_eligible !== false
      || !Object.prototype.hasOwnProperty.call(candidate, "source_reported_value")
      || candidate.source_reported_value === null
      || candidate.source_reported_value === undefined
    ) {
      continue;
    }

    attributes.push({
      field,
      display_label: typeof candidate.display_label === "string" ? candidate.display_label.slice(0, 160) : undefined,
      source_container: typeof candidate.source_container === "string" ? candidate.source_container.slice(0, 64) : undefined,
      source_reported_value: candidate.source_reported_value,
      value_type: typeof candidate.value_type === "string" ? candidate.value_type.slice(0, 24) : undefined,
      display_only: true,
      requirement_eligible: false,
    });
  }
  return attributes;
}

/** Preserve provider strings and render structured values without coercion loss. */
export function formatSourceAdaptiveValue(value: unknown): string {
  if (value === null || value === undefined) return "Not supplied";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);

  try {
    const serialized = JSON.stringify(value, null, 2);
    return typeof serialized === "string" ? serialized.slice(0, 4000) : "Value unavailable";
  } catch {
    return "Value unavailable";
  }
}
