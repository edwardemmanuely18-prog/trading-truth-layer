[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('production', 'd5_acceptance', 'notifications_acceptance', 'iec_staging', 'dg02g_positive_acceptance')]
    [string]$TargetName,

    [Parameter(Mandatory = $true)]
    [ValidateSet('api', 'market_environment_worker', 'iec_dispatcher', 'notifications_dispatcher', 'billing_processor')]
    [string]$Service,

    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$RepositoryRoot,

    [string[]]$PythonArguments = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8011', '--reload'),

    [switch]$PreflightOnly,

    # Secondary-only mode never assigns DATABASE_URL.
    [switch]$ArtifactIntegritySecondaryTarget,

    # Explicit local acceptance mode routes both independent Sessions to one approved branch.
    [switch]$ApplicationAndArtifactIntegrityTarget,

    # Explicit local launch: AIV2 uses an independent Session on the API production branch.
    [switch]$ProductionColocationTarget
)

$ErrorActionPreference = 'Stop'

if ($env:OS -ne 'Windows_NT') {
    throw 'TTL_DATABASE_TARGET_VAULT_REQUIRES_WINDOWS_DPAPI'
}

$RepositoryRoot = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$BackendRoot = Join-Path $RepositoryRoot 'backend'
if (-not (Test-Path -LiteralPath $BackendRoot -PathType Container)) {
    throw "BACKEND_DIRECTORY_NOT_FOUND: $BackendRoot"
}

$RoleMap = @{
    api = 'ttl_app_runtime'
    market_environment_worker = 'ttl_market_environment_worker'
    iec_dispatcher = 'ttl_iec_dispatcher'
    notifications_dispatcher = 'ttl_notifications_dispatcher_worker'
    billing_processor = 'ttl_billing_processor_worker'
}
$ExpectedRole = $RoleMap[$Service]

if (($ArtifactIntegritySecondaryTarget -and $ApplicationAndArtifactIntegrityTarget) -or
    ($ArtifactIntegritySecondaryTarget -and $ProductionColocationTarget) -or
    ($ApplicationAndArtifactIntegrityTarget -and $ProductionColocationTarget)) {
    throw 'ARTIFACT_INTEGRITY_ROUTING_MODES_ARE_MUTUALLY_EXCLUSIVE'
}
if (($ArtifactIntegritySecondaryTarget -or $ApplicationAndArtifactIntegrityTarget) -and
    ($TargetName -ne 'notifications_acceptance' -or $Service -ne 'api')) {
    throw 'ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_TARGET_NOT_APPROVED'
}
if ($ProductionColocationTarget -and
    ($TargetName -ne 'production' -or $Service -ne 'api')) {
    throw 'ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION_TARGET_NOT_APPROVED'
}

if ($TargetName -eq 'production' -and -not $ProductionColocationTarget) {
    throw 'PRODUCTION_TARGET_REQUIRES_EXPLICIT_COLOCATION_SWITCH'
}
if ($ProductionColocationTarget) {
    $Names = @(
        'TTL_ARTIFACT_INTEGRITY_DATABASE_URL',
        'TTL_ARTIFACT_INTEGRITY_DATABASE_TARGET',
        'TTL_ARTIFACT_INTEGRITY_EXPECTED_NEON_HOST',
        'TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_NAME',
        'TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_ROLE',
        'TTL_ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION',
        'TTL_ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DUAL_ROUTING',
        'TTL_DATABASE_SERVICE',
        'TTL_DATABASE_TARGET',
        'TTL_EXPECTED_NEON_HOST',
        'TTL_EXPECTED_DATABASE_NAME',
        'TTL_EXPECTED_DATABASE_ROLE'
    )
    $Previous = @{}
    foreach ($Name in $Names) {
        $Previous[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
    }
    $ExitCode = 1
    try {
        # Empty the optional AIV2 URL so the provider uses settings.DATABASE_URL.
        # Do not set, rewrite, or replace the API DATABASE_URL.
        $env:TTL_ARTIFACT_INTEGRITY_DATABASE_URL = ''
        $env:TTL_ARTIFACT_INTEGRITY_DATABASE_TARGET = 'production'
        $env:TTL_ARTIFACT_INTEGRITY_EXPECTED_NEON_HOST = 'ep-red-breeze-al5mya6l.c-3.eu-central-1.aws.neon.tech'
        $env:TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_NAME = 'neondb'
        $env:TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_ROLE = 'ttl_app_runtime'
        $env:TTL_ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION = '1'
        $env:TTL_ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DUAL_ROUTING = ''
        $env:TTL_DATABASE_SERVICE = 'api'
        $env:TTL_DATABASE_TARGET = 'production'
        $env:TTL_EXPECTED_NEON_HOST = 'ep-red-breeze-al5mya6l.c-3.eu-central-1.aws.neon.tech'
        $env:TTL_EXPECTED_DATABASE_NAME = 'neondb'
        $env:TTL_EXPECTED_DATABASE_ROLE = 'ttl_app_runtime'

        Push-Location $BackendRoot
        try {
            $Preflight = @"
import os
from sqlalchemy import text
from sqlalchemy.engine import make_url
from app.core.config import settings
from app.core.db import engine as api_engine, expected_role, service_name

EXPECTED_HOST = "ep-red-breeze-al5mya6l.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DATABASE = "neondb"
EXPECTED_ROLE = "ttl_app_runtime"
EXPECTED_BRANCH = "br-wandering-sky-alilqrvr"

def normalized_neon_host(host):
    labels = (host or "").strip().lower().rstrip(".").split(".")
    if labels and labels[0].endswith("-pooler"):
        labels[0] = labels[0][:-7]
    return ".".join(labels)

url = make_url(settings.DATABASE_URL)
if normalized_neon_host(url.host) != EXPECTED_HOST:
    raise SystemExit("PRODUCTION_API_URL_HOST_MISMATCH")
if url.database != EXPECTED_DATABASE or (url.username or "") != EXPECTED_ROLE:
    raise SystemExit("PRODUCTION_API_URL_DATABASE_OR_ROLE_MISMATCH")
if os.environ.get("TTL_ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION") != "1":
    raise SystemExit("PRODUCTION_COLOCATION_EXPLICIT_MARKER_MISSING")
if os.environ.get("TTL_DATABASE_SERVICE") != "api" or os.environ.get("TTL_DATABASE_TARGET") != "production":
    raise SystemExit("PRODUCTION_API_ROUTER_MARKERS_MISMATCH")
if expected_role != EXPECTED_ROLE or service_name != "api":
    raise SystemExit("PRODUCTION_API_RUNTIME_ROLE_MAPPING_MISMATCH")

with api_engine.connect() as connection:
    row = connection.execute(text("""
        SELECT current_database() AS database_name,
               current_user AS current_role,
               session_user AS session_role,
               current_setting('neon.branch_id', true) AS branch_id,
               current_setting('server_version_num')::integer AS server_version_num,
               role.rolsuper AS role_superuser,
               role.rolbypassrls AS role_bypass_rls,
               pg_has_role(current_user, 'neondb_owner', 'MEMBER') AS owner_role_member
        FROM pg_roles AS role
        WHERE role.rolname = current_user
    """)).mappings().one()

if row["database_name"] != EXPECTED_DATABASE:
    raise SystemExit("PRODUCTION_API_LIVE_DATABASE_MISMATCH")
if row["current_role"] != EXPECTED_ROLE or row["session_role"] != EXPECTED_ROLE:
    raise SystemExit("PRODUCTION_API_LIVE_ROLE_MISMATCH")
if row["branch_id"] != EXPECTED_BRANCH:
    raise SystemExit("PRODUCTION_API_LIVE_BRANCH_MISMATCH")
if row["server_version_num"] // 10000 != 17:
    raise SystemExit("PRODUCTION_API_POSTGRES_MAJOR_VERSION_MISMATCH")
if row["role_superuser"] or row["role_bypass_rls"] or row["owner_role_member"]:
    raise SystemExit("PRODUCTION_API_RUNTIME_ROLE_PRIVILEGE_POSTURE_MISMATCH")

print("TTL AIV2 PRODUCTION COLOCATION PREFLIGHT PASSED")
print("Target: production / neondb / ttl_app_runtime")
print("Neon branch: br-wandering-sky-alilqrvr")
print("API and AIV2: separate SQLAlchemy engines and Sessions")
print("backend/.env and DATABASE_URL: unchanged")
"@
            $Preflight | python -
            if ($LASTEXITCODE -ne 0) {
                throw "PRODUCTION_COLOCATION_PREFLIGHT_FAILED: exit code $LASTEXITCODE"
            }
            if ($PreflightOnly) {
                $ExitCode = 0
            }
            else {
                if ($null -eq $PythonArguments -or $PythonArguments.Count -eq 0) {
                    throw 'PYTHON_ARGUMENTS_REQUIRED'
                }
                Write-Host "`nStarting TTL API with an independent AIV2 Session on the verified production branch." -ForegroundColor Cyan
                Write-Host 'API DATABASE_URL remains sourced from the existing application configuration; no .env file is edited.'
                Write-Host 'AIV2 is pinned to production / neondb / ttl_app_runtime / br-wandering-sky-alilqrvr.'
                Write-Host 'Process-only routing markers are restored when the child process exits.'
                & python @PythonArguments
                $ExitCode = $LASTEXITCODE
            }
        }
        finally { Pop-Location }
    }
    finally {
        foreach ($Name in $Names) {
            [Environment]::SetEnvironmentVariable($Name, $Previous[$Name], 'Process')
        }
    }
    if ($ExitCode -ne 0) { throw "PRODUCTION_COLOCATION_CHILD_PROCESS_FAILED: exit code $ExitCode" }
    return
}

$VaultRoot = Join-Path $env:LOCALAPPDATA 'TradingTruthLayer\DatabaseTargets'
$VaultFile = Join-Path $VaultRoot "$TargetName`__$Service.json"
if (-not (Test-Path -LiteralPath $VaultFile -PathType Leaf)) {
    throw "TARGET_NOT_REGISTERED: run Register-TTLDatabaseTarget.ps1 for $TargetName / $Service first."
}

$Record = Get-Content -LiteralPath $VaultFile -Raw | ConvertFrom-Json
if ($Record.schema_version -ne 1 -or
    $Record.target_name -ne $TargetName -or
    $Record.service_name -ne $Service -or
    $Record.expected_role -ne $ExpectedRole) {
    throw 'VAULT_RECORD_IDENTITY_MISMATCH'
}
if ($Record.registered_for_windows_identity -ne [Security.Principal.WindowsIdentity]::GetCurrent().Name) {
    throw 'VAULT_WINDOWS_IDENTITY_MISMATCH: register this target under the current Windows user.'
}

$SecureUri = ConvertTo-SecureString -String $Record.encrypted_connection_uri
$Bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureUri)
try {
    $ConnectionUri = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Bstr)
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr)
    $SecureUri.Dispose()
}

if ($ArtifactIntegritySecondaryTarget -or $ApplicationAndArtifactIntegrityTarget) {
    # Crucially, DATABASE_URL is not part of this list and is never assigned.
    $Names = @(
        'TTL_ARTIFACT_INTEGRITY_DATABASE_URL',
        'TTL_ARTIFACT_INTEGRITY_DATABASE_TARGET',
        'TTL_ARTIFACT_INTEGRITY_EXPECTED_NEON_HOST',
        'TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_NAME',
        'TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_ROLE'
    )
    if ($ApplicationAndArtifactIntegrityTarget) {
        $Names += @(
            'DATABASE_URL',
            'TTL_DATABASE_SERVICE',
            'TTL_SETTINGS_ENV_FILE',
            'TTL_DATABASE_TARGET',
            'TTL_EXPECTED_NEON_HOST',
            'TTL_EXPECTED_DATABASE_NAME',
            'TTL_EXPECTED_DATABASE_ROLE',
            'TTL_ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DUAL_ROUTING'
        )
    }
    $Previous = @{}
    foreach ($Name in $Names) {
        $Previous[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
    }

    $ExitCode = 1
    try {
        $env:TTL_ARTIFACT_INTEGRITY_DATABASE_URL = $ConnectionUri
        $env:TTL_ARTIFACT_INTEGRITY_DATABASE_TARGET = $TargetName
        $env:TTL_ARTIFACT_INTEGRITY_EXPECTED_NEON_HOST = [string]$Record.expected_neon_host
        $env:TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_NAME = [string]$Record.expected_database
        $env:TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_ROLE = $ExpectedRole

        if ($ApplicationAndArtifactIntegrityTarget) {
            $env:DATABASE_URL = $ConnectionUri
            $env:TTL_DATABASE_SERVICE = $Service
            $env:TTL_SETTINGS_ENV_FILE = ''
            $env:TTL_DATABASE_TARGET = $TargetName
            $env:TTL_EXPECTED_NEON_HOST = [string]$Record.expected_neon_host
            $env:TTL_EXPECTED_DATABASE_NAME = [string]$Record.expected_database
            $env:TTL_EXPECTED_DATABASE_ROLE = $ExpectedRole
            $env:TTL_ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DUAL_ROUTING = $TargetName
        }

        Push-Location $BackendRoot
        try {
            $Preflight = @'
import os
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from app.core.config import settings

url_env = "TTL_ARTIFACT_INTEGRITY_DATABASE_URL"
url = make_url(os.environ.get(url_env, ""))
expected_target = os.environ.get("TTL_ARTIFACT_INTEGRITY_DATABASE_TARGET", "")
expected_host = os.environ.get("TTL_ARTIFACT_INTEGRITY_EXPECTED_NEON_HOST", "").lower()
expected_database = os.environ.get("TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_NAME", "")
expected_role = os.environ.get("TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_ROLE", "")

if expected_target != "notifications_acceptance":
    raise SystemExit("ARTIFACT_INTEGRITY_TARGET_ALIAS_MISMATCH")
if expected_host != "ep-misty-base-al1g71ux.c-3.eu-central-1.aws.neon.tech":
    raise SystemExit("ARTIFACT_INTEGRITY_EXPECTED_HOST_NOT_APPROVED")
if expected_database != "neondb" or expected_role != "ttl_app_runtime":
    raise SystemExit("ARTIFACT_INTEGRITY_EXPECTED_DATABASE_OR_ROLE_NOT_APPROVED")
if (url.host or "").lower() != expected_host or url.database != expected_database:
    raise SystemExit("ARTIFACT_INTEGRITY_URL_TARGET_MISMATCH")
if (url.username or "") != expected_role:
    raise SystemExit("ARTIFACT_INTEGRITY_URL_ROLE_MISMATCH")
if not url.drivername.startswith("postgresql"):
    raise SystemExit("ARTIFACT_INTEGRITY_DATABASE_MUST_BE_POSTGRESQL")

production = make_url(settings.DATABASE_URL)

def normalized_neon_host(host):
    labels = (host or "").strip().lower().rstrip(".").split(".")
    if labels and labels[0].endswith("-pooler"):
        labels[0] = labels[0][:-7]
    return ".".join(labels)

same_database_target = (
    normalized_neon_host(production.host) == normalized_neon_host(url.host)
    and production.database == url.database
)
local_acceptance_mode = os.environ.get("TTL_ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DUAL_ROUTING", "")
if same_database_target:
    if local_acceptance_mode != "notifications_acceptance":
        raise SystemExit("ARTIFACT_INTEGRITY_DATABASE_MUST_NOT_ALIAS_PRODUCTION")
    if str(getattr(settings, "environment_name", "")).strip().casefold() not in {"local", "development", "test"}:
        raise SystemExit("ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_MODE_OUTSIDE_LOCAL_ENVIRONMENT")
    expected_api_host = os.environ.get("TTL_EXPECTED_NEON_HOST", "").lower()
    expected_api_database = os.environ.get("TTL_EXPECTED_DATABASE_NAME", "")
    expected_api_role = os.environ.get("TTL_EXPECTED_DATABASE_ROLE", "")
    if (
        os.environ.get("TTL_DATABASE_SERVICE") != "api"
        or os.environ.get("TTL_DATABASE_TARGET") != "notifications_acceptance"
        or expected_api_host != "ep-misty-base-al1g71ux.c-3.eu-central-1.aws.neon.tech"
        or expected_api_database != "neondb"
        or expected_api_role != "ttl_app_runtime"
    ):
        raise SystemExit("TTL_API_ACCEPTANCE_TARGET_METADATA_MISMATCH")
    if (
        (production.host or "").lower() != expected_api_host
        or production.database != expected_api_database
        or (production.username or "") != expected_api_role
        or (url.host or "").lower() != expected_api_host
        or url.database != expected_api_database
        or (url.username or "") != expected_api_role
    ):
        raise SystemExit("TTL_API_AND_AIV2_ACCEPTANCE_URL_IDENTITY_MISMATCH")
    from app.core.db import engine as api_engine, expected_role as api_expected_role, service_name as api_service_name
    if api_service_name != "api" or api_expected_role != expected_api_role:
        raise SystemExit("TTL_API_RUNTIME_ROLE_MAPPING_MISMATCH")
    with api_engine.connect() as api_connection:
        api_row = api_connection.execute(text("""
            SELECT current_database() AS database_name,
                   current_user AS current_role,
                   session_user AS session_role,
                   role.rolsuper AS role_superuser,
                   role.rolbypassrls AS role_bypass_rls,
                   pg_has_role(current_user, 'neondb_owner', 'MEMBER') AS owner_role_member
            FROM pg_roles AS role
            WHERE role.rolname = current_user
        """)).mappings().one()
    if (
        api_row["database_name"] != expected_api_database
        or api_row["current_role"] != expected_api_role
        or api_row["session_role"] != expected_api_role
        or api_row["role_superuser"]
        or api_row["role_bypass_rls"]
        or api_row["owner_role_member"]
    ):
        raise SystemExit("TTL_API_ACCEPTANCE_LIVE_IDENTITY_OR_PRIVILEGE_MISMATCH")
    print("TTL API ACCEPTANCE DATABASE PREFLIGHT PASSED")
    print("API target: notifications_acceptance")
    print("API role: ttl_app_runtime")
    print("API environment: local/development acceptance")
elif local_acceptance_mode:
    raise SystemExit("ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DATABASE_TARGET_MISMATCH")
if url.drivername in {"postgres", "postgresql", "postgresql+psycopg2"}:
    url = url.set(drivername="postgresql+psycopg")

engine = create_engine(
    url,
    connect_args={"connect_timeout": 10, "application_name": "ttl-artifact-integrity-router-preflight"},
    pool_pre_ping=True,
)
try:
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT current_database() AS database_name,
                   current_user AS current_role,
                   session_user AS session_role,
                   role.rolsuper AS role_superuser,
                   role.rolbypassrls AS role_bypass_rls,
                   pg_has_role(current_user, 'neondb_owner', 'MEMBER') AS owner_role_member,
                   current_setting('application_name', true) AS application_name
            FROM pg_roles AS role
            WHERE role.rolname = current_user
        """)).mappings().one()
    if row["database_name"] != expected_database:
        raise SystemExit("ARTIFACT_INTEGRITY_LIVE_DATABASE_MISMATCH")
    if row["current_role"] != expected_role or row["session_role"] != expected_role:
        raise SystemExit("ARTIFACT_INTEGRITY_LIVE_ROLE_MISMATCH")
    if row["role_superuser"] or row["role_bypass_rls"]:
        raise SystemExit("ARTIFACT_INTEGRITY_RUNTIME_ROLE_ELEVATED")
    if row["owner_role_member"]:
        raise SystemExit("ARTIFACT_INTEGRITY_RUNTIME_ROLE_HAS_OWNER_MEMBERSHIP")
finally:
    engine.dispose()

print("TTL ARTIFACT INTEGRITY SECONDARY DATABASE PREFLIGHT PASSED")
print("Target:", expected_target)
print("Neon endpoint:", expected_host)
print("Database:", expected_database)
print("Verified PostgreSQL role:", expected_role)
print("Production DATABASE_URL: unchanged")
'@
            $Preflight | python -
            if ($LASTEXITCODE -ne 0) {
                throw "ARTIFACT_INTEGRITY_DATABASE_PREFLIGHT_FAILED: exit code $LASTEXITCODE"
            }

            if ($PreflightOnly) {
                $ExitCode = 0
            }
            else {
                if ($null -eq $PythonArguments -or $PythonArguments.Count -eq 0) {
                    throw 'PYTHON_ARGUMENTS_REQUIRED'
                }
                if ($ApplicationAndArtifactIntegrityTarget) {
                    Write-Host "`nStarting TTL API and AIV2 with independent Sessions on the approved local acceptance branch." -ForegroundColor Cyan
                    Write-Host 'Both connections use notifications_acceptance / neondb / ttl_app_runtime.'
                    Write-Host 'DATABASE_URL and AIV2 routing variables are process-scoped and restored when this command exits.'
                }
                else {
                    Write-Host "`nStarting TTL API with an isolated Artifact Integrity database connection." -ForegroundColor Cyan
                    Write-Host 'The main application DATABASE_URL remains unchanged.'
                    Write-Host 'The secondary DPAPI URI is process-scoped and is restored when this command exits.'
                }
                & python @PythonArguments
                $ExitCode = $LASTEXITCODE
            }
        }
        finally {
            Pop-Location
        }
    }
    finally {
        foreach ($Name in $Names) {
            [Environment]::SetEnvironmentVariable($Name, $Previous[$Name], 'Process')
        }
        $ConnectionUri = $null
    }

    if ($ExitCode -ne 0) {
        throw "ARTIFACT_INTEGRITY_CHILD_PROCESS_FAILED: exit code $ExitCode"
    }
    return
}

# Existing single-target mode below remains byte-for-byte behaviorally unchanged.
# Preserve and restore the caller's process environment. No .env file is edited.
$Names = @(
    'DATABASE_URL',
    'TTL_DATABASE_SERVICE',
    'TTL_SETTINGS_ENV_FILE',
    'TTL_DATABASE_TARGET',
    'TTL_EXPECTED_NEON_HOST',
    'TTL_EXPECTED_DATABASE_NAME',
    'TTL_EXPECTED_DATABASE_ROLE'
)
$Previous = @{}
foreach ($Name in $Names) {
    $Previous[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
}

$ExitCode = 1
try {
    $env:DATABASE_URL = $ConnectionUri
    $env:TTL_DATABASE_SERVICE = $Service
    $env:TTL_SETTINGS_ENV_FILE = ''
    $env:TTL_DATABASE_TARGET = $TargetName
    $env:TTL_EXPECTED_NEON_HOST = [string]$Record.expected_neon_host
    $env:TTL_EXPECTED_DATABASE_NAME = [string]$Record.expected_database
    $env:TTL_EXPECTED_DATABASE_ROLE = $ExpectedRole

    Push-Location $BackendRoot
    try {
        $Preflight = @'
import os
import sys
from sqlalchemy import text
from sqlalchemy.engine import make_url
from app.core.config import settings
from app.core.db import engine, expected_role, service_name

expected_host = os.environ["TTL_EXPECTED_NEON_HOST"].lower()
expected_database = os.environ["TTL_EXPECTED_DATABASE_NAME"]
expected_role_env = os.environ["TTL_EXPECTED_DATABASE_ROLE"]
target = os.environ["TTL_DATABASE_TARGET"]

url = make_url(settings.DATABASE_URL)
if (url.host or "").lower() != expected_host:
    raise SystemExit("DATABASE_TARGET_HOST_MISMATCH")
if url.database != expected_database:
    raise SystemExit("DATABASE_TARGET_NAME_MISMATCH")
if expected_role != expected_role_env:
    raise SystemExit("DATABASE_TARGET_SERVICE_ROLE_MAPPING_MISMATCH")

with engine.connect() as connection:
    row = connection.execute(text("""
        SELECT current_database() AS database_name,
               current_user AS current_role,
               session_user AS session_role,
               current_setting('application_name', true) AS application_name
    """)).mappings().one()

if row["database_name"] != expected_database:
    raise SystemExit("DATABASE_TARGET_LIVE_DATABASE_MISMATCH")
if row["current_role"] != expected_role:
    raise SystemExit("DATABASE_TARGET_LIVE_ROLE_MISMATCH")
if row["session_role"] != expected_role:
    raise SystemExit("DATABASE_TARGET_LIVE_SESSION_ROLE_MISMATCH")

print("TTL DATABASE TARGET PREFLIGHT PASSED")
print("Target:", target)
print("Neon endpoint:", url.host)
print("Database:", row["database_name"])
print("Service:", service_name)
print("Verified PostgreSQL role:", row["current_role"])
print("Application name:", row["application_name"])
'@
        $Preflight | python -
        if ($LASTEXITCODE -ne 0) {
            throw "DATABASE_TARGET_PREFLIGHT_FAILED: exit code $LASTEXITCODE"
        }

        if ($PreflightOnly) {
            $ExitCode = 0
        }
        else {
            if ($null -eq $PythonArguments -or $PythonArguments.Count -eq 0) {
                throw 'PYTHON_ARGUMENTS_REQUIRED'
            }
            Write-Host "`nStarting isolated process against $TargetName ($Service)." -ForegroundColor Cyan
            Write-Host 'The process-scoped DATABASE_URL will be restored when this command exits.'
            & python @PythonArguments
            $ExitCode = $LASTEXITCODE
        }
    }
    finally {
        Pop-Location
    }
}
finally {
    foreach ($Name in $Names) {
        [Environment]::SetEnvironmentVariable($Name, $Previous[$Name], 'Process')
    }
    $ConnectionUri = $null
}

if ($ExitCode -ne 0) {
    exit $ExitCode
}
