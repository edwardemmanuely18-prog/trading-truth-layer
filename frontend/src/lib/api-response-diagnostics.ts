export type UpstreamApiFailure = {
  code: "upstream_security_challenge" | "unexpected_html_response";
  message: string;
  detail: string;
  upstream: "cloudflare" | "html";
  retryable: true;
  request_id?: string;
  cf_ray_id?: string;
};

/**
 * Identify HTML returned to a JSON API request without exposing the upstream
 * document to application error surfaces. Cloudflare's cf-mitigated header is
 * authoritative when present; the body heuristic is a guarded fallback for
 * challenge pages returned through proxies that strip that header.
 */
export function classifyUnexpectedApiResponse(
  response: Pick<Response, "headers">,
  rawText: string,
): UpstreamApiFailure | null {
  const headers = response.headers;
  const contentType = String(headers.get("content-type") || "").toLowerCase();
  const bodyLooksHtml = /^\s*(?:<!doctype\s+html|<html(?:\s|>))/i.test(rawText);
  if (!contentType.includes("text/html") && !bodyLooksHtml) return null;

  const cfMitigated = String(headers.get("cf-mitigated") || "").toLowerCase();
  const cloudflareMarkers =
    /just a moment|challenges\.cloudflare\.com|cf-chl-|cf_chl_/i.test(rawText);
  const isCloudflareChallenge =
    cfMitigated === "challenge" ||
    (cloudflareMarkers && (contentType.includes("text/html") || bodyLooksHtml));

  const message = isCloudflareChallenge
    ? "Cloudflare security verification interrupted this API request. Retry shortly. The upstream HTML response was suppressed."
    : "The API returned an HTML page instead of the expected JSON response. Retry shortly. The upstream HTML response was suppressed.";

  const requestId =
    headers.get("x-request-id") ||
    headers.get("x-correlation-id") ||
    headers.get("x-render-request-id") ||
    undefined;
  const cfRayId = headers.get("cf-ray") || undefined;

  return {
    code: isCloudflareChallenge ? "upstream_security_challenge" : "unexpected_html_response",
    message,
    detail: message,
    upstream: isCloudflareChallenge ? "cloudflare" : "html",
    retryable: true,
    ...(requestId ? { request_id: requestId } : {}),
    ...(cfRayId ? { cf_ray_id: cfRayId } : {}),
  };
}
