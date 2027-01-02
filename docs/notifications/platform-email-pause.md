# Notifications V2 — platform-wide workspace email pause

## Effective policy
- Workspace-generated email notifications are disabled platform-wide.
- In-app inbox notifications continue under existing workspace and member policy.
- The workspace email permission is set to disabled for all current workspace policy rows.
- Recipient-level email preferences and explicit consent records are preserved.
- Authentication, verification, and password-recovery email paths are not gated by this policy.
- The email outbox is not replayed on a later re-enable. Existing active email work is suppressed with reason `PLATFORM_EMAIL_PAUSED`.

## Enforcement
A singleton platform delivery policy is authoritative. The workspace notification policy API reads the effective email permission and rejects attempts to enable it while the platform pause is active. The enqueue SECURITY DEFINER function persists in-app inbox rows but omits email outbox rows. The claim function returns no work when the pause is active.

## Re-enable procedure
Do not simply flip the singleton while leaving workspaces disabled. A future controlled re-enable should include quota and rate-limit controls, approved recipient consent, a rollout plan, and explicit workspace-level permission changes. Previously suppressed deliveries are not replayed.

## Render deployment
Use the existing Free API service and its automatic deployment from `main`. Do not provision a dedicated paid dispatcher worker for this pause.
