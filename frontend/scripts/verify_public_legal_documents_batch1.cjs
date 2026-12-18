#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { createRequire } = require('node:module');

const frontendRoot = path.resolve(process.argv[2] || process.cwd());
const srcRoot = path.join(frontendRoot, 'src');
const contentRoot = path.join(srcRoot, 'content', 'public-legal-documents');
const checks = [];
const errors = [];

function pass(label) {
  checks.push(label);
  process.stdout.write(`PASS ${label}\n`);
}

function fail(label) {
  errors.push(label);
  process.stderr.write(`FAIL ${label}\n`);
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function requireContains(source, value, label) {
  if (source.includes(value)) pass(label);
  else fail(`${label} — missing: ${value}`);
}

const requiredDocuments = [
  { key: 'terms_of_service', route: 'terms', folder: 'terms_of_service', file: 'draft-0.1.0.json', acceptance: 'AGREEMENT', contexts: ['registration'] },
  { key: 'privacy_notice', route: 'privacy', folder: 'privacy_notice', file: 'draft-0.1.0.json', acceptance: 'NONE', contexts: [] },
  { key: 'risk_disclosure', route: 'risk', folder: 'risk_disclosure', file: 'draft-0.1.0.json', acceptance: 'NONE', contexts: [] },
  { key: 'refund_policy', route: 'refund', folder: 'refund_policy', file: 'draft-0.1.0.json', acceptance: 'NONE', contexts: [] },
];

try {
  const hashManifestPath = path.join(contentRoot, 'content-hashes.json');
  const hashManifest = readJson(hashManifestPath);
  if (hashManifest.schema_version !== '1.0.0') throw new Error('Unsupported content hash manifest schema_version');
  pass('content hash manifest parses');

  for (const expected of requiredDocuments) {
    const contentPath = path.join(contentRoot, expected.folder, expected.file);
    const raw = fs.readFileSync(contentPath);
    const content = JSON.parse(raw.toString('utf8'));
    const computedHash = crypto.createHash('sha256').update(raw).digest('hex');
    const declaredHash = hashManifest.documents?.[expected.key];

    if (computedHash !== declaredHash) throw new Error(`${expected.key}: content SHA-256 mismatch`);
    if (content.documentKey !== expected.key) throw new Error(`${expected.key}: documentKey mismatch`);
    if (content.routePath !== `/${expected.route}`) throw new Error(`${expected.key}: routePath mismatch`);
    if (content.version !== '0.1.0' || content.lifecycleStatus !== 'DRAFT') throw new Error(`${expected.key}: expected draft version 0.1.0`);
    if (content.publishedAt !== null || content.effectiveAt !== null || content.lastUpdatedAt !== null) throw new Error(`${expected.key}: draft timestamps must remain unset`);
    if (content.approvalReference !== null || content.jurisdictionScope !== 'UNCONFIRMED') throw new Error(`${expected.key}: approval/jurisdiction must remain unconfirmed`);
    if (content.acceptanceType !== expected.acceptance) throw new Error(`${expected.key}: acceptanceType mismatch`);
    if (JSON.stringify(content.requiredContexts) !== JSON.stringify(expected.contexts)) throw new Error(`${expected.key}: requiredContexts mismatch`);
    if (content.sourceDisposition !== 'LEGACY_COPY_PRESERVED_NO_SUBSTANTIVE_LEGAL_REVISION') throw new Error(`${expected.key}: source disposition changed`);
    if (!Array.isArray(content.sections) || content.sections.length === 0) throw new Error(`${expected.key}: no content sections`);
    for (const section of content.sections) {
      if (!section.id || !section.title || !Array.isArray(section.blocks)) throw new Error(`${expected.key}: malformed section`);
    }
    pass(`${expected.key}: schema, draft lifecycle, acceptance policy and exact SHA-256`);

    const routePath = path.join(srcRoot, 'app', expected.route, 'page.tsx');
    const routeSource = fs.readFileSync(routePath, 'utf8');
    requireContains(routeSource, 'PublicLegalDocumentShell', `${expected.route} route uses shared legal shell`);
    requireContains(routeSource, 'createPublicLegalPageMetadata', `${expected.route} route exports route-specific metadata`);
  }

  const terms = readJson(path.join(contentRoot, 'terms_of_service', 'draft-0.1.0.json'));
  if (terms.sections.length !== 12) throw new Error(`Terms should retain 12 source sections; found ${terms.sections.length}`);
  requireContains(JSON.stringify(terms), 'Continued use of the platform after updates constitutes acceptance', 'legacy Terms update wording preserved for review');

  const privacy = readJson(path.join(contentRoot, 'privacy_notice', 'draft-0.1.0.json'));
  requireContains(JSON.stringify(privacy), 'Subscription and billing metadata', 'legacy Privacy data category preserved for later data-flow review');
  requireContains(JSON.stringify(privacy), 'Vercel (frontend hosting)', 'legacy Privacy provider reference preserved for verification');
  requireContains(JSON.stringify(privacy), 'Data may be retained as necessary', 'legacy Privacy retention statement preserved, not expanded');

  const risk = readJson(path.join(contentRoot, 'risk_disclosure', 'draft-0.1.0.json'));
  requireContains(JSON.stringify(risk), 'Platform outputs depend on the integrity, completeness, and accuracy', 'legacy Risk source-dependence wording preserved');

  const refund = readJson(path.join(contentRoot, 'refund_policy', 'draft-0.1.0.json'));
  requireContains(JSON.stringify(refund), 'fourteen (14) days', 'legacy fourteen-day refund statement preserved without changing commercial rules');

  const shellPath = path.join(srcRoot, 'components', 'public-documents', 'PublicLegalDocumentShell.tsx');
  const shell = fs.readFileSync(shellPath, 'utf8');
  for (const marker of [
    'Controlled draft — not approved or effective',
    'aria-label="Breadcrumb"',
    'aria-label="On this page"',
    'contentSha256',
    'Effective date',
    'Last updated',
    'mailto:support@tradingtruthlayer.com',
  ]) requireContains(shell, marker, `shared shell: ${marker}`);

  const metaHelper = fs.readFileSync(path.join(srcRoot, 'lib', 'public-legal-documents', 'metadata.ts'), 'utf8');
  requireContains(metaHelper, 'index: false', 'draft legal pages are noindex');
  requireContains(metaHelper, 'alternates: { canonical }', 'legal metadata includes route-specific canonical URLs');

  const pricingPath = path.join(srcRoot, 'app', 'pricing', 'page.tsx');
  const pricing = fs.readFileSync(pricingPath, 'utf8');
  const planBlock = pricing.split('const plans:')[1]?.split('export const metadata')[0] || '';
  const planNames = ['Sandbox', 'Starter', 'Pro', 'Growth', 'Business'];
  for (const name of planNames) requireContains(planBlock, `name: \"${name}\"`, `Pricing plan name retained: ${name}`);
  const originalDescriptions = [
    'Evaluate the complete historical verification workflow before moving into commercial production.',
    'Launch publicly verifiable trading records and establish an independently verifiable professional trading profile.',
    'Professional verification infrastructure with broker connectivity, synchronization workflows and institutional reporting for active traders.',
    'Collaborative verification infrastructure for organizations operating multiple users, automated workflows, external reviews and API-connected verification.',
    'Enterprise verification infrastructure for institutions, allocators, family offices, brokerages and organizations operating verification as mission-critical infrastructure.',
  ];
  for (const description of originalDescriptions) requireContains(planBlock, `description: \"${description}\"`, 'Pricing plan description retained');
  const pricingIntro = [
    'Trading Truth Layer is institutional verification infrastructure for traders, funds, allocators, auditors, brokers and verification organizations that require governed trading records, canonical evidence, public verification and institutional due diligence.',
    'Every subscription upgrades your verification infrastructure, governance capabilities, operational workflows and commercial capacity while preserving a single canonical verification record.',
    'All subscriptions are digital software services delivered through the Trading Truth Layer platform.',
  ];
  for (const paragraph of pricingIntro) requireContains(pricing, paragraph, 'Pricing introductory copy retained');

  const pricingValues = [
    "3 Verified Claims",
    "1,000 Historical Trades",
    "1 Workspace Member",
    "100 MB Evidence Storage",
    "Evidence Engine",
    "Claim Engine",
    "PDF Verification Engine",
    "Verification Ledger",
    "Workspace Core",
    "Historical Trade Verification",
    "Manual Evidence Collection",
    "Governed Claim Submission",
    "Verification Report Generation",
    "Workspace Evaluation Workflow",
    "Build governed trading evidence",
    "Import historical trading records",
    "Generate institutional PDF reports",
    "Evaluate Trading Truth Layer",
    "10 Verified Claims",
    "5,000 Historical Trades",
    "1 Workspace Member",
    "500 MB Evidence Storage",
    "Public Verification Engine",
    "Verification Registry",
    "Trust Directory",
    "Evidence Publishing",
    "Governance Engine",
    "Everything included in Sandbox",
    "Public Verification Workflow",
    "Public Trust Profile",
    "Public Verification Sharing",
    "Trust Publishing",
    "Publish public verification records",
    "Share public verification links",
    "Build a public trust profile",
    "Operate verified trading claims",
    "50 Verified Claims",
    "50,000 Historical Trades",
    "1 Workspace Member",
    "2 GB Evidence Storage",
    "Broker Connector Framework",
    "Synchronization Engine",
    "Verification Intelligence",
    "Institutional Reporting",
    "Verification Network",
    "Everything included in Starter",
    "Broker Synchronization Workflow",
    "Continuous Verification",
    "Institutional Verification",
    "Trust Intelligence",
    "Connect supported brokers",
    "Synchronize historical broker activity",
    "Maintain continuously verified evidence",
    "Generate institutional verification reports",
    "200 Verified Claims",
    "250,000 Historical Trades",
    "25 Workspace Members",
    "10 GB Evidence Storage",
    "Continuous Sync Engine",
    "Automation Engine",
    "API Gateway",
    "Evidence Analytics",
    "Multi-user Governance",
    "Everything included in Pro",
    "Team Verification",
    "External Review Workflow",
    "Automation Workflow",
    "API Integration",
    "Operate collaborative verification teams",
    "Automate verification workflows",
    "Run external review workflows",
    "Integrate TTL into operational infrastructure",
    "1,000 Verified Claims",
    "1,000,000 Historical Trades",
    "250 Workspace Members",
    "50 GB Evidence Storage",
    "Enterprise Governance",
    "Allocator Infrastructure",
    "Institutional APIs",
    "Compliance Framework",
    "Priority Processing",
    "Everything included in Growth",
    "Institutional Governance",
    "Allocator Due Diligence",
    "Enterprise Verification",
    "Enterprise Compliance",
    "Operate institutional governance",
    "Produce allocator due diligence packages",
    "Deliver enterprise verification infrastructure",
    "Support institutional audit operations",
  ];  for (const value of pricingValues) requireContains(pricing, value, `Pricing baseline retained: ${value}`);
  requireContains(pricing, 'href="/register"', 'Pricing provides only a generic account-registration next action');
  requireContains(pricing, 'mailto:support@tradingtruthlayer.com', 'Pricing provides institutional enquiry email action');

  const forbiddenPricingIntegrations = ['Paddle', 'Stripe', '/checkout', 'useWorkspaceEntitlements', 'usePlan'];
  for (const forbidden of forbiddenPricingIntegrations) {
    if (pricing.includes(forbidden)) fail(`Pricing must not integrate checkout/provider/entitlement logic: ${forbidden}`);
  }
  if (errors.length === 0) pass('Pricing contains no checkout, provider or entitlement integration');

  let ts;
  try {
    const projectRequire = createRequire(path.join(frontendRoot, 'package.json'));
    ts = projectRequire('typescript');
  } catch {
    try { ts = require('/opt/nvm/versions/node/v22.16.0/lib/node_modules/typescript'); } catch { ts = null; }
  }

  if (ts) {
    const changedTs = [
      'app/terms/page.tsx', 'app/privacy/page.tsx', 'app/risk/page.tsx', 'app/refund/page.tsx', 'app/pricing/page.tsx',
      'components/public-documents/PublicLegalDocumentShell.tsx',
      'lib/public-legal-documents/types.ts', 'lib/public-legal-documents/registry.ts', 'lib/public-legal-documents/metadata.ts',
    ];
    for (const relative of changedTs) {
      const file = path.join(srcRoot, relative);
      const source = fs.readFileSync(file, 'utf8');
      const result = ts.transpileModule(source, {
        fileName: file,
        reportDiagnostics: true,
        compilerOptions: {
          target: ts.ScriptTarget.ES2020,
          module: ts.ModuleKind.ESNext,
          moduleResolution: ts.ModuleResolutionKind.Bundler,
          jsx: ts.JsxEmit.ReactJSX,
          resolveJsonModule: true,
        },
      });
      const syntaxErrors = (result.diagnostics || []).filter((diagnostic) => diagnostic.category === ts.DiagnosticCategory.Error);
      if (syntaxErrors.length) {
        const details = syntaxErrors.map((diagnostic) => ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n')).join('; ');
        throw new Error(`${relative}: TypeScript syntax diagnostics: ${details}`);
      }
    }
    pass(`TypeScript/TSX syntax transpilation: ${changedTs.length} files`);
  } else {
    process.stdout.write('SKIP TypeScript syntax transpilation: TypeScript package not found\n');
  }

  if (errors.length) {
    process.stderr.write(`\nFAILED ${errors.length} check(s), PASSED ${checks.length}\n`);
    process.exitCode = 1;
  } else {
    process.stdout.write(`\nVERIFICATION RESULT: PASS (${checks.length} checks)\n`);
  }
} catch (error) {
  process.stderr.write(`FATAL: ${error.stack || error.message || String(error)}\n`);
  process.exitCode = 2;
}
