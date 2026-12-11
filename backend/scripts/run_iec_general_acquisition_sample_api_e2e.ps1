$ErrorActionPreference = 'Stop'

$Backend = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Backend
$ScriptPath = Join-Path $Backend 'tests\iec_general_acquisition_sample_api_e2e.py'
$ExpectedHost = 'ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech'
$ExpectedDatabase = 'neondb'
$FixtureIP = '127.0.0.1'
$FixturePort = 8877

if (-not (Test-Path -LiteralPath $ScriptPath -PathType Leaf)) {
    throw 'Wave 16 general-acquisition E2E harness is missing. No database URL was requested.'
}
if ([string]::IsNullOrWhiteSpace($env:TTL_IEC_CURSOR_ENCRYPTION_KEY)) {
    throw 'TTL_IEC_CURSOR_ENCRYPTION_KEY is not available in this process. Use the existing deployment-managed key; do not generate an ephemeral key. No database URL was requested.'
}

# Confirm the fixture port is available; the Python fixture binds it later.
$Listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse($FixtureIP), $FixturePort)
try {
    $Listener.Start()
}
catch {
    throw 'Wave 16 sample API port 127.0.0.1:8877 is already in use. Inspect any prior test and cleanup before retrying. No database URL was requested.'
}
finally {
    try { $Listener.Stop() } catch { }
}

Write-Host 'IEC GENERAL ACQUISITION - WAVE 16 SAMPLE API E2E'
Write-Host 'Target: dedicated iec-staging PostgreSQL only'
Write-Host 'Sample source: in-memory, loopback-only, two-page raw RISK_SNAPSHOT plus var_99_1d API'
Write-Host 'Mapping: process-only TEST_ONLY binding; production GENERAL_SOURCE_MAPPING_BINDINGS remains unchanged'
Write-Host 'The test invokes the general-acquisitions route, not the staging-only /acquisitions route.'
Write-Host 'It validates Registry readback, metric lineage, checkpoints, replay/idempotency, and cleanup.'
Write-Host 'It does not invoke TVS, claim sufficiency, materialization, or lifecycle transitions.'
Write-Host ''

$Confirmation = Read-Host 'Type RUN_IEC_GENERAL_ACQUISITION_SAMPLE_API_STAGING_E2E to authorize this staging run'
if ($Confirmation -cne 'RUN_IEC_GENERAL_ACQUISITION_SAMPLE_API_STAGING_E2E') {
    throw 'Explicit confirmation did not match. No database URL was requested and no staging writes were performed.'
}

$SecureDatabaseUrl = Read-Host -Prompt 'Paste the dedicated iec-staging PostgreSQL URL (hidden input)' -AsSecureString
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

try {
    $ParsedDatabaseUrl = [Uri]::new($StagingDatabaseUrl)
    $DatabasePath = $ParsedDatabaseUrl.AbsolutePath.Trim('/')
    $ParsedDatabaseName = [Uri]::UnescapeDataString($DatabasePath.Split('/')[0])
}
catch {
    $StagingDatabaseUrl = $null
    throw 'Database URL could not be parsed. Value suppressed; no database operation was attempted.'
}

$Scheme = $ParsedDatabaseUrl.Scheme.ToLowerInvariant()
if (($Scheme -ne 'postgresql') -and ($Scheme -ne 'postgres')) {
    $StagingDatabaseUrl = $null
    throw 'Safety stop: only PostgreSQL is permitted. No app import or database write was attempted.'
}
if (($ParsedDatabaseUrl.Host.ToLowerInvariant() -ne $ExpectedHost) -or ($ParsedDatabaseName.ToLowerInvariant() -ne $ExpectedDatabase)) {
    $StagingDatabaseUrl = $null
    throw 'Safety stop: URL host/database do not match the reviewed staging target. URL value suppressed; no database operation was attempted.'
}

$EnvNames = @(
    'DATABASE_URL',
    'PYTHONPATH',
    'ENVIRONMENT',
    'TTL_IEC_CLAIM_ACQUISITION_ENABLED',
    'TTL_IEC_GENERAL_ACQUISITION_ENABLED',
    'TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV',
    'TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING',
    'TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE',
    'IEC_EXPECTED_STAGING_HOST',
    'IEC_EXPECTED_STAGING_DATABASE',
    'TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS',
    'TTL_FIXTURE_BEARER_TOKEN'
)
$PreviousEnvironment = @{}
foreach ($Name in $EnvNames) {
    $PreviousEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
}
$PreviousLocation = Get-Location
$PythonExitCode = 2

try {
    $env:DATABASE_URL = $StagingDatabaseUrl
    $ServicePath = Join-Path $Backend 'app\services'
    $TestsPath = Join-Path $Backend 'tests'
    $PathSeparator = [System.IO.Path]::PathSeparator
    $PathEntries = @($ServicePath, $Backend, $TestsPath)
    $env:PYTHONPATH = ($PathEntries -join $PathSeparator)
    $env:ENVIRONMENT = 'test'
    $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED = 'true'
    $env:TTL_IEC_GENERAL_ACQUISITION_ENABLED = 'true'
    $env:TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV = 'true'
    $env:TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING = 'true'
    $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = 'true'
    $env:IEC_EXPECTED_STAGING_HOST = $ExpectedHost
    $env:IEC_EXPECTED_STAGING_DATABASE = $ExpectedDatabase
    $env:TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS = '300'
    Remove-Item Env:TTL_FIXTURE_BEARER_TOKEN -ErrorAction SilentlyContinue

    Set-Location $Backend
    Write-Host ''
    Write-Host 'Running Wave 16 general-acquisition E2E. Database URL and cursor key are not printed.' -ForegroundColor Cyan
    python 'tests\iec_general_acquisition_sample_api_e2e.py'
    $PythonExitCode = $LASTEXITCODE
    if ($PythonExitCode -ne 0) {
        throw ('Wave 16 general-acquisition E2E failed or was safely blocked (exit=' + $PythonExitCode + '). Review the complete output and cleanup markers before retrying.')
    }
}
finally {
    $StagingDatabaseUrl = $null
    foreach ($Name in $EnvNames) {
        $OldValue = $PreviousEnvironment[$Name]
        if ($null -eq $OldValue) {
            Remove-Item -LiteralPath ('Env:' + $Name) -ErrorAction SilentlyContinue
        }
        else {
            [Environment]::SetEnvironmentVariable($Name, $OldValue, 'Process')
        }
    }
    Set-Location $PreviousLocation
}

if ($PythonExitCode -eq 0) {
    Write-Host ''
    Write-Host 'IEC GENERAL ACQUISITION SAMPLE API E2E PASSED' -ForegroundColor Green
    Write-Host 'All Wave 16 process-level activation gates and environment variables have been restored.'
}
