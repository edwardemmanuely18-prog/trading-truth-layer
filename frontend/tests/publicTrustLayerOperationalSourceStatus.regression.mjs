import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..");
const repositoryRoot = join(root, "..");
const backendRoutePath = join(
  repositoryRoot,
  "backend",
  "app",
  "api",
  "routes",
  "institutional_profile_intelligence_v2.py",
);
const backendProjectionPath = join(
  repositoryRoot,
  "backend",
  "app",
  "services",
  "public_trust_layer_v2",
  "institutional_source_projection.py",
);
const apiPath = join(root, "src", "lib", "public-trust-layer-api.ts");
const componentPath = join(
  root,
  "src",
  "components",
  "public-trust-layer",
  "InstitutionalProfilePresentation.tsx",
);
const api = readFileSync(apiPath, "utf8");
const component = readFileSync(componentPath, "utf8");
const backendRoute = readFileSync(backendRoutePath, "utf8");
const backendProjection = readFileSync(backendProjectionPath, "utf8");

for (const field of [
  "environment: string",
  "transport_type: string",
  "auth_mode: string",
  "source_node_state: string",
  "last_http_status: number | null",
  "last_test_at: string | null",
  "last_discovery_at: string | null",
]) {
  assert.ok(api.includes(field), `API contract missing ${field}`);
}

for (const label of [
  "environment",
  "Auth:",
  "Source node:",
  "Last IEC test:",
  "Last capability discovery:",
  "do not establish provider authority, licence validity, effective authorization, successful acquisition or operating effectiveness",
]) {
  assert.ok(component.includes(label), `Institutional Profile UI missing ${label}`);
}

assert.ok(
  component.includes('String(connection.environment).toUpperCase() === "TEST"'),
  "TEST environment must receive explicit warning styling",
);
assert.ok(
  component.includes('String(connection.auth_mode).toUpperCase() === "NONE"'),
  "NONE authentication mode must receive explicit warning styling",
);

for (const routeField of [
  "IECInstitutionalSystemConnectionModel.environment",
  "IECInstitutionalSystemConnectionModel.transport_type",
  "IECInstitutionalSystemConnectionModel.auth_mode",
  "IECInstitutionalSystemConnectionModel.last_http_status",
  "IECInstitutionalSystemConnectionModel.last_test_at",
  "IECInstitutionalSystemConnectionModel.last_discovery_at",
  "IECSourceNodeModel.state",
]) {
  assert.ok(backendRoute.includes(routeField), `Backend read projection missing ${routeField}`);
}

assert.ok(
  backendRoute.includes("safe_system_connection_projection"),
  "Backend route must pass system rows through the allow-list projection",
);
for (const forbidden of [
  '"base_url"',
  '"credential_reference"',
  '"declared_fields_json"',
  '"discovered_capabilities_json"',
  '"last_error_code"',
]) {
  assert.ok(!backendProjection.includes(forbidden), `Backend safe projection must omit ${forbidden}`);
}

for (const forbidden of [
  "connection.base_url",
  "connection.credential_reference",
  "connection.discovered_capabilities_json",
  "connection.declared_fields_json",
]) {
  assert.ok(!component.includes(forbidden), `Unsafe field must not be rendered: ${forbidden}`);
}

console.log(
  "PTL Operational Source Status regression: PASS (safe API allowlist, TEST/Auth-NONE labeling, source-state disclosure and no secret/config leakage)",
);
