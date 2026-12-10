/**
 * Text normalization helpers for IIS V2.
 *
 * Narrative and question text are scalar values: internal line breaks are
 * meaningful content and must never be interpreted as record boundaries.
 * Access-purpose text is transported in an HTTP header, so line/control
 * characters are converted to spaces before the value reaches Fetch Headers.
 */
export function normalizeIISNarrativeText(value: unknown): string {
  return String(value ?? "").replace(/\r\n?/g, "\n").trim();
}

/**
 * Normalize a structured question collection without splitting its members.
 * A newline inside one question remains part of that same question.
 */
export function normalizeIISQuestionItems(values: readonly unknown[]): string[] {
  return values
    .map((value) => normalizeIISNarrativeText(value))
    .filter((value) => value.length > 0);
}

/**
 * HTTP header values cannot contain CR/LF or other C0/DEL control bytes.
 * Convert all such separators to spaces and collapse whitespace while keeping
 * the user's words and punctuation intact.
 */
export function normalizeIISAccessPurposeHeaderValue(value: unknown): string {
  return String(value ?? "")
    .replace(/\r\n?/g, "\n")
    .replace(/[\u0000-\u001F\u007F]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** Fetch Headers uses a ByteString for header values; fail clearly for code
 * points that cannot be represented as a single byte rather than allowing a
 * browser-level "Invalid value" exception at request construction time.
 */
export function isIISAccessPurposeHeaderByteSafe(value: string): boolean {
  return Array.from(value).every((character) => (character.codePointAt(0) ?? 0) <= 0xff);
}
