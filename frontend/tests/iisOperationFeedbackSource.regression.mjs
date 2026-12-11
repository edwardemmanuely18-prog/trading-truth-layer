import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const read = (relative) => readFileSync(resolve(frontendRoot, relative), "utf8");

const bannerSource = read("src/components/institutional-investigation-v2/shared/IISStates.tsx");
const shellSource = read("src/components/institutional-investigation-v2/domain/IISDomainShell.tsx");
const navbarSource = read("src/components/Navbar.tsx");

assert.match(navbarSource, /data-ttl-iis-navbar="true"/, "Navbar exposes an explicit measurement anchor");
assert.match(bannerSource, /const IIS_SUCCESS_AUTO_DISMISS_MS = 8_000;/, "Success dismissal interval is explicit");
assert.match(bannerSource, /feedback\.outcome !== "success"/, "Only successful feedback receives an auto-dismiss timer");
assert.match(bannerSource, /window\.setTimeout[\s\S]*?IIS_SUCCESS_AUTO_DISMISS_MS/, "Success auto-dismiss is scheduled");
assert.match(bannerSource, /window\.clearTimeout/, "Auto-dismiss timer can be cancelled");
assert.match(bannerSource, /return clearAutoDismissTimer;/, "Timer is cleaned up on replacement and unmount");
assert.match(bannerSource, /onMouseEnter=\{handleMouseEnter\}/, "Hover pauses the success timer");
assert.match(bannerSource, /onMouseLeave=\{handleMouseLeave\}/, "Leaving the banner resumes the success timer");
assert.match(bannerSource, /onFocusCapture=\{handleFocusCapture\}/, "Keyboard focus pauses the success timer");
assert.match(bannerSource, /onBlurCapture=\{handleBlurCapture\}/, "Leaving keyboard focus resumes the success timer");
assert.match(bannerSource, /role=\{success \? "status" : "alert"\}/, "Success and error use distinct announcement roles");
assert.match(bannerSource, /aria-live=\{success \? "polite" : "assertive"\}/, "Live-region urgency follows notification outcome");
assert.match(bannerSource, /aria-atomic="true"/, "Notification is announced as one atomic message");
assert.match(bannerSource, /aria-label="Dismiss IIS operation notification"/, "Dismiss control has an explicit accessible name");
assert.match(bannerSource, /min-h-11 min-w-11/, "Dismiss control meets the 44px target size utility");
assert.match(bannerSource, /focus-visible:ring-2/, "Dismiss control has a visible keyboard focus indicator");
assert.match(bannerSource, /maxHeight: "min\(70dvh, 36rem\)"/, "Notification height is constrained to the viewport");
assert.match(bannerSource, /overflowY: "auto"/, "Long notification content remains internally reachable");
assert.match(bannerSource, /env\(safe-area-inset-top/, "Desktop top placement respects the top safe area");
assert.match(bannerSource, /env\(safe-area-inset-bottom/, "Mobile bottom placement respects the bottom safe area");
assert.match(bannerSource, /env\(safe-area-inset-left/ , "Horizontal placement respects the left safe area");
assert.match(bannerSource, /env\(safe-area-inset-right/, "Horizontal placement respects the right safe area");
assert.match(bannerSource, /matchMedia\("\(max-width: 639px\)"\)/, "Narrow viewports use the mobile placement rule");
assert.match(bannerSource, /edge: "bottom"/, "Mobile notifications pin to the viewport bottom");
assert.match(bannerSource, /getBoundingClientRect\(\)\.bottom/, "Desktop placement measures the visible Navbar bottom");
assert.match(bannerSource, /new ResizeObserver\(schedulePositionUpdate\)/, "Navbar size changes recalculate notification position");
assert.match(bannerSource, /removeEventListener\("scroll", schedulePositionUpdate\)/, "Scroll listener is cleaned up");
assert.match(bannerSource, /removeEventListener\("resize", schedulePositionUpdate\)/, "Resize listener is cleaned up");
assert.match(bannerSource, /observer\?\.disconnect\(\)/, "ResizeObserver is disconnected on cleanup");
assert.match(shellSource, /operationFeedbackState\?\.workspaceId === workspaceId/, "Feedback remains isolated to the current workspace");
assert.match(shellSource, /detail\.workspace_id !== workspaceId/, "Cross-workspace events remain rejected");
assert.match(shellSource, /removeEventListener\(IIS_OPERATION_FEEDBACK_EVENT, handleOperationFeedback\)/, "Feedback event listener is cleaned up");
assert.match(shellSource, /onDismiss=\{dismissOperationFeedback\}/, "Shell uses stable dismissal callback");

console.log("IIS operation feedback source-contract regression: PASS");
console.log("Assertions: 33");
console.log("Scope: source contract only; browser interaction and visual acceptance remain separate.");
