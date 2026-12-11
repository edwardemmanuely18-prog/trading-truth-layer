import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const componentPath = path.join(
  frontendRoot,
  "src/components/public-trust-layer/ProfileFoundationWorkspace.tsx",
);
const component = fs.readFileSync(componentPath, "utf8");

function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
}

const headerStart = component.indexOf("<header");
const headerEnd = component.indexOf("</header>", headerStart);
check(headerStart >= 0 && headerEnd > headerStart, "profile foundation header is present");
const header = component.slice(headerStart, headerEnd);
check(!header.includes("PTLOperationPendingGate"), "New subject form-opening action is not hidden by the operation gate");
check(/aria-expanded=\{newSubjectOpen\}/.test(header), "New subject control exposes its expanded state");
check(/aria-controls="ptl-new-subject-form"/.test(header), "New subject control identifies the form it opens");
check(/onClick=\{\(\) => setNewSubjectOpen\(true\)\}/.test(header), "New subject click explicitly opens the form");

const formStart = component.indexOf("{newSubjectOpen ? (");
const formEnd = component.indexOf('\n\n      <div className="grid gap-5 xl:grid-cols-', formStart);
check(formStart >= 0 && formEnd > formStart, "conditional new-subject form block is present");
const formBlock = component.slice(formStart, formEnd);
const firstFormChild = formBlock.split("\n").slice(1).map((line) => line.trim()).find(Boolean) ?? "";
check(!firstFormChild.startsWith("<PTLOperationPendingGate"), "the whole subject form is not hidden by the operation gate");
check(/<div ref=\{newSubjectFormRef\} id="ptl-new-subject-form"/.test(formBlock), "opened form has a stable scroll and accessibility target");
check(/<form onSubmit=\{submitNewSubject\}/.test(formBlock), "subject creation retains its existing submit workflow");
check(/onClick=\{\(\) => setNewSubjectOpen\(false\)\}[^>]*>Cancel/.test(formBlock), "Cancel still closes the form");
check(/<PTLOperationPendingGate workspaceId=\{workspaceId\} operationLabel="Profile subject creation">\s*<button type="submit"/s.test(formBlock), "the operation gate remains on the actual create-subject mutation control");
check((formBlock.match(/PTLOperationPendingGate/g) ?? []).length === 2, "exactly one operation gate wraps the submit control");

check(component.includes("useRef<HTMLDivElement | null>(null)"), "form scrolling uses a typed element ref");
check(/if \(!newSubjectOpen\) return;\s*newSubjectFormRef\.current\?\.scrollIntoView\(\{ behavior: "smooth", block: "start" \}\);/s.test(component), "opening the form scrolls it into view");
check(component.includes("createPTLLinkedInstitutionSubject"), "IEC-linked institution creation path is preserved");
check(component.includes("createPTLSubject(workspaceId, subjectPayload)"), "ordinary subject creation path is preserved");
check(component.includes('setNotice(created.iec_institutional_profile_id'), "existing creation success feedback is preserved");

console.log("PTL New Subject Interaction regression: PASS (16 assertions)");
