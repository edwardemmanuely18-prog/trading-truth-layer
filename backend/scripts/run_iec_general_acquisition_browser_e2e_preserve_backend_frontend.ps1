$ErrorActionPreference = "Stop"

$Backend = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Backend
$PythonScript = Join-Path $Backend "tests\iec_general_acquisition_browser_e2e.py"
$FrontendRoot = Join-Path $RepoRoot "frontend"
$ExpectedHost = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
$ExpectedDatabase = "neondb"
$FixtureIP = "127.0.0.1"
$FixturePort = 8877
$ApiPort = 8765
$FrontendPort = 3000

function Assert-PortAvailable([int]$Port) {
    $Listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse("127.0.0.1"), $Port)
    try {
        $Listener.Start()
    }
    catch {
        throw "Required local E2E port 127.0.0.1:$Port is already in use. Inspect the owner; do not kill unknown processes. If this is port 8877, stop only the known sample API from its own terminal with Ctrl+C. No database URL was requested."
    }
    finally {
        try { $Listener.Stop() } catch { }
    }
}

if (-not (Test-Path -LiteralPath $PythonScript -PathType Leaf)) {
    throw "Wave 17F browser E2E harness is missing. No database URL was requested."
}
if (-not (Test-Path -LiteralPath (Join-Path $FrontendRoot "package.json") -PathType Leaf)) {
    throw "Frontend package.json is missing. No database URL was requested."
}
if (-not (Test-Path -LiteralPath (Join-Path $FrontendRoot "node_modules\next\dist\bin\next") -PathType Leaf)) {
    throw "Next.js dependencies are not installed under frontend\node_modules. Run npm install in frontend first. No database URL was requested."
}
$RequiredSupportFiles = @(
    (Join-Path $Backend "tests\iec_general_acquisition_sample_api_e2e.py"),
    (Join-Path $Backend "tests\iec_general_acquisition_sample_source_api.py"),
    (Join-Path $Backend "tests\iec_staging_claim_acquisition_e2e.py"),
    (Join-Path $Backend "tests\iec_staging_risk_core_claim_acquisition_e2e.py")
)
foreach ($SupportFile in $RequiredSupportFiles) {
    if (-not (Test-Path -LiteralPath $SupportFile -PathType Leaf)) {
        throw "Required Wave 16 E2E helper is missing: $([System.IO.Path]::GetFileName($SupportFile)). No database URL was requested."
    }
}

$EdgeCandidates = [System.Collections.Generic.List[string]]::new()
if (-not [string]::IsNullOrWhiteSpace(${env:ProgramFiles(x86)})) {
    $EdgeCandidates.Add((Join-Path ${env:ProgramFiles(x86)} "Microsoft\Edge\Application\msedge.exe"))
}
if (-not [string]::IsNullOrWhiteSpace($env:ProgramFiles)) {
    $EdgeCandidates.Add((Join-Path $env:ProgramFiles "Microsoft\Edge\Application\msedge.exe"))
}
if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    $EdgeCandidates.Add((Join-Path $env:LOCALAPPDATA "Microsoft\Edge\Application\msedge.exe"))
}
$EdgePath = $EdgeCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $EdgePath) {
    throw "Microsoft Edge was not found in standard installation locations. Browser E2E requires installed Edge. No database URL was requested."
}

# Dependency checks happen before confirmation and before prompting for DATABASE_URL.
& python -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('playwright.sync_api') else 5)" *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Python Playwright is not installed for this Python interpreter. Run 'python -m pip install playwright' and retry. Edge is already installed; no browser download is required. No database URL was requested."
}
& python -c "import uvicorn,fastapi,sqlalchemy; print('IEC_BROWSER_PYTHON_DEPENDENCIES: PASS')" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Python backend runtime dependencies are missing. No database URL was requested."
}

Assert-PortAvailable $FrontendPort
Assert-PortAvailable $ApiPort
Assert-PortAvailable $FixturePort

if ([string]::IsNullOrWhiteSpace($env:TTL_IEC_CURSOR_ENCRYPTION_KEY)) {
    throw "TTL_IEC_CURSOR_ENCRYPTION_KEY is not available in this session. Use the existing deployment-managed key; do not generate a replacement. No database URL was requested."
}

Write-Host "IEC GENERAL ACQUISITION BROWSER E2E - PRESERVE PROJECT BACKEND AND UI" -ForegroundColor Cyan
Write-Host "Browser: installed Microsoft Edge via Playwright"
Write-Host "Frontend: isolated local Next.js at http://127.0.0.1:3000 (separate build directory)"
Write-Host "API: isolated local FastAPI at http://127.0.0.1:8765"
Write-Host "Source: in-memory loopback-only sample API at http://127.0.0.1:8877"
Write-Host "Database: dedicated iec-staging PostgreSQL only"
Write-Host "Scope: operator profile navigation, source/claim selection, general acquisition, visible refs, replay, registry readback, checkpoint and cleanup"
Write-Host "Mapping: process-only TEST_ONLY binding; production GENERAL_SOURCE_MAPPING_BINDINGS remains unchanged"
Write-Host "Existing project backend 8001 and frontend 3001 remain running and are not used by this test."
Write-Host "The existing lab process on 8877 must be stopped temporarily; this runner starts the guarded in-memory Wave16 fixture on the exact approved test port and shuts it down during cleanup."
Write-Host "Production API calls: prohibited"
Write-Host ""

$Confirmation = Read-Host "Type RUN_IEC_GENERAL_ACQUISITION_BROWSER_E2E_PRESERVE_BACKEND_FRONTEND_STAGING to authorize this browser staging E2E"
if ($Confirmation -cne "RUN_IEC_GENERAL_ACQUISITION_BROWSER_E2E_PRESERVE_BACKEND_FRONTEND_STAGING") {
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
    throw "Database URL could not be parsed. Value suppressed; no database operation was attempted."
}
if (-not $ParsedDatabaseUrl.Scheme.StartsWith("postgresql", [StringComparison]::OrdinalIgnoreCase) -and $ParsedDatabaseUrl.Scheme -ne "postgres") {
    $StagingDatabaseUrl = $null
    throw "Safety stop: only PostgreSQL is permitted. No application import or database operation was attempted."
}
if ($ParsedDatabaseUrl.Host.ToLowerInvariant() -ne $ExpectedHost -or $ParsedDatabaseName.ToLowerInvariant() -ne $ExpectedDatabase) {
    $StagingDatabaseUrl = $null
    throw "Safety stop: URL host/database do not match the reviewed iec-staging target. URL value suppressed; no database operation was attempted."
}

$EnvNames = @(
    "DATABASE_URL", "PYTHONPATH", "ENVIRONMENT",
    "TTL_IEC_CLAIM_ACQUISITION_ENABLED", "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
    "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING",
    "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "IEC_EXPECTED_STAGING_HOST", "IEC_EXPECTED_STAGING_DATABASE",
    "TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS", "TTL_FIXTURE_BEARER_TOKEN",
    "CORS_ALLOW_ORIGINS", "NEXT_PUBLIC_API_BASE_URL", "NEXT_TELEMETRY_DISABLED",
    "TTL_IEC_REPO_ROOT", "TTL_IEC_BROWSER_HEADLESS", "TTL_NEXT_DIST_DIR"
)
$PreviousEnvironment = @{}
foreach ($Name in $EnvNames) { $PreviousEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process") }
$PreviousLocation = Get-Location
$PythonExitCode = 2

try {
    $env:DATABASE_URL = $StagingDatabaseUrl
    $env:PYTHONPATH = "$Backend\app\services;$Backend;$Backend\tests"
    $env:ENVIRONMENT = "test"
    $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED = "true"
    $env:TTL_IEC_GENERAL_ACQUISITION_ENABLED = "true"
    $env:TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV = "true"
    $env:TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING = "true"
    $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = "true"
    $env:IEC_EXPECTED_STAGING_HOST = $ExpectedHost
    $env:IEC_EXPECTED_STAGING_DATABASE = $ExpectedDatabase
    $env:TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS = "300"
    $env:CORS_ALLOW_ORIGINS = "http://127.0.0.1:3000,http://localhost:3000"
    $env:NEXT_PUBLIC_API_BASE_URL = "http://127.0.0.1:8765"
    $env:NEXT_TELEMETRY_DISABLED = "1"
    $env:TTL_IEC_REPO_ROOT = $RepoRoot
    # Keep this Next.js instance out of the live frontend on port 3001 (.next).
    # The isolated distDir name stays stable so tsconfig does not accumulate per-run paths.
    # Before startup, the prior generated output is moved to a timestamped archive (never deleted).
    $env:TTL_NEXT_DIST_DIR = ".next-iec-preserve-backend-e2e"
    $IsolatedDistDir = Join-Path $FrontendRoot $env:TTL_NEXT_DIST_DIR
    if ([System.IO.Path]::GetFileName($IsolatedDistDir) -cne ".next-iec-preserve-backend-e2e" -or
        [System.IO.Path]::GetFullPath((Split-Path -Parent $IsolatedDistDir)) -ne [System.IO.Path]::GetFullPath($FrontendRoot)) {
        throw "Safety stop: isolated Next.js output path does not match the reviewed direct-child directory."
    }
    if (Test-Path -LiteralPath $IsolatedDistDir -PathType Container) {
        $ArchiveStamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssZ") + "_" + [Guid]::NewGuid().ToString("N")
        $ArchivedDistDir = "$IsolatedDistDir.pre-webpack-recovery-$ArchiveStamp"
        if (Test-Path -LiteralPath $ArchivedDistDir) { throw "Generated-build archive path already exists. Stop." }
        Move-Item -LiteralPath $IsolatedDistDir -Destination $ArchivedDistDir
        Write-Host "WAVE_17F_PRIOR_ISOLATED_NEXT_BUILD_PRESERVED: True"
        Write-Host ("WAVE_17F_PRIOR_ISOLATED_NEXT_BUILD_ARCHIVE: {0}" -f $ArchivedDistDir)
    } else {
        Write-Host "WAVE_17F_PRIOR_ISOLATED_NEXT_BUILD_PRESERVED: NotRequired"
    }
    # Default to a visible Edge window for live UI review. Set to true to run headless.
    if ([string]::IsNullOrWhiteSpace($env:TTL_IEC_BROWSER_HEADLESS)) { $env:TTL_IEC_BROWSER_HEADLESS = "false" }
    Remove-Item Env:TTL_FIXTURE_BEARER_TOKEN -ErrorAction SilentlyContinue

    Set-Location $Backend
    Write-Host ""
    Write-Host "Starting controlled browser E2E. Database URL and cursor key are not printed." -ForegroundColor Cyan
    python "tests\iec_general_acquisition_browser_e2e.py"
    $PythonExitCode = $LASTEXITCODE
    if ($PythonExitCode -ne 0) {
        throw "Wave 17F browser E2E failed or was safely blocked (exit=$PythonExitCode). Inspect diagnostics and cleanup markers before retrying."
    }
}
finally {
    $StagingDatabaseUrl = $null
    foreach ($Name in $EnvNames) {
        $OldValue = $PreviousEnvironment[$Name]
        if ($null -eq $OldValue) { Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue }
        else { [Environment]::SetEnvironmentVariable($Name, $OldValue, "Process") }
    }
    Set-Location $PreviousLocation
}

if ($PythonExitCode -eq 0) {
    Write-Host ""
    Write-Host "IEC GENERAL ACQUISITION BROWSER E2E PASSED (PROJECT BACKEND AND UI PRESERVED)" -ForegroundColor Green
    Write-Host "Test-only mapping and all process-level activation gates have been restored."
}
