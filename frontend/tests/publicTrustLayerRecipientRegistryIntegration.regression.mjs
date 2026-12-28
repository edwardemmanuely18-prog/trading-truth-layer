import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const read = (relative) => fs.readFileSync(path.join(process.cwd(), relative), "utf8");
const api = read("src/lib/public-trust-layer-api.ts");
const workspace = read("src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx");
const manager = read("src/components/public-trust-layer/RecipientRegistryManager.tsx");

assert(api.includes("listPTLRecipientRegistrations"), "typed registration list API must exist");
assert(api.includes("createPTLRecipientRegistration"), "registration creation API must exist");
assert(api.includes("verifyPTLRecipientRegistration"), "registration verification API must exist");
assert(api.includes("suspendPTLRecipientRegistration"), "registration suspension API must exist");
assert(api.includes("revokePTLRecipientRegistration"), "registration revocation API must exist");
assert(api.includes("/recipient-registry/registrations"), "workspace-scoped registry endpoint must be used");
assert(workspace.includes("RecipientRegistryManager"), "publication governance page must mount registry manager");
assert(!workspace.includes("Opaque recipient registry reference"), "legacy free-text reference label must be removed");
assert(workspace.includes('if (selectedDisclosure.audience_class === "INTERNAL_USER")'), "existing INTERNAL_USER branch must remain");
assert(workspace.includes("selectedInternalMember.user_id"), "existing workspace-member identity must remain bound to internal recipient delivery");
assert(workspace.includes("issuePTLRecipientGrant"), "existing internal and external grant issuance calls must remain");
assert(api.includes("recipient_user_id") && api.includes("recipient_reference"), "grant API contract must continue distinguishing internal user IDs from external references");
assert(workspace.includes("recipient_reference: externalReference"), "external grant must remain canonical-reference-bound");
assert(workspace.includes("hasValidRecipientSelection"), "existing grant eligibility guard must remain");
assert(manager.includes('registration.lifecycle_state === "PENDING_VERIFICATION" || registration.lifecycle_state === "VERIFIED"'), "selector must allow pending and verified registrations");
assert(manager.includes("registration.audience_class === audienceClass"), "selector must enforce exact audience match");
assert(manager.includes("onRegistrationSelectRef.current?.(selected)"), "selector must return the exact workspace registration to the grant approver");
assert(workspace.includes("recipient_identity_attested: true"), "external grant must submit approver attestation");
assert(workspace.includes("recipient_attestation_reason"), "external grant must submit an attestation reason");
assert(manager.includes("Supporting evidence exception review"), "standalone evidence review must remain an exception path");
assert(manager.includes("event_chain_integrity") && manager.includes("event_count"), "registry governance integrity metadata must be displayed");
assert(manager.includes("No manual or unverified-reference fallback"), "registry read failure must fail closed");

console.log("PTL Recipient Registry frontend integration regression: PASS (18 assertions)");