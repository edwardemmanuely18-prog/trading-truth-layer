$ErrorActionPreference = "Stop"

$Backend = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Backend
$ScriptPath = Join-Path $Backend "tests\iec_staging_claim_acquisition_e2e.py"
$ExpectedHost = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
$ExpectedDatabase = "neondb"
$FixtureBase = "http://127.0.0.1:8877"

if (-not (Test-Path -LiteralPath $ScriptPath -PathType Leaf)) {
    throw "Staging E2E script was not found. Install TTL IEC Staging Claim Acquisition E2E tooling first."
}

# Validate the synthetic endpoint before requesting a database URL. These are
# read-only loopback GETs; no application database or acquisition is involved.
try {
    $fixtureInfo = Invoke-RestMethod -Method Get -Uri "$FixtureBase/fixture-info" -TimeoutSec 3
    $fixtureHealth = Invoke-RestMethod -Method Get -Uri "$FixtureBase/health" -TimeoutSec 3
    $fixtureCaps = Invoke-RestMethod -Method Get -Uri "$FixtureBase/.well-known/ttl-capabilities" -TimeoutSec 3
}
catch {
    throw "Synthetic fixture preflight failed. Start the fixture on 127.0.0.1:8877 and rerun only after checking that no E2E run is currently active. No database URL was requested and no database work was performed."
}

if ($fixtureInfo.fixture -ne "SYNTHETIC_FIXTURE_ONLY" -or
    $fixtureInfo.system_id -ne "ttl-synthetic-institutional-source" -or
    $fixtureInfo.schema_version -ne "synthetic-schema-1.1" -or
    $fixtureInfo.persistence -ne "NONE" -or
    $fixtureInfo.network_scope -ne "LOOPBACK_ONLY" -or
    $fixtureHealth.status -ne "ok" -or
    $fixtureHealth.fixture -ne "SYNTHETIC_FIXTURE_ONLY" -or
    $fixtureCaps.contract -ne "TTL_INSTITUTIONAL_SOURCE_API" -or
    [string]$fixtureCaps.version -ne "1.1" -or
    $fixtureCaps.system_id -ne "ttl-synthetic-institutional-source") {
    throw "Loopback server identity or capability contract differs from the reviewed synthetic fixture. No database URL was requested."
}

Write-Host "FIXTURE_LOOPBACK_PREFLIGHT: PASS" -ForegroundColor Green
Write-Host "Fixture identity: SYNTHETIC_FIXTURE_ONLY"
Write-Host "Fixture URL: http://127.0.0.1:8877 (fixed local endpoint; no credentials)"
Write-Host "Target database: dedicated iec-staging / neondb only"
Write-Host "This diagnostic creates a synthetic tenant and setup records, checks persisted readiness, then runs guarded cleanup."
Write-Host "The acquisition gate remains disabled. NO acquisition POST or Evidence Registry registration will occur."
Write-Host "No claim materialization, lifecycle transition, TVS verdict or frontend test is performed."
Write-Host ""

$Confirmation = Read-Host "Type RUN_SYNTHETIC_STAGING_READINESS_DIAGNOSTIC to permit the controlled E2E test"
if ($Confirmation -cne "RUN_SYNTHETIC_STAGING_READINESS_DIAGNOSTIC") {
    throw "Explicit confirmation did not match. No database URL was requested and no staging writes were performed."
}

$SecureDatabaseUrl = Read-Host -Prompt "Paste the ROTATED dedicated iec-staging PostgreSQL URL (hidden input)" -AsSecureString
$Bstr = [IntPtr]::Zero
$StagingDatabaseUrl = $null
try {
    $Bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureDatabaseUrl)
    $StagingDatabaseUrl = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Bstr)
}
finally {
    if ($Bstr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr)
    }
    if ($null -ne $SecureDatabaseUrl) {
        $SecureDatabaseUrl.Dispose()
    }
}

# Parse the supplied URL without printing or echoing it. This refuses an
# unexpected host/database before Python imports the app or creates any rows.
try {
    $ParsedDatabaseUrl = [Uri]::new($StagingDatabaseUrl)
    $ParsedDatabaseName = [Uri]::UnescapeDataString($ParsedDatabaseUrl.AbsolutePath.Trim('/').Split('/')[0])
}
catch {
    $StagingDatabaseUrl = $null
    throw "Database URL could not be parsed. Its value was not printed; no application import or database write was performed."
}

if (-not $ParsedDatabaseUrl.Scheme.StartsWith("postgresql", [StringComparison]::OrdinalIgnoreCase) -and
    $ParsedDatabaseUrl.Scheme -ne "postgres") {
    $StagingDatabaseUrl = $null
    throw "Safety stop: only a PostgreSQL URL is permitted. No application import or database write was performed."
}
if ($ParsedDatabaseUrl.Host.ToLowerInvariant() -ne $ExpectedHost -or $ParsedDatabaseName.ToLowerInvariant() -ne $ExpectedDatabase) {
    $StagingDatabaseUrl = $null
    throw "Safety stop: supplied host/database do not match the reviewed iec-staging target. URL value suppressed; no application import or database write was performed."
}

$EnvNames = @(
    "DATABASE_URL",
    "PYTHONPATH",
    "ENVIRONMENT",
    "TTL_IEC_CLAIM_ACQUISITION_ENABLED",
    "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE",
    "IEC_EXPECTED_STAGING_HOST",
    "IEC_EXPECTED_STAGING_DATABASE",
    "TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS",
    "TTL_FIXTURE_BEARER_TOKEN"
)
$PreviousEnvironment = @{}
foreach ($Name in $EnvNames) {
    $PreviousEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process")
}
$PreviousLocation = Get-Location
$PythonExitCode = 2

try {
    $env:DATABASE_URL = $StagingDatabaseUrl
    $env:PYTHONPATH = "$Backend\app\services;$Backend"
    $env:ENVIRONMENT = "test"
    $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED = "false"
    $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = "true"
    $env:IEC_EXPECTED_STAGING_HOST = $ExpectedHost
    $env:IEC_EXPECTED_STAGING_DATABASE = $ExpectedDatabase
    $env:TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS = "300"
    # The registered fixture uses auth_mode NONE. Remove any inherited fixture
    # token from the application test process; do not pass credentials anywhere.
    Remove-Item Env:TTL_FIXTURE_BEARER_TOKEN -ErrorAction SilentlyContinue

    Set-Location $Backend
    Write-Host ""
    Write-Host "Running controlled authenticated staging readiness diagnostic. Database URL is hidden." -ForegroundColor Cyan
    python "tests\iec_staging_claim_acquisition_e2e.py" --readiness-only
    $PythonExitCode = $LASTEXITCODE
    if ($PythonExitCode -ne 0) {
        throw "Controlled readiness diagnostic failed or was blocked (exit=$PythonExitCode). Review cleanup output before any retry."
    }
}
finally {
    $StagingDatabaseUrl = $null
    foreach ($Name in $EnvNames) {
        $OldValue = $PreviousEnvironment[$Name]
        if ($null -eq $OldValue) {
            Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue
        }
        else {
            [Environment]::SetEnvironmentVariable($Name, $OldValue, "Process")
        }
    }
    Set-Location $PreviousLocation
}

if ($PythonExitCode -eq 0) {
    Write-Host ""
    Write-Host "IEC STAGING READINESS DIAGNOSTIC PASSED" -ForegroundColor Green
    Write-Host "All process-level staging and acquisition gates have been restored."
}
