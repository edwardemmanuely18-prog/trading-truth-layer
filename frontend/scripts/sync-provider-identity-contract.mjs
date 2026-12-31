#!/usr/bin/env node
'use strict';

import { mkdirSync, readFileSync, writeFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const sourcePath = path.resolve(frontendRoot, '..', 'shared', 'contracts', 'provider_identity_catalogue.json');
const generatedPath = path.resolve(frontendRoot, 'src', 'generated', 'provider_identity_catalogue.json');
const checkOnly = process.argv.includes('--check');

if (!existsSync(sourcePath)) {
  throw new Error(`Canonical TTL provider identity contract not found: ${sourcePath}`);
}

const source = readFileSync(sourcePath);
const parsed = JSON.parse(source.toString('utf8'));
if (parsed.contract_id !== 'ttl.provider-identity' || parsed.schema_version !== 1) {
  throw new Error('Unsupported TTL provider identity contract.');
}

if (checkOnly) {
  if (!existsSync(generatedPath)) {
    throw new Error('Generated frontend provider identity mirror is missing. Run npm run sync:provider-identity-contract.');
  }
  const generated = readFileSync(generatedPath);
  if (!source.equals(generated)) {
    throw new Error('Generated frontend provider identity mirror is stale. Run npm run sync:provider-identity-contract and commit the updated mirror.');
  }
  process.stdout.write('Frontend provider identity mirror matches the canonical shared contract.\n');
} else {
  mkdirSync(path.dirname(generatedPath), { recursive: true });
  writeFileSync(generatedPath, source);
  process.stdout.write('Generated frontend provider identity mirror from shared/contracts/provider_identity_catalogue.json.\n');
}
