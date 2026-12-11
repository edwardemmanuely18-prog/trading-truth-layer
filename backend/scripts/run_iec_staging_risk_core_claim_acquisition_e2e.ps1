$ErrorActionPreference = "Stop"

$Backend = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Backend
$ScriptPath = Join-Path $Backend "tests\iec_staging_risk_core_claim_acquisition_e2e.py"
$ExpectedHost = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
$ExpectedDatabase = "neondb"
$FixtureIP = "127.0.0.1"
$FixturePort = 8877

if (-not (Test-Path -LiteralPath $ScriptPath -PathType Leaf)) {
    throw "Risk-core staging E2E runner is missing. No database URL was requested."
}
if ([string]::IsNullOrWhiteSpace($env:TTL_IEC_CURSOR_ENCRYPTION_KEY)) {
    throw "TTL_IEC_CURSOR_ENCRYPTION_KEY is not available in this process. Configure the deployment-managed stable key in the process environment; do not generate an ephemeral key for this run. No database URL was requested."
}

# Read-only local port preflight. The Python runner independently binds the port
# and stops before database setup if another process wins the race.
$Listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse($FixtureIP), $FixturePort)
try {
    $Listener.Start()
}
catch {
    throw "Risk-core E2E fixture port 127.0.0.1:8877 is already in use. Stop the other fixture/process and inspect any prior cleanup before retrying. No database URL was requested."
}
finally {
    try { $Listener.Stop() } catch { }
}

Write-Host "IEC RISK-CORE STAGING E2E"
Write-Host "Target: dedicated iec-staging PostgreSQL only"
Write-Host "Expected host: $ExpectedHost"
Write-Host "Expected database: $ExpectedDatabase"
Write-Host "Fixture: self-hosted, loopback-only, in-memory, synthetic risk-core; no source persistence"
Write-Host "The runner checks the direct-SQL checkpoint schema/key before creating a synthetic tenant."
Write-Host "It tests two pages, raw RISK_SNAPSHOT + source var_99_1d, SQL readback, replay, and cleanup."
Write-Host "It does not invoke TVS, claim sufficiency, materialization, or lifecycle transitions."
Write-Host ""

$Confirmation = Read-Host "Type RUN_SYNTHETIC_RISK_CORE_STAGING_E2E to authorize this staging run"
if ($Confirmation -cne "RUN_SYNTHETIC_RISK_CORE_STAGING_E2E") {
    throw "Explicit confirmation did not match. No database URL was requested and no staging writes were performed."
}

$SecureDatabaseUrl = Read-Host -Prompt "Paste the dedicated iec-staging PostgreSQL URL (hidden input)" -AsSecureString
$Bstr = [IntPtr]::Zero
$StagingDatabaseUrl = $null
try {
    $Bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureDatabaseUrl)
    $StagingDatabaseUrl = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Bstr)
}
finally {
    if ($Bstr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr) }
    if ($null -ne $SecureDatabaseUrl) { $SecureDatabaseUrl.Dispose() }
}

try {
    $ParsedDatabaseUrl = [Uri]::new($StagingDatabaseUrl)
    $ParsedDatabaseName = [Uri]::UnescapeDataString($ParsedDatabaseUrl.AbsolutePath.Trim('/').Split('/')[0])
}
catch {
    $StagingDatabaseUrl = $null
    throw "Database URL could not be parsed. Value suppressed; no Python application import or database write was attempted."
}
if (-not $ParsedDatabaseUrl.Scheme.StartsWith("postgresql", [StringComparison]::OrdinalIgnoreCase) -and
    $ParsedDatabaseUrl.Scheme -ne "postgres") {
    $StagingDatabaseUrl = $null
    throw "Safety stop: only PostgreSQL is permitted. No app import or database write was attempted."
}
if ($ParsedDatabaseUrl.Host.ToLowerInvariant() -ne $ExpectedHost -or $ParsedDatabaseName.ToLowerInvariant() -ne $ExpectedDatabase) {
    $StagingDatabaseUrl = $null
    throw "Safety stop: URL host/database do not match the reviewed staging target. URL value suppressed; no database operation was attempted."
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
    $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED = "true"
    $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = "true"
    $env:IEC_EXPECTED_STAGING_HOST = $ExpectedHost
    $env:IEC_EXPECTED_STAGING_DATABASE = $ExpectedDatabase
    $env:TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS = "300"
    Remove-Item Env:TTL_FIXTURE_BEARER_TOKEN -ErrorAction SilentlyContinue

    Set-Location $Backend
    Write-Host ""
    Write-Host "Running controlled risk-core staging E2E. Database URL and cursor key are not printed." -ForegroundColor Cyan
    python "tests\iec_staging_risk_core_claim_acquisition_e2e.py"
    $PythonExitCode = $LASTEXITCODE
    if ($PythonExitCode -ne 0) {
        throw "Risk-core staging E2E failed or was safely blocked (exit=$PythonExitCode). Review cleanup/preflight output before retrying."
    }
}
finally {
    $StagingDatabaseUrl = $null
    foreach ($Name in $EnvNames) {
        $OldValue = $PreviousEnvironment[$Name]
        if ($null -eq $OldValue) {
            Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($Name, $OldValue, "Process")
        }
    }
    Set-Location $PreviousLocation
}

if ($PythonExitCode -eq 0) {
    Write-Host ""
    Write-Host "IEC STAGING RISK-CORE E2E PASSED" -ForegroundColor Green
    Write-Host "All process-level staging gates and environment variables have been restored."
}
