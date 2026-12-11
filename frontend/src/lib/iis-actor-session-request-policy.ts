/**
 * GET request coalescing is safe only when concurrent requests share the same
 * authenticated actor context. /auth/me identifies that context, and IIS V2
 * endpoints return actor-specific eligibility projections, so those reads
 * must never share an in-flight response across session changes.
 */
export function shouldCoalesceApiGet(method: string | undefined, finalPath: string): boolean {
  const normalizedMethod = String(method || "GET").toUpperCase();
  if (normalizedMethod !== "GET") return false;

  const pathOnly = String(finalPath || "").split(/[?#]/, 1)[0] || "";
  const withoutApiPrefix = pathOnly.replace(/^\/api(?=\/)/i, "");
  if (withoutApiPrefix.toLowerCase() === "/auth/me") return false;

  return !/^\/workspaces\/\d+\/investigations\/v2(?:\/|$)/i.test(withoutApiPrefix);
}
