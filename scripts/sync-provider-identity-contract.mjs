#!/usr/bin/env node
'use strict';

import {
  existsSync,
  mkdirSync,
  readFileSync,
  writeFileSync,
} from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const repositoryRoot = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
);
const canonicalPath = path.join(
  repositoryRoot,
  'shared',
  'contracts',
  'provider_identity_catalogue.json',
);
const generatedPaths = [
  path.join(repositoryRoot, 'frontend', 'src', 'generated', 'provider_identity_catalogue.json'),
  path.join(repositoryRoot, 'backend', 'app', 'services', 'evidence_acquisition', 'provider_identity_catalogue.json'),
];
const capabilityCanonicalPath = path.join(
  repositoryRoot,
  'shared',
  'contracts',
  'provider_runtime_capability_catalogue.json',
);
const capabilityGeneratedPaths = [
  path.join(repositoryRoot, 'frontend', 'src', 'generated', 'provider_runtime_capability_catalogue.json'),
  path.join(repositoryRoot, 'backend', 'app', 'services', 'evidence_acquisition', 'provider_runtime_capability_catalogue.json'),
];
const checkOnly = process.argv.includes('--check');

if (!existsSync(canonicalPath)) {
  throw new Error(`Canonical TTL provider identity contract not found: ${canonicalPath}`);
}
if (!existsSync(capabilityCanonicalPath)) {
  throw new Error(`Canonical TTL provider runtime capability contract not found: ${capabilityCanonicalPath}`);
}

const canonical = readFileSync(canonicalPath);
const parsed = JSON.parse(canonical.toString('utf8'));
const capabilityCanonical = readFileSync(capabilityCanonicalPath);
const capabilityParsed = JSON.parse(capabilityCanonical.toString('utf8'));
if (
  capabilityParsed.contract_id !== 'ttl.provider-runtime-capability' ||
  capabilityParsed.schema_version !== 1 ||
  capabilityParsed.contract_version !== '1.0.0'
) {
  throw new Error('Unsupported TTL provider runtime capability contract.');
}
if (parsed.contract_id !== 'ttl.provider-identity' || parsed.schema_version !== 1 || parsed.contract_version !== '1.0.0') {
  throw new Error('Unsupported TTL provider identity contract.');
}

const stale = [];
for (const generatedPath of generatedPaths) {
  if (checkOnly) {
    if (!existsSync(generatedPath)) {
      stale.push(`missing: ${path.relative(repositoryRoot, generatedPath)}`);
      continue;
    }
    const generated = readFileSync(generatedPath);
    if (!canonical.equals(generated)) {
      stale.push(`stale: ${path.relative(repositoryRoot, generatedPath)}`);
    }
  } else {
    mkdirSync(path.dirname(generatedPath), { recursive: true });
    writeFileSync(generatedPath, canonical);
    process.stdout.write(`Generated ${path.relative(repositoryRoot, generatedPath)}\n`);
  }
}

for (const generatedPath of capabilityGeneratedPaths) {
  if (checkOnly) {
    if (!existsSync(generatedPath)) {
      stale.push(`missing: ${path.relative(repositoryRoot, generatedPath)}`);
      continue;
    }
    const generated = readFileSync(generatedPath);
    if (!capabilityCanonical.equals(generated)) {
      stale.push(`stale: ${path.relative(repositoryRoot, generatedPath)}`);
    }
  } else {
    mkdirSync(path.dirname(generatedPath), { recursive: true });
    writeFileSync(generatedPath, capabilityCanonical);
    process.stdout.write(`Generated ${path.relative(repositoryRoot, generatedPath)}\n`);
  }
}

if (checkOnly && stale.length) {
  throw new Error(
    `Provider identity/runtime capability contract mirrors are missing or stale:\n- ${stale.join('\n- ')}\nRun node scripts/sync-provider-identity-contract.mjs and commit all generated mirrors.`,
  );
}
if (checkOnly) {
  process.stdout.write('Backend and frontend provider identity mirrors match the canonical shared contract.\n');
}
