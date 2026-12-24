const REQUEST_HEADERS = [
  "accept",
  "authorization",
  "content-type",
  "cookie",
  "origin",
  "referer",
  "traceparent",
  "tracestate",
  "x-correlation-id",
  "x-csrf-token",
  "x-request-id",
] as const;

const RESPONSE_HEADERS = [
  "cache-control",
  "content-disposition",
  "content-type",
  "etag",
  "last-modified",
  "retry-after",
  "x-content-type-options",
  "x-correlation-id",
  "x-render-request-id",
  "x-request-id",
  "cf-ray",
] as const;

type Fetcher = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

function jsonError(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ detail: { code, message } }), {
    status,
    headers: {
      "Cache-Control": "no-store",
      "Content-Type": "application/json; charset=utf-8",
      "X-Content-Type-Options": "nosniff",
    },
  });
}

/**
 * Proxies only the PTL artifact list/create endpoint from a Vercel Function.
 *
 * This bypasses Vercel's 120-second external rewrite proxy for long-running
 * artifact creation. The caller's workspace session and CSRF context are
 * forwarded unchanged to the existing backend route.
 */
export async function proxyPTLArtifactRequest(
  request: Request,
  workspaceId: string,
  backendOrigin: string | null | undefined,
  fetcher: Fetcher = fetch,
): Promise<Response> {
  const parsedWorkspaceId = Number(workspaceId);
  if (
    !Number.isSafeInteger(parsedWorkspaceId) ||
    parsedWorkspaceId < 1 ||
    !/^\d+$/.test(workspaceId)
  ) {
    return jsonError(400, "invalid_workspace_id", "A valid workspace ID is required.");
  }

  const method = request.method.toUpperCase();
  if (method !== "GET" && method !== "POST") {
    return jsonError(405, "method_not_allowed", "Only GET and POST are supported for PTL artifacts.");
  }

  const originValue = String(backendOrigin ?? "").trim();
  if (!originValue) {
    return jsonError(
      503,
      "ptl_artifact_backend_not_configured",
      "The PTL artifact service is not configured for this deployment.",
    );
  }

  let normalizedOrigin: URL;
  try {
    normalizedOrigin = new URL(originValue);
    if (
      (normalizedOrigin.protocol !== "https:" && normalizedOrigin.protocol !== "http:") ||
      normalizedOrigin.username ||
      normalizedOrigin.password
    ) {
      throw new Error("Unsupported backend origin.");
    }
  } catch {
    return jsonError(
      503,
      "ptl_artifact_backend_not_configured",
      "The PTL artifact service has an invalid backend origin configuration.",
    );
  }

  const upstreamUrl = new URL(
    "/api/workspaces/" + parsedWorkspaceId + "/public-trust-layer/artifacts",
    normalizedOrigin,
  );
  upstreamUrl.search = new URL(request.url).search;

  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }

  try {
    const body = method === "POST" ? await request.arrayBuffer() : undefined;
    const upstream = await fetcher(upstreamUrl, {
      method,
      headers,
      body,
      cache: "no-store",
      redirect: "manual",
    });

    const responseHeaders = new Headers();
    for (const name of RESPONSE_HEADERS) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    responseHeaders.set("Cache-Control", "private, no-store, max-age=0");
    responseHeaders.set("X-Content-Type-Options", "nosniff");

    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: responseHeaders,
    });
  } catch {
    return jsonError(
      502,
      "ptl_artifact_backend_unreachable",
      "The PTL artifact service could not be reached. No successful generation response was received.",
    );
  }
}
