# TTL Windows Agent — Customer Release Procedure

## Release boundary

Only a published, Authenticode-signed versioned release is a customer download.
Artifacts from ordinary branch builds are internal test artifacts and must not
be distributed to customers.

## One-time repository setup

Configure these GitHub Actions repository secrets before creating a customer tag:

- `TTL_WINDOWS_SIGNING_CERTIFICATE_BASE64`: the Base64-encoded PKCS#12/PFX
  code-signing certificate issued to Trading Truth Layer.
- `TTL_WINDOWS_SIGNING_CERTIFICATE_PASSWORD`: the private-key password for
  that PFX file.

The private key must be an approved Windows code-signing certificate. Never
commit the PFX, its password, the Base64 value, or any private-key material to
the repository or an Actions artifact.

## Release build

1. Confirm the Agent tests, backend contract tests and frontend typecheck pass.
2. Confirm the Agent version in `pyproject.toml` is the intended release version.
3. Create and push a version tag using the exact format `ttl-agent-vX.Y.Z`,
   for example `ttl-agent-v1.0.0`.
4. GitHub Actions builds and tests `TTLWindowsAgent.exe`, creates the x64
   Windows installer, Authenticode-signs both binaries, verifies both
   signatures, and generates a SHA-256 checksum manifest.
5. The workflow creates a **draft** GitHub release containing:
   - `TTLWindowsAgent-Setup-x64.exe`
   - `TTLWindowsAgent-Setup-x64.exe.sha256`
   - `BUILD-TYPE.txt`

## Publication gate

Before publishing the draft release, confirm:

- `BUILD-TYPE.txt` contains exactly `signed-release`.
- Both the executable and installer pass Authenticode verification.
- The checksum manifest names the stable installer filename and its SHA-256
  digest matches the installer.
- The release tag and displayed version are correct.
- The installer has been tested on a clean supported Windows 10/11 x64
  computer, including installation, launch, activation, approval, and clean
  uninstall.

Only then publish the GitHub draft release. The TTL Windows Agent page discovers
published non-draft `ttl-agent-v*` releases and exposes the installer only when
the signed-release marker and checksum manifest are valid.

## Internal builds

Branch and workflow-dispatch builds are labeled
`unsigned-internal-test`. They are for engineering validation only and must
never be used as customer downloads.
