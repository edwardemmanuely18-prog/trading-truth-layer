import assert = require("node:assert/strict");
import { classifyUnexpectedApiResponse } from "../src/lib/api-response-diagnostics";

function response(headers: Record<string, string>) {
  return { headers: new Headers(headers) };
}

const challengeHtml = "<!doctype html><html><head><title>Just a moment...</title></head><body>challenges.cloudflare.com/cdn-cgi/challenge-platform</body></html>";

const challenge = classifyUnexpectedApiResponse(
  response({
    "content-type": "text/html; charset=UTF-8",
    "cf-mitigated": "challenge",
    "cf-ray": "a1b2c3d4e5",
    "x-request-id": "render-request-123",
  }),
  challengeHtml,
);
assert.equal(challenge?.code, "upstream_security_challenge");
assert.equal(challenge?.upstream, "cloudflare");
assert.equal(challenge?.retryable, true);
assert.equal(challenge?.cf_ray_id, "a1b2c3d4e5");
assert.equal(challenge?.request_id, "render-request-123");
assert.match(challenge?.message ?? "", /HTML response was suppressed/);
assert.equal(challenge?.message.includes("challenges.cloudflare.com"), false);
assert.equal(challenge?.message.includes("<html>"), false);

const challengeWithoutHeader = classifyUnexpectedApiResponse(
  response({ "content-type": "text/html" }),
  challengeHtml,
);
assert.equal(challengeWithoutHeader?.code, "upstream_security_challenge");

const unexpectedHtml = classifyUnexpectedApiResponse(
  response({
    "content-type": "text/html",
    "x-correlation-id": "correlation-77",
  }),
  "<!doctype html><html><body>Origin maintenance page</body></html>",
);
assert.equal(unexpectedHtml?.code, "unexpected_html_response");
assert.equal(unexpectedHtml?.upstream, "html");
assert.equal(unexpectedHtml?.request_id, "correlation-77");
assert.match(unexpectedHtml?.message ?? "", /expected JSON response/);

const jsonError = classifyUnexpectedApiResponse(
  response({ "content-type": "application/json" }),
  '{"detail":"Authentication failed."}',
);
assert.equal(jsonError, null);

const plainTextError = classifyUnexpectedApiResponse(
  response({ "content-type": "text/plain" }),
  "Service temporarily unavailable",
);
assert.equal(plainTextError, null);

console.log("API upstream challenge/HTML diagnostic regression: PASS");
console.log("Cloudflare challenges are typed, request identifiers are retained, and HTML bodies are suppressed.");
