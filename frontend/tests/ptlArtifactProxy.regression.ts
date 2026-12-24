import { strict as assert } from "node:assert";
import { proxyPTLArtifactRequest } from "../src/lib/ptl-artifact-proxy";

async function testPostForwardsSessionAndReturnsCreatedArtifact(): Promise<void> {
  let seenUrl = "";
  let seenInit: RequestInit | undefined;

  const payload = {
    artifact_type: "ALLOCATOR_DUE_DILIGENCE_REPORT",
    subject_id: "f3dfdd41-03f8-4aae-9f0c-2c4ce1e0fc1d",
    claims: [{ claim_id: 61, version_number: 1 }],
  };
  const request = new Request(
    "https://www.tradingtruthlayer.com/api/internal/ptl-artifact-gateway/1?origin=report-center",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Cookie: "ttl_session=session-value",
        Origin: "https://www.tradingtruthlayer.com",
        Referer: "https://www.tradingtruthlayer.com/workspace/1/public-trust-layer",
        "X-CSRF-Token": "csrf-value",
        "X-Request-Id": "frontend-request-123",
      },
      body: JSON.stringify(payload),
    },
  );

  const response = await proxyPTLArtifactRequest(
    request,
    "1",
    "https://trading-truth-layer.onrender.com/",
    async (input, init) => {
      seenUrl = String(input);
      seenInit = init;
      return new Response(
        JSON.stringify({
          artifact_id: "edb54dbd-32fb-4404-97a7-20ccf40e233d",
          artifact_version: 1,
          artifact_type: "ALLOCATOR_DUE_DILIGENCE_REPORT",
        }),
        {
          status: 201,
          headers: {
            "Content-Type": "application/json",
            "X-Request-Id": "render-request-201",
          },
        },
      );
    },
  );

  assert.equal(
    seenUrl,
    "https://trading-truth-layer.onrender.com/api/workspaces/1/public-trust-layer/artifacts?origin=report-center",
  );
  assert.equal(seenInit?.method, "POST");
  assert.equal(new Headers(seenInit?.headers).get("cookie"), "ttl_session=session-value");
  assert.equal(new Headers(seenInit?.headers).get("x-csrf-token"), "csrf-value");
  assert.equal(new Headers(seenInit?.headers).get("origin"), "https://www.tradingtruthlayer.com");
  assert.deepEqual(JSON.parse(new TextDecoder().decode(seenInit?.body as ArrayBuffer)), payload);
  assert.equal(response.status, 201);
  assert.equal(response.headers.get("x-request-id"), "render-request-201");
  assert.equal(
    (await response.json()).artifact_id,
    "edb54dbd-32fb-4404-97a7-20ccf40e233d",
  );
}

async function testGetPreservesPaginationQuery(): Promise<void> {
  let seenUrl = "";
  let seenInit: RequestInit | undefined;
  const request = new Request(
    "https://www.tradingtruthlayer.com/api/internal/ptl-artifact-gateway/1?page=2&page_size=25",
  );

  const response = await proxyPTLArtifactRequest(
    request,
    "1",
    "https://trading-truth-layer.onrender.com",
    async (input, init) => {
      seenUrl = String(input);
      seenInit = init;
      return Response.json({ items: [], page: 2, page_size: 25, total: 0, has_more: false });
    },
  );

  assert.equal(
    seenUrl,
    "https://trading-truth-layer.onrender.com/api/workspaces/1/public-trust-layer/artifacts?page=2&page_size=25",
  );
  assert.equal(seenInit?.method, "GET");
  assert.equal(seenInit?.body, undefined);
  assert.equal(response.status, 200);
}

async function testRejectsInvalidWorkspaceBeforeCallingBackend(): Promise<void> {
  let called = false;
  const response = await proxyPTLArtifactRequest(
    new Request("https://www.tradingtruthlayer.com/api/internal/ptl-artifact-gateway/not-a-number"),
    "not-a-number",
    "https://trading-truth-layer.onrender.com",
    async () => {
      called = true;
      return Response.json({});
    },
  );

  assert.equal(response.status, 400);
  assert.equal(called, false);
}

async function testMissingBackendOriginFailsClearly(): Promise<void> {
  const response = await proxyPTLArtifactRequest(
    new Request("https://www.tradingtruthlayer.com/api/internal/ptl-artifact-gateway/1"),
    "1",
    "",
    async () => Response.json({}),
  );

  assert.equal(response.status, 503);
  assert.equal((await response.json()).detail.code, "ptl_artifact_backend_not_configured");
}

async function testUpstreamFailureBecomesStructured502(): Promise<void> {
  const response = await proxyPTLArtifactRequest(
    new Request("https://www.tradingtruthlayer.com/api/internal/ptl-artifact-gateway/1", {
      method: "POST",
      body: "{}",
    }),
    "1",
    "https://trading-truth-layer.onrender.com",
    async () => {
      throw new Error("simulated transport failure");
    },
  );

  assert.equal(response.status, 502);
  assert.equal((await response.json()).detail.code, "ptl_artifact_backend_unreachable");
}

async function main(): Promise<void> {
  await testPostForwardsSessionAndReturnsCreatedArtifact();
  await testGetPreservesPaginationQuery();
  await testRejectsInvalidWorkspaceBeforeCallingBackend();
  await testMissingBackendOriginFailsClearly();
  await testUpstreamFailureBecomesStructured502();
  process.stdout.write("PTL artifact proxy regression: 5 tests passed\n");
}

void main().catch((error: unknown) => {
  process.stderr.write((error instanceof Error ? error.stack : String(error)) + "\n");
  process.exitCode = 1;
});
