$ErrorActionPreference = "Stop"

$Backend = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Backend
$PythonRunner = Join-Path $Backend "tests\iec_general_acquisition_local_ui_test_server.py"
$ExpectedHost = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
$ExpectedDatabase = "neondb"

if (-not (Test-Path -LiteralPath $PythonRunner -PathType Leaf)) {
    throw "Wave 18 local UI test server is missing. Stop."
}
if ([string]::IsNullOrWhiteSpace($env:TTL_IEC_CURSOR_ENCRYPTION_KEY)) {
    throw "Stable TTL_IEC_CURSOR_ENCRYPTION_KEY missing from this session. Stop; do not generate or rotate a key."
}

# The existing development API must be stopped first. The frontend stays on 3001
# and continues to call 127.0.0.1:8001 from frontend/.env.local.
foreach ($Port in @(8001, 8877)) {
    $Probe = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse("127.0.0.1"), $Port)
    try { $Probe.Start() }
    catch { throw "Required local test port 127.0.0.1:$Port is busy. Stop its current process and retry. No URL was requested." }
    finally { try { $Probe.Stop() } catch { } }
}

Write-Host "IEC WAVE 18 LOCAL UI TEST SERVER"
Write-Host "Binds only to 127.0.0.1:8001; sample source binds only to 127.0.0.1:8877."
Write-Host "General acquisition is enabled only in this child process with a TEST_ONLY mapping."
Write-Host "Production GENERAL_SOURCE_MAPPING_BINDINGS remain unchanged."
Write-Host "The server snapshots selected tables and removes rows created by the test on normal Ctrl+C shutdown."
Write-Host "Do not use this runner against production or while other writers are using the dedicated staging database."
Write-Host ""

$Confirmation = Read-Host "Type RUN_IEC_LOCAL_UI_GENERAL_ACQUISITION_TEST_SERVER to authorize this local UI test"
if ($Confirmation -cne "RUN_IEC_LOCAL_UI_GENERAL_ACQUISITION_TEST_SERVER") {
    throw "Confirmation did not match. No database URL was requested."
}

$SecureDatabaseUrl = Read-Host -Prompt "Paste the dedicated iec-staging PostgreSQL URL (hidden input)" -AsSecureString
$Bstr = [IntPtr]::Zero
$DatabaseUrl = $null
try {
    $Bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureDatabaseUrl)
    $DatabaseUrl = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Bstr)
}
finally {
    if ($Bstr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr) }
    if ($null -ne $SecureDatabaseUrl) { $SecureDatabaseUrl.Dispose() }
}

try {
    $Parsed = [Uri]::new($DatabaseUrl)
    $DatabaseName = [Uri]::UnescapeDataString($Parsed.AbsolutePath.Trim('/').Split('/')[0])
}
catch {
    $DatabaseUrl = $null
    throw "Database URL could not be parsed. Value suppressed. Stop."
}
if (-not $Parsed.Scheme.StartsWith("postgresql", [StringComparison]::OrdinalIgnoreCase) -and $Parsed.Scheme -ne "postgres") {
    $DatabaseUrl = $null
    throw "Only PostgreSQL is allowed for this guarded test. Stop."
}
if ($Parsed.Host.ToLowerInvariant() -ne $ExpectedHost -or $DatabaseName.ToLowerInvariant() -ne $ExpectedDatabase) {
    $DatabaseUrl = $null
    throw "Safety stop: only the reviewed dedicated iec-staging host/database is permitted. URL suppressed."
}

$EnvNames = @(
    "DATABASE_URL", "PYTHONPATH", "ENVIRONMENT",
    "TTL_IEC_CLAIM_ACQUISITION_ENABLED", "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
    "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING",
    "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "IEC_EXPECTED_STAGING_HOST",
    "IEC_EXPECTED_STAGING_DATABASE", "TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS"
)
$Previous = @{}
foreach ($Name in $EnvNames) { $Previous[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process") }
$PreviousLocation = Get-Location
$ExitCode = 2

try {
    $env:DATABASE_URL = $DatabaseUrl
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

    Set-Location $Backend
    Write-Host "WAVE18_PROCESS_GATES: ENABLED_TEST_ONLY"
    Write-Host "Starting guarded FastAPI server for the existing frontend at localhost:3001."
Write-Host "A temporary staging owner login will be created; enter its one-time password at the hidden prompt and use the printed email in the browser."
    Write-Host "After capturing the completed/failed UI outcome, press Ctrl+C here and wait for cleanup markers."
    python "tests\iec_general_acquisition_local_ui_test_server.py"
    $ExitCode = $LASTEXITCODE
    if ($ExitCode -ne 0) {
        throw "Wave 18 local UI test server failed or was safely blocked (exit=$ExitCode). Review the output before retrying."
    }
}
finally {
    $DatabaseUrl = $null
    foreach ($Name in $EnvNames) {
        $Old = $Previous[$Name]
        if ($null -eq $Old) { Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue }
        else { [Environment]::SetEnvironmentVariable($Name, $Old, "Process") }
    }
    Set-Location $PreviousLocation
    Write-Host "WAVE18_PROCESS_ENV_RESTORED: PASS"
}
