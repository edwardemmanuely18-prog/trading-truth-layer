import { shouldCoalesceApiGet } from "../src/lib/iis-actor-session-request-policy";

function assertEqual(actual: boolean, expected: boolean, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message}: expected ${expected}, received ${actual}`);
  }
}

assertEqual(shouldCoalesceApiGet(undefined, "/auth/me"), false, "Do not coalesce the authenticated identity read");
assertEqual(shouldCoalesceApiGet("GET", "/api/auth/me?view=full"), false, "Do not coalesce a prefixed identity read");
assertEqual(
  shouldCoalesceApiGet("GET", "/api/workspaces/1/investigations/v2/cases/iis:case/planning"),
  false,
  "Do not coalesce an IIS actor-scoped planning projection",
);
assertEqual(
  shouldCoalesceApiGet("get", "/workspaces/22/investigations/v2/cases/iis:case/authority"),
  false,
  "IIS actor-scoped reads are excluded independent of method casing",
);
assertEqual(
  shouldCoalesceApiGet("GET", "/api/workspaces/1/claims"),
  true,
  "Unrelated GET reads retain existing in-flight coalescing",
);
assertEqual(
  shouldCoalesceApiGet("POST", "/api/workspaces/1/investigations/v2/cases/iis:case/planning"),
  false,
  "Mutations are never classified as coalescible GET reads",
);

console.log("IIS actor-session request policy regression checks passed.");
