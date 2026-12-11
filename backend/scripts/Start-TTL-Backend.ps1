[CmdletBinding()]
param(
    [string]$ProjectRoot = 'C:\PROJECTS\trading-truth-layer',
    [int]$BackendPort = 8001,
    [string[]]$UvicornArguments = @('app.main:app', '--reload', '--port', '8001')
)

$ErrorActionPreference = 'Stop'

# Canonical TTL normal-backend entrypoint.
# The PowerShell command proxy forwards the user's ordinary `uvicorn app.main:app ...`
# command here. This script loads the existing user-scoped DPAPI credentials, then
# delegates process/database selection to the approved TTL Database Target Router.
# It never reads or edits backend/.env, and does not create, rotate, or revoke credentials.

$Backend = Join-Path $ProjectRoot 'backend'
$Downloads = Join-Path $env:USERPROFILE 'Downloads'
$Router = Join-Path $Downloads 'TTL_DATABASE_TARGET_ROUTER_v1.0.0\scripts\Invoke-TTLDatabaseTarget-Dual.ps1'
$B2CredentialPath = Join-Path $env:LOCALAPPDATA 'TTL\secrets\b2-artifact-integrity-runtime-v2-listbuckets-20261203.credential.xml'
$CloudflareCredentialPath = Join-Path $env:LOCALAPPDATA 'TTL\secrets\cloudflare-worker-service-token-v2-20261203.credential.xml'

$ExpectedB2KeyId = '00361a46deb54660000000005'
$PreviousApprovedB2KeyId = '00361a46deb54660000000004'
$ExpectedBucket = 'ttl-artifact-integrity-v2-20261202-ew18'
$ExpectedRegion = 'eu-central-003'
$ExpectedEndpoint = 'https://s3.eu-central-003.backblazeb2.com'
$ExpectedWorker = 'https://ttl-artifact-integrity-signer.ttl-artifact-integrity-ew18.workers.dev'
$ExpectedCloudflareCredentialUser = 'TTL-CLOUDFLARE-WORKER-SERVICE-TOKEN-V2'

if (-not (Test-Path -LiteralPath $Backend -PathType Container)) {
    throw "Backend directory not found: $Backend"
}
if (-not (Test-Path -LiteralPath $Router -PathType Leaf)) {
    throw 'Approved TTL Database Target Router not found. No backend process started.'
}
if (-not (Test-Path -LiteralPath $B2CredentialPath -PathType Leaf)) {
    throw 'Replacement B2 DPAPI credential not found. No backend process started.'
}
if (-not (Test-Path -LiteralPath $CloudflareCredentialPath -PathType Leaf)) {
    throw 'Cloudflare Worker DPAPI credential not found. No backend process started.'
}
if ($BackendPort -ne 8001) {
    throw 'The approved local TTL backend port is 8001. No backend process started.'
}

# Accept only the canonical application target. Other Uvicorn apps are not routed here.
if ($null -eq $UvicornArguments -or $UvicornArguments.Count -lt 1 -or
    $UvicornArguments[0] -cne 'app.main:app') {
    throw 'Expected Uvicorn application target app.main:app. No backend process started.'
}

# Enforce loopback and port 8001 while preserving the user's other Uvicorn arguments.
$PortFound = $false
$HostFound = $false
for ($Index = 0; $Index -lt $UvicornArguments.Count; $Index++) {
    $Argument = [string]$UvicornArguments[$Index]
    if ($Argument -ceq '--port') {
        if (($Index + 1) -ge $UvicornArguments.Count) {
            throw 'Uvicorn --port has no value. No backend process started.'
        }
        if ([string]$UvicornArguments[$Index + 1] -cne '8001') {
            throw 'The approved local TTL backend port is 8001. No backend process started.'
        }
        $PortFound = $true
        $Index++
    }
    elseif ($Argument -match '^--port=(.+)$') {
        if ($Matches[1] -cne '8001') {
            throw 'The approved local TTL backend port is 8001. No backend process started.'
        }
        $PortFound = $true
    }
    elseif ($Argument -ceq '--host') {
        if (($Index + 1) -ge $UvicornArguments.Count) {
            throw 'Uvicorn --host has no value. No backend process started.'
        }
        if ([string]$UvicornArguments[$Index + 1] -cne '127.0.0.1') {
            throw 'The local TTL backend must bind to 127.0.0.1. No backend process started.'
        }
        $HostFound = $true
        $Index++
    }
    elseif ($Argument -match '^--host=(.+)$') {
        if ($Matches[1] -cne '127.0.0.1') {
            throw 'The local TTL backend must bind to 127.0.0.1. No backend process started.'
        }
        $HostFound = $true
    }
}
if (-not $PortFound) {
    $UvicornArguments += @('--port', '8001')
}
if (-not $HostFound) {
    $UvicornArguments += @('--host', '127.0.0.1')
}

# Do not terminate, replace, or take over an existing backend process.
$ExistingListeners = @(
    Get-NetTCPConnection -State Listen -LocalPort 8001 -ErrorAction SilentlyContinue
)
if ($ExistingListeners.Count -gt 0) {
    $ListenerPids = @($ExistingListeners | Select-Object -ExpandProperty OwningProcess -Unique)
    throw "Backend port 8001 is occupied by PID(s): $($ListenerPids -join ', '). Stop the backend gracefully with Ctrl+C in its owning terminal. No process was stopped."
}

$EnvironmentNames = @(
    'TTL_SETTINGS_ENV_FILE',
    'TTL_DATABASE_SERVICE',
    'DATABASE_URL',
    'TTL_ARTIFACT_INTEGRITY_B2_REGION',
    'TTL_ARTIFACT_INTEGRITY_B2_BUCKET',
    'TTL_ARTIFACT_INTEGRITY_B2_ENDPOINT_URL',
    'TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID',
    'TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY',
    'TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS',
    'TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL',
    'TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN',
    'TTL_ARTIFACT_INTEGRITY_V2_MODE',
    'TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE'
)
$PreviousEnvironment = @{}
foreach ($Name in $EnvironmentNames) {
    $PreviousEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
}

$B2Credential = $null
$B2SecureString = $null
$B2Secret = $null
$CloudflareCredential = $null
$CloudflareSecureString = $null
$WorkerToken = $null
$RouterExitCode = $null
$OriginalErrorActionPreference = $ErrorActionPreference

try {
    # Force the API process to load the canonical application configuration file.
    # DATABASE_URL is deliberately absent from the process so backend/.env supplies it.
    $CanonicalSettingsFile = Join-Path $Backend '.env'
    if (-not (Test-Path -LiteralPath $CanonicalSettingsFile -PathType Leaf)) {
        throw 'CANONICAL_BACKEND_ENV_FILE_NOT_FOUND. No backend process started.'
    }
    [Environment]::SetEnvironmentVariable('TTL_SETTINGS_ENV_FILE', $CanonicalSettingsFile, 'Process')
    [Environment]::SetEnvironmentVariable('TTL_DATABASE_SERVICE', 'api', 'Process')
    [Environment]::SetEnvironmentVariable('DATABASE_URL', $null, 'Process')

    # Conflicting non-secret settings are a hard stop; never silently repoint a runtime.
    $ExpectedSettings = @{
        'TTL_ARTIFACT_INTEGRITY_B2_REGION' = $ExpectedRegion
        'TTL_ARTIFACT_INTEGRITY_B2_BUCKET' = $ExpectedBucket
        'TTL_ARTIFACT_INTEGRITY_B2_ENDPOINT_URL' = $ExpectedEndpoint
        'TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS' = '1825'
        'TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL' = $ExpectedWorker
    }
    foreach ($Name in $ExpectedSettings.Keys) {
        $Current = $PreviousEnvironment[$Name]
        if (-not [string]::IsNullOrWhiteSpace($Current) -and
            $Current.Trim().TrimEnd('/') -cne $ExpectedSettings[$Name].TrimEnd('/')) {
            throw "Conflicting process setting '$Name'. No backend process started."
        }
    }

    $CurrentB2KeyId = $PreviousEnvironment['TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID']
    $CurrentB2Secret = $PreviousEnvironment['TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY']
    if (-not [string]::IsNullOrWhiteSpace($CurrentB2KeyId) -and
        $CurrentB2KeyId -cne $PreviousApprovedB2KeyId -and
        $CurrentB2KeyId -cne $ExpectedB2KeyId) {
        throw 'An unrecognized B2 runtime key ID is already configured. No backend process started.'
    }
    if ([string]::IsNullOrWhiteSpace($CurrentB2KeyId) -and
        -not [string]::IsNullOrWhiteSpace($CurrentB2Secret)) {
        throw 'A B2 runtime secret exists without a recognized key ID. No backend process started.'
    }

    $CurrentIntegrityMode = $PreviousEnvironment['TTL_ARTIFACT_INTEGRITY_V2_MODE']
    if (-not [string]::IsNullOrWhiteSpace($CurrentIntegrityMode) -and
        $CurrentIntegrityMode -notin @('DISABLED', 'ENFORCE')) {
        throw 'Unexpected existing Artifact Integrity mode. No backend process started.'
    }
    $CurrentPublicMode = $PreviousEnvironment['TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE']
    if (-not [string]::IsNullOrWhiteSpace($CurrentPublicMode) -and
        $CurrentPublicMode -notin @('DISABLED', 'ENABLED')) {
        throw 'Unexpected existing Public Verification mode. No backend process started.'
    }

    # Reuse existing DPAPI credentials; do not create, overwrite, or rotate any credential.
    $B2Credential = Import-Clixml -LiteralPath $B2CredentialPath
    if ($B2Credential.UserName -cne $ExpectedB2KeyId) {
        throw 'B2 DPAPI credential identity mismatch. No backend process started.'
    }
    $B2SecureString = $B2Credential.Password
    $B2Secret = $B2Credential.GetNetworkCredential().Password
    if ([string]::IsNullOrWhiteSpace($B2Secret)) {
        throw 'B2 DPAPI credential is empty. No backend process started.'
    }

    $CloudflareCredential = Import-Clixml -LiteralPath $CloudflareCredentialPath
    if ($CloudflareCredential.UserName -cne $ExpectedCloudflareCredentialUser) {
        throw 'Cloudflare DPAPI credential identity mismatch. No backend process started.'
    }
    $CloudflareSecureString = $CloudflareCredential.Password
    $WorkerToken = $CloudflareCredential.GetNetworkCredential().Password
    if ([string]::IsNullOrWhiteSpace($WorkerToken) -or
        $WorkerToken.Length -lt 32 -or $WorkerToken.Length -gt 512) {
        throw 'Cloudflare DPAPI service token is invalid. No backend process started.'
    }
    $ExistingWorkerToken = $PreviousEnvironment['TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN']
    if (-not [string]::IsNullOrWhiteSpace($ExistingWorkerToken) -and
        -not [string]::Equals($ExistingWorkerToken, $WorkerToken, [System.StringComparison]::Ordinal)) {
        throw 'The existing process Cloudflare token conflicts with the verified DPAPI credential. No backend process started.'
    }

    $ProcessSettings = @{
        'TTL_ARTIFACT_INTEGRITY_B2_REGION' = $ExpectedRegion
        'TTL_ARTIFACT_INTEGRITY_B2_BUCKET' = $ExpectedBucket
        'TTL_ARTIFACT_INTEGRITY_B2_ENDPOINT_URL' = $ExpectedEndpoint
        'TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID' = $ExpectedB2KeyId
        'TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY' = $B2Secret
        'TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS' = '1825'
        'TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL' = $ExpectedWorker
        'TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN' = $WorkerToken
        'TTL_ARTIFACT_INTEGRITY_V2_MODE' = 'ENFORCE'
        'TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE' = 'ENABLED'
    }
    foreach ($Name in $ProcessSettings.Keys) {
        [Environment]::SetEnvironmentVariable($Name, $ProcessSettings[$Name], 'Process')
    }

    Write-Host ''
    Write-Host 'TTL NORMAL BACKEND STARTUP — ROUTED' -ForegroundColor Cyan
    Write-Host 'Primary application database: production (backend/.env; unchanged)'
    Write-Host 'Artifact Integrity V2 database: production (independent AIV2 engine/session)'
    Write-Host 'Production co-location: explicit process-scoped AIV2 routing; API DATABASE_URL unchanged'
    Write-Host 'Artifact Integrity provider: ENFORCE (process-only configuration)'
    Write-Host 'Public artifact verification: ENABLED (process-only configuration)'
    Write-Host 'B2 credential: existing DPAPI credential verified; value withheld'
    Write-Host 'Cloudflare service token: existing DPAPI credential verified; value withheld'
    Write-Host 'Backend: http://127.0.0.1:8001'
    Write-Host 'Frontend port 3001: unchanged'
    Write-Host 'backend/.env: not read or modified'
    Write-Host 'Provider preflight object: not recreated or overwritten'
    Write-Host 'Press Ctrl+C in this terminal to stop the backend.'
    Write-Host ''

    $PythonArguments = @('-m', 'uvicorn') + @($UvicornArguments)
    Push-Location $Backend
    try {
        # TTL_PRIMARY_PRODUCTION_IDENTITY_PREFLIGHT_V1
        # Resolve the primary URL through the same application settings loader used by TTL.
        # Fail closed unless this live connection is the approved production Neon branch.
        $PrimaryDatabasePreflight = @"
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from app.core.config import settings

expected_host = "ep-red-breeze-al5mya6l.c-3.eu-central-1.aws.neon.tech"
expected_database = "neondb"
expected_role = "ttl_app_runtime"
expected_branch_id = "br-wandering-sky-alilqrvr"

url = make_url(settings.DATABASE_URL)
labels = (url.host or "").strip().lower().rstrip(".").split(".")
if labels and labels[0].endswith("-pooler"):
    labels[0] = labels[0][:-7]
normalized_host = ".".join(labels)
if normalized_host != expected_host:
    raise SystemExit("PRIMARY_DATABASE_HOST_NOT_PRODUCTION")
if url.database != expected_database:
    raise SystemExit("PRIMARY_DATABASE_NAME_MISMATCH")
if (url.username or "") != expected_role:
    raise SystemExit("PRIMARY_DATABASE_CONFIGURED_ROLE_MISMATCH")
if url.drivername in {"postgres", "postgresql", "postgresql+psycopg2"}:
    url = url.set(drivername="postgresql+psycopg")

engine = create_engine(
    url,
    connect_args={"connect_timeout": 10, "application_name": "ttl-production-primary-startup-preflight"},
    pool_pre_ping=True,
)
try:
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT current_database() AS database_name,
                   current_user AS current_role,
                   session_user AS session_role,
                   current_setting('neon.branch_id', true) AS branch_id,
                   role.rolsuper AS role_superuser,
                   role.rolbypassrls AS role_bypass_rls
            FROM pg_roles AS role
            WHERE role.rolname = current_user
        """)).mappings().one()
finally:
    engine.dispose()

if row["database_name"] != expected_database:
    raise SystemExit("PRIMARY_DATABASE_LIVE_NAME_MISMATCH")
if row["current_role"] != expected_role or row["session_role"] != expected_role:
    raise SystemExit("PRIMARY_DATABASE_LIVE_ROLE_MISMATCH")
if row["branch_id"] != expected_branch_id:
    raise SystemExit("PRIMARY_DATABASE_BRANCH_IS_NOT_PRODUCTION")
if row["role_superuser"] or row["role_bypass_rls"]:
    raise SystemExit("PRIMARY_DATABASE_RUNTIME_ROLE_ELEVATED")

print("PRIMARY_DATABASE_PREFLIGHT=PASS")
print("PRIMARY_BRANCH=production")
print("PRIMARY_NEON_BRANCH_ID=br-wandering-sky-alilqrvr")
print("PRIMARY_DATABASE=neondb")
print("PRIMARY_RUNTIME_ROLE=ttl_app_runtime")
print("PRIMARY_ENDPOINT=ep-red-breeze-al5mya6l (pooler suffix normalized)")
"@
        $PrimaryDatabasePreflight | python -
        if ($LASTEXITCODE -ne 0) {
            throw "PRIMARY_PRODUCTION_DATABASE_PREFLIGHT_FAILED: exit code $LASTEXITCODE. Backend not started."
        }
        # The dual router pins an independent AIV2 Session to the exact production branch; the API DATABASE_URL remains unchanged.
        # Continue is intentional: Uvicorn/native stderr must not be promoted to a
        # terminating PowerShell exception before the child exit code can be observed.
        $ErrorActionPreference = 'Continue'
        & $Router `
            -TargetName production `
            -Service api `
            -RepositoryRoot $ProjectRoot `
            -PythonArguments $PythonArguments `
            -ProductionColocationTarget
        $RouterExitCode = $LASTEXITCODE
    }
    finally {
        Pop-Location
        $ErrorActionPreference = $OriginalErrorActionPreference
    }

    if ($null -ne $RouterExitCode -and $RouterExitCode -ne 0) {
        Write-Warning "Router/backend exited with code $RouterExitCode. Review backend startup output."
    }
}
finally {
    # Restore only this PowerShell process. Child backend processes have their own
    # inherited environment and remain configured until the server exits.
    foreach ($Name in $EnvironmentNames) {
        [Environment]::SetEnvironmentVariable($Name, $PreviousEnvironment[$Name], 'Process')
    }

    if ($null -ne $B2SecureString) { $B2SecureString.Dispose() }
    if ($null -ne $CloudflareSecureString) { $CloudflareSecureString.Dispose() }
    $B2Credential = $null
    $B2SecureString = $null
    $B2Secret = $null
    $CloudflareCredential = $null
    $CloudflareSecureString = $null
    $WorkerToken = $null
    [GC]::Collect()

    $Restored = $true
    foreach ($Name in $EnvironmentNames) {
        $Observed = [Environment]::GetEnvironmentVariable($Name, 'Process')
        if (-not [object]::Equals($Observed, $PreviousEnvironment[$Name])) {
            $Restored = $false
        }
    }
    Write-Host "`nParent PowerShell Artifact Integrity environment restored: $Restored" -ForegroundColor Cyan
}
