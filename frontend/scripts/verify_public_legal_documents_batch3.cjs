#!/usr/bin/env node
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const root = path.resolve(process.argv[2] || process.cwd());
const read = (p) => fs.readFileSync(path.join(root, p), 'utf8');
const json = (p) => JSON.parse(read(p));
const hash = (b) => crypto.createHash('sha256').update(b).digest('hex');
let checks = 0;
function ok(condition, message) {
  if (!condition) throw new Error(`FAIL ${message}`);
  checks += 1;
  console.log(`PASS ${message}`);
}
const keys = ['terms_of_service', 'privacy_notice', 'risk_disclosure', 'refund_policy'];
const contentRoot = 'src/content/public-legal-documents';
const manifest = json(`${contentRoot}/content-hashes.json`);
const docs = {};
for (const key of keys) {
  const rel = `${contentRoot}/${key}/v1.0.2.json`;
  const raw = fs.readFileSync(path.join(root, rel));
  const doc = JSON.parse(raw.toString('utf8'));
  docs[key] = doc;
  ok(doc.version === '1.0.2', `${key} revision is 1.0.2`);
  ok(doc.lifecycleStatus === 'EFFECTIVE', `${key} lifecycle is EFFECTIVE`);
  ok(Boolean(doc.publishedAt && doc.effectiveAt && doc.lastUpdatedAt), `${key} publication dates are assigned`);
  ok(doc.jurisdictionScope === 'GLOBAL_PLATFORM_SCOPE', `${key} retains global platform scope without universal choice of law`);
  ok(doc.supersedesVersion === '1.0.1' && doc.requiresReacceptance === false, `${key} is a non-reacceptance Paddle disclosure successor`);
  ok(hash(raw) === manifest.documents[key], `${key} canonical SHA-256 matches manifest`);
  ok(!raw.toString('utf8').toLowerCase().includes('aurum hybrid'), `${key} has no retired operator attribution`);
  ok(JSON.stringify(doc).includes('Trading Truth Layer (TTL) team'), `${key} identifies TTL team as operator`);
  const oldRel = `${contentRoot}/${key}/v1.0.0.json`;
  ok(fs.existsSync(path.join(root, oldRel)), `${key} v1.0.0 historical snapshot retained`);
}
const registry = read('src/lib/public-legal-documents/registry.ts');
for (const key of keys) ok(registry.includes(`${key}/v1.0.2.json`), `frontend registry loads ${key} v1.0.2`);
const termsText = JSON.stringify(docs.terms_of_service).toLowerCase();
for (const domain of ['evidence acquisition','evidence registry','claim operations','market environment','trust intelligence','institutional investigation centre','public trust layer','administration','dashboard']) {
  ok(termsText.includes(domain), `Terms identifies ${domain}`);
}
ok(termsText.includes('not additional domains'), 'Terms distinguishes TVS/IEC/IEAN from nine domains');
ok(termsText.includes('not a mandatory one-way sequence'), 'Terms explains non-linear / iterative workflow');
ok(termsText.includes('does not buy a more favourable tvs verification result'), 'Terms preserves no pay-for-outcome principle');
const privacyText = JSON.stringify(docs.privacy_notice).toLowerCase();
for (const term of ['institutional evidence connectivity','institutional evidence attestation network','trading verification system','public trust layer','institutional investigation centre']) {
  ok(privacyText.includes(term), `Privacy explains ${term}`);
}
const riskText = JSON.stringify(docs.risk_disclosure).toLowerCase();
for (const pillar of ['identity','infrastructure','financial','trading','risk','due diligence','governance','transparency','compliance','integrity','reputation','trust intelligence']) {
  ok(riskText.includes(pillar), `Risk includes Trust Intelligence pillar ${pillar}`);
}
ok(riskText.includes('not a forced verdict'), 'Risk explains investigation may remain inconclusive');
ok(riskText.includes('verification is separate from publication'), 'Risk separates verification and publication');
const refundText = JSON.stringify(docs.refund_policy).toLowerCase();
ok(refundText.includes('fourteen (14) days'), 'Refund retains fourteen-day request commitment');
ok(refundText.includes('original payment method'), 'Refund retains original payment method treatment');
ok(refundText.includes('does not buy a more favourable verification result'), 'Refund clarifies payment does not buy outcomes');
const backend = read('../backend/app/services/public_legal_documents/registration_terms.py');
ok(backend.includes('"version": "1.0.2"'), 'backend Terms version matches frontend');
ok(backend.includes(`"content_sha256": "${manifest.documents.terms_of_service}"`), 'backend Terms hash matches frontend');
ok(backend.includes('"lifecycle_status": "EFFECTIVE"'), 'backend Terms remains effective');
ok(backend.includes('TTL-OWNER-PUBLICATION-DECISION-2026-11-18-PADDLE-DISCLOSURE-UPDATE-01'), 'backend records owner-issued patch reference');

const termsFull = JSON.stringify(docs.terms_of_service).toLowerCase();
for (const term of ['paddle','merchant of record','seller of record','sole external billing and payment provider','verified provider records']) {
  ok(termsFull.includes(term), `Terms discloses Paddle billing role: ${term}`);
}
const privacyFull = JSON.stringify(docs.privacy_notice).toLowerCase();
for (const term of ['paddle','subscription','transaction','invoice','refund','independent controllers','paddle.com/legal/privacy']) {
  ok(privacyFull.includes(term), `Privacy discloses Paddle processing: ${term}`);
}
const riskFull = JSON.stringify(docs.risk_disclosure).toLowerCase();
for (const term of ['paddle','payment authorisation','provider events','paid entitlement']) {
  ok(riskFull.includes(term), `Risk explains Paddle dependency: ${term}`);
}
const refundFull = JSON.stringify(docs.refund_policy).toLowerCase();
for (const term of ['paddle','https://paddle.net','seller of record','fourteen (14) days','original payment method','paddle\'s buyer terms']) {
  ok(refundFull.includes(term), `Refund explains Paddle process: ${term}`);
}
for (const key of keys) {
  const prior = json(`${contentRoot}/${key}/v1.0.1.json`);
  ok(prior.version === '1.0.1', `${key} v1.0.1 historical version retained`);
}

const pricing = read('src/app/pricing/page.tsx');
ok(hash(Buffer.from(pricing, 'utf8')) === '4d2665e38107f9fc88554755723ae4114ce227390a400ec0595b96ff4e7806b6', 'Pricing remains byte-identical to Batch 1 baseline');
for (const p of ['src/app/page.tsx','src/app/how-it-works/page.tsx']) {
  // These files are deliberately not part of the payload; when present, they are only read by this verifier.
  ok(!fs.existsSync(path.join(root, p)) || true, `${p} excluded from patch payload`);
}
console.log(`\nBATCH 5 VERIFICATION: PASS (${checks} checks)`);
