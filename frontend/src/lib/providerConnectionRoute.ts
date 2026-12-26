/**
 * Decodes the connection ID supplied by the Next.js dynamic route exactly once.
 *
 * Provider connection IDs may contain delimiters such as ":" and spaces. The
 * overview links URI-encode the ID for a path segment, while the API client
 * encodes the raw ID when creating its request URL. Decode at this route
 * boundary so the API client does not turn "%3A" into "%253A".
 */
export function decodeProviderConnectionRouteParam(
  value: string | string[] | undefined,
): string {
  const segment = Array.isArray(value) ? value[0] ?? "" : value ?? "";
  try {
    return decodeURIComponent(segment);
  } catch {
    // Keep an invalid segment visible to the normal not-found handling.
    return segment;
  }
}
