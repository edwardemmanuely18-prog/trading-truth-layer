# LPC-03B — Supervised Worker Process Host

- Status: Implementation slice
- Date: 2027-01-01
- Base: main after LPC-03A merge (61fc15e33529b993725d40e9d00fc51a12ec24a4)
- Change class: Additive local runtime primitive and process-level regression tests
- Provider activation: None
- Production impact: None

## 1. Purpose

LPC-03B builds the one-shot worker process host on top of LPC-03A's versioned
JSON-lines contract. It gives later platform adapters a bounded lifecycle
primitive without adding a second device identity, cloud command channel,
credential authority or provider catalogue.

## 2. Launch authority

A worker is launched only from host-supplied WorkerLaunchSpec configuration.
The provider manifest is not allowed to supply an executable, arguments,
interpreter flags, package paths or environment overrides. The host checks:

- Canonical provider identifier and operation allowlist.
- Absolute package-root and runtime paths.
- Runtime and entrypoint SHA-256 values immediately before spawn.
- A relative entrypoint with no traversal and no symlink components.
- A small interpreter-flag allowlist and a small environment-key allowlist.
- Bounded execution timeout, concurrency and queued-request count.

The host does not automatically register manifests. The caller that constructs
the launch specification must already have an independent trusted registration
decision. That decision is not provided by LPC-03B.

## 3. IPC and response handling

Each request starts a fresh process with stdin, stdout and stderr connected to
private pipes. No shell is invoked and no TCP/HTTP/WebSocket listener is
created.

One validated JSON-lines request is written to stdin. Exactly one bounded,
schema-validated response is accepted from stdout. The request UUID, provider
identifier and operation must match. Raw credential-like fields are rejected
by the shared protocol validator. A worker cannot self-assert the verified
flag; this host rejects such a response. stderr is drained to avoid pipe
deadlock but is not persisted, returned or logged.

Order placement, order modification/cancellation, transfers, withdrawals,
shell commands and arbitrary command dispatch remain outside the protocol
allowlist.

## 4. Lifecycle and diagnostics

- A semaphore bounds active workers and a separate queue limit bounds waiting
  requests.
- One deadline covers spawn, stdin drain, response, stderr drain and process
  exit.
- Timeout, cancellation, malformed/oversized output, correlation mismatch and
  non-zero exit lead to process termination and cleanup.
- LPC-03E now assigns Windows workers to a per-worker Job Object before
  resuming their suspended primary thread. The Job Object kills descendants
  on close and applies process-count, memory and CPU-time limits. Non-Windows
  production worker launch fails closed until a signed sandbox helper exists.
  POSIX process groups are test-only cleanup, not a production sandbox.
- WorkerHostHealth reports readiness, registered/active/queued counts,
  concurrency and queue limits, success/failure counts, timestamps and a
  sanitized error code. Worker stdout/stderr contents and credentials are not
  included.

## 5. Explicit isolation limitations

**Worker isolation remains incomplete.** LPC-03E adds Windows Job Object
process-tree cleanup and resource limits, but not restricted tokens,
AppContainer, filesystem/network policy or a macOS signed sandbox helper.
Non-Windows production worker execution is blocked until that helper is
provisioned and validated. These controls do not replace a full platform
security review.

Hash checks detect post-registration file changes but do not authenticate the
publisher and cannot fully eliminate TOCTOU if package or runtime directories
are writable by an attacker. Those locations must be protected by the future
installer and platform ACL policy. Ed25519 signature verification, trust-anchor
rotation, installer/package management and signed release are not part of this
slice.

For these reasons the worker host is not wired to any production provider,
cloud command, local network listener or user-facing connection path.

## 6. Validation

The LPC shared-core workflow runs the package regression suite on Python 3.11
and 3.12. Process-level tests cover successful correlated exchange, provider
and operation rejection, integrity mismatch, symlink rejection, timeout,
non-zero exit, malformed/no/oversized response, multiple response frames,
worker self-verification rejection, stderr non-disclosure, queue limits,
cancellation and shutdown.


## 7. LPC-03E update — package trust and launch gate

The follow-on LPC-03E slice adds a detached Ed25519 manifest verifier, a
trust-anchor model with active, verify-only and revoked states, archive digest
verification, bounded ZIP extraction, traversal/symlink/special-file rejection,
immutable version directories, protected install paths, atomic activation and
rollback pointers. The worker host revalidates the signed manifest, package
archive and every installed file before launch; a missing trust store or
revoked key fails closed.

This is an implementation primitive, not a customer update service. Trusted
key provisioning, authenticated trust-store rotation/revocation distribution,
signed installer delivery, Windows restricted execution and the macOS
sandboxed helper remain outstanding acceptance work.
