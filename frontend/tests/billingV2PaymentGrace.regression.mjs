import fs from "node:fs";
import path from "node:path";

const contract = fs.readFileSync(path.join(process.cwd(), "src/lib/billing-v2-contracts.ts"), "utf8");
const consoleSource = fs.readFileSync(path.join(process.cwd(), "src/components/billing/WorkspaceBillingConsole.tsx"), "utf8");
if (!contract.includes("grace_period_ends_at?: string | null")) throw new Error("BillingSubscriptionV2 must expose the grace deadline.");
if (!consoleSource.includes('subscriptionStatus === "past_due"')) throw new Error("Past-due subscription state must be surfaced.");
if (!consoleSource.includes("Entitlement availability is determined by the server-side billing state and effective grants.")) throw new Error("The UI must not claim entitlement access independently of server-side state.");
console.log("Billing V2 payment-grace UI regression passed.");
