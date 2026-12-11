import {
  isIISAccessPurposeHeaderByteSafe,
  normalizeIISAccessPurposeHeaderValue,
  normalizeIISNarrativeText,
  normalizeIISQuestionItems,
} from "../src/lib/iis-text-integrity";
import { createIISAccessPurposeRecord, parseIISAccessPurposeRecord } from "../src/lib/iis-access-purpose-session";

function equal<T>(actual: T, expected: T, message: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${message}\nExpected: ${JSON.stringify(expected)}\nActual:   ${JSON.stringify(actual)}`);
  }
}

function truthy(value: unknown, message: string): void {
  if (!value) throw new Error(message);
}

// Narrative paragraphs remain inside one scalar value.
equal(
  normalizeIISNarrativeText("  First paragraph.\r\n\r\nSecond paragraph.  "),
  "First paragraph.\n\nSecond paragraph.",
  "Narrative normalization must preserve paragraph boundaries",
);

// A newline inside a question is preserved and never becomes another question.
const questions = normalizeIISQuestionItems([
  "Does IIS preserve the authority reference,\r\nissuing authority and effective date correctly?",
  "Does IIS enforce the approved jurisdiction?",
  "  ",
]);
equal(questions.length, 2, "Question normalization must preserve array cardinality");
equal(
  questions[0],
  "Does IIS preserve the authority reference,\nissuing authority and effective date correctly?",
  "Internal question line breaks must remain within the same record",
);
equal(questions[1], "Does IIS enforce the approved jurisdiction?", "Second question text must remain intact");

// The access-purpose header is made single-line before use by Fetch Headers.
const purpose = normalizeIISAccessPurposeHeaderValue("Review case records\r\nfor the approved purpose.\tNo external activity.");
equal(purpose, "Review case records for the approved purpose. No external activity.", "Header normalization must collapse line/control breaks to spaces");
truthy(!/[\r\n\u0000-\u001F\u007F]/.test(purpose), "Normalized header must contain no control characters");
truthy(isIISAccessPurposeHeaderByteSafe(purpose), "ASCII purpose must be ByteString-safe");
const requestHeaders = new Headers({ "X-IIS-Access-Purpose": purpose });
equal(requestHeaders.get("X-IIS-Access-Purpose"), purpose, "Normalized purpose must be accepted by Fetch Headers");
truthy(!isIISAccessPurposeHeaderByteSafe("Purpose with emoji 🔐"), "Unsupported multibyte header characters must be rejected clearly");

// Session storage keeps the user's editable draft but stores the applied header safely.
const originalDraft = "Review the case\r\nfor the approved purpose.";
const sessionRecord = createIISAccessPurposeRecord(7, 1, { kind: "case", id: "iis:case-1" }, originalDraft, originalDraft, 123);
equal(sessionRecord.draft, originalDraft, "The editable access-purpose draft must be preserved");
equal(sessionRecord.applied, "Review the case for the approved purpose.", "The applied access purpose must be stored as a safe single line");
const parsedRecord = parseIISAccessPurposeRecord(JSON.stringify(sessionRecord), { userId: 7, workspaceId: 1, scope: { kind: "case", id: "iis:case-1" } });
truthy(parsedRecord, "A normalized access-purpose session record must parse");
equal(parsedRecord?.draft, originalDraft, "Session hydration must preserve the original draft text");
equal(parsedRecord?.applied, "Review the case for the approved purpose.", "Session hydration must return the normalized applied purpose");

console.log("PASS: IIS text integrity regression tests");
