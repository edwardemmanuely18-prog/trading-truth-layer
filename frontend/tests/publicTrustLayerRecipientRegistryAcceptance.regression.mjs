import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const read = (relative) => readFileSync(resolve(process.cwd(), relative), "utf8");
const manager = read("src/components/public-trust-layer/RecipientRegistryManager.tsx");
const workspace = read("src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx");

let passed = 0;
function check(label, condition) {
  assert.ok(condition, label);
  passed += 1;
  console.log(`PASS | ${label}`);
}

const refreshStart = manager.indexOf("const refresh = useCallback(async () => {");
const fetchCall = manager.indexOf("await listPTLRecipientRegistrations(workspaceId)", refreshStart);
const refreshBlock = manager.slice(refreshStart, fetchCall);

check(
  "Refresh marks the registry unavailable before issuing the list request",
  refreshStart >= 0 && fetchCall > refreshStart && refreshBlock.includes("setRegistryAvailable(false)")
);
check(
  "Refresh clears stale registration rows before issuing the list request",
  refreshBlock.includes("setRegistrations([])")
);
check(
  "Refresh clears a previously selected external recipient before issuing the list request",
  refreshBlock.includes('onChangeRef.current("")')
);
check(
  "Registry load errors distinguish an unknown registration count from an empty register",
  manager.includes("registration count is unknown; this does not mean the registry is empty.")
);
check(
  "Generic Internal Server Error responses are replaced with actionable unavailable-state guidance",
  manager.includes("/^internal server error$/i.test(message)")
    && manager.includes("Confirm that the Recipient Registry schema and runtime role permissions")
);
check(
  "The management heading reports an unavailable count instead of displaying zero on failure",
  /:\s*loadError\s*\?\s*"Registration count unavailable"/.test(manager)
    && manager.includes("Recipient Registry management \u00b7 {registrationCountLabel}")
);
check(
  "Recipient selection is cleared when the registry is unavailable or the entry is no longer eligible",
  manager.includes('!registryAvailable || !eligible.some((registration) => registration.recipient_reference === value)')
    && manager.includes('onChangeRef.current("")')
);
check(
  "The manual canonical-reference helper is removed",
  !workspace.includes("Enter the exact canonical PTLR reference:")
    && !workspace.includes("Enter a canonical PTLR reference containing exactly 24 hexadecimal characters")
);
check(
  "External grants select a pending or verified registration matching the disclosure audience",
  manager.includes('registration.lifecycle_state === "PENDING_VERIFICATION" || registration.lifecycle_state === "VERIFIED"')
    && manager.includes("registration.audience_class === audienceClass")
    && manager.includes("Registered institutional recipient")
);
check(
  "External grants capture explicit approver attestation and a reason",
  workspace.includes("recipientIdentityAttested")
    && workspace.includes("recipientAttestationReason")
    && workspace.includes("I attest that I have independently checked the legal identity")
);
check(
  "The approver attestation is submitted on every external grant request",
  workspace.includes("recipient_identity_attested: true")
    && workspace.includes("recipient_attestation_reason: recipientAttestationReason.trim()")
);
check(
  "Existing INTERNAL_USER member grant binding remains unchanged",
  workspace.includes('selectedDisclosure.audience_class === "INTERNAL_USER"')
    && workspace.includes("recipient_user_id: selectedInternalMember.user_id")
    && workspace.includes("TTL-INTERNAL-USER:")
);
check(
  "External recipient grants continue to submit only the selected canonical registry reference",
  workspace.includes("recipient_reference: externalReference")
    && workspace.includes("const externalReference = recipientReference.trim().toUpperCase()")
);
check(
  "Recipient selector remains disabled while registry access is unavailable or loading",
  manager.includes("disabled={!registryAvailable || loading || !audienceClass || audienceClass === \"INTERNAL_USER\"}")
);

console.log(`PTL Recipient Registry unavailable-state acceptance regression: PASS (${passed} assertions)`);