param(
    [string]$RepoRoot = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = [System.IO.Path]::GetFullPath($RepoRoot)
$Backend = Join-Path $RepoRoot "backend"
$Entry = Join-Path $Backend "tests\iec_general_acquisition_local_ui_test_backend.py"
if (-not (Test-Path -LiteralPath $Entry -PathType Leaf)) { throw "Local UI E2E backend entrypoint missing. Stop." }

$HostAddress = "127.0.0.1"
$Port = 8011
$ExpectedHost = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
$ExpectedDatabase = "neondb"
$ConfirmationPhrase = "RUN_IEC_GENERAL_ACQUISITION_LOCAL_UI_TEST_BACKEND"

# Require the running Wave 17B lab. Its health/catalogue response is read-only and loopback-only.
try {
    $FixtureInfo = Invoke-RestMethod -Uri "http://127.0.0.1:8877/fixture-info" -Method Get -TimeoutSec 3
} catch {
    throw "Wave 17B lab API is not reachable at 127.0.0.1:8877. Start backend\scripts\run_iec_institutional_systems_lab_api.ps1 in another window first."
}
if ($FixtureInfo.fixture_marker -ne "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B" -or
    $FixtureInfo.network_scope -ne "LOOPBACK_ONLY" -or $FixtureInfo.persistence -ne "NONE") {
    throw "Local source API fixture identity/persistence check failed. Stop."
}
$RiskProfile = @($FixtureInfo.systems | Where-Object {
    $_.system_key -ceq "ttl-iec-wave16-sample-risk-api" -and $_.schema_version -ceq "sample-risk-v1" -and $_.source_role -ceq "RISK"
})
if ($RiskProfile.Count -ne 1) { throw "The exact reviewed sample-risk profile/schema/role is not present in the local lab. Stop." }

# Ensure the chosen local backend port is free; never terminate an existing process.
$Listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse($HostAddress), $Port)
try { $Listener.Start() }
catch { throw "Port $HostAddress`:$Port is busy. Identify its owner; this script will not stop it." }
finally { try { $Listener.Stop() } catch {} }

if ([string]::IsNullOrWhiteSpace($env:TTL_IEC_CURSOR_ENCRYPTION_KEY)) {
    throw "Stable TTL_IEC_CURSOR_ENCRYPTION_KEY is not present in this PowerShell process. Load the existing protected key; do not generate a new one."
}
$Confirmation = Read-Host "Type $ConfirmationPhrase to start the local UI-test backend"
if ($Confirmation -cne $ConfirmationPhrase) { throw "Confirmation mismatch. Local backend not started." }

$SecureDb = Read-Host "Paste the dedicated iec-staging PostgreSQL URL (hidden input)" -AsSecureString
$Bstr = [IntPtr]::Zero
$DbUrl = $null
if ($null -eq $SecureDb -or $SecureDb.Length -eq 0) { throw "Database URL is required. Stop." }
$PreviousLocation = Get-Location
$Names = @(
    "DATABASE_URL", "ENVIRONMENT", "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
    "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING",
    "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS",
    "TTL_IEC_LOCAL_UI_E2E_MODE", "TTL_IEC_LOCAL_UI_E2E_BIND_HOST", "TTL_IEC_LOCAL_UI_E2E_BIND_PORT",
    "CORS_ALLOW_ORIGINS", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE"
)
$Previous = @{}
foreach ($Name in $Names) { $Previous[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process") }
try {
    $Bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureDb)
    $DbUrl = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Bstr)
    [Environment]::SetEnvironmentVariable("DATABASE_URL", $DbUrl, "Process")

    [Environment]::SetEnvironmentVariable("ENVIRONMENT", "test", "Process")
    [Environment]::SetEnvironmentVariable("TTL_IEC_GENERAL_ACQUISITION_ENABLED", "true", "Process")
    [Environment]::SetEnvironmentVariable("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "true", "Process")
    [Environment]::SetEnvironmentVariable("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING", "true", "Process")
    [Environment]::SetEnvironmentVariable("TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "true", "Process")
    [Environment]::SetEnvironmentVariable("TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS", "300", "Process")
    [Environment]::SetEnvironmentVariable("TTL_IEC_LOCAL_UI_E2E_MODE", "true", "Process")
    [Environment]::SetEnvironmentVariable("TTL_IEC_LOCAL_UI_E2E_BIND_HOST", $HostAddress, "Process")
    [Environment]::SetEnvironmentVariable("TTL_IEC_LOCAL_UI_E2E_BIND_PORT", [string]$Port, "Process")
    [Environment]::SetEnvironmentVariable("CORS_ALLOW_ORIGINS", '["http://localhost:3002","http://127.0.0.1:3002"]', "Process")
    $Services = Join-Path $Backend "app\services"
    $Tests = Join-Path $Backend "tests"
    [Environment]::SetEnvironmentVariable("PYTHONPATH", (@($Services, $Backend, $Tests) -join [System.IO.Path]::PathSeparator), "Process")
    [Environment]::SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", "1", "Process")

    Set-Location $Backend
    Write-Host "IEC LOCAL UI E2E TEST BACKEND"
    Write-Host "Bind: 127.0.0.1:8011 only"
    Write-Host "Database target: approved iec-staging / neondb (URL not printed)"
    Write-Host "Mapping: exact RISK sample source only; process-local TEST_ONLY clone"
    Write-Host "Production GENERAL_SOURCE_MAPPING_BINDINGS: unchanged and empty"
    Write-Host "Open the dedicated frontend at http://localhost:3002 in another window."
    Write-Host "This process uses a dedicated staging database; create/use only synthetic test data."
    Write-Host "Press Ctrl+C to stop; this script restores all process environment values."
    & python -m uvicorn tests.iec_general_acquisition_local_ui_test_backend:app --host $HostAddress --port $Port --log-level warning
    if ($LASTEXITCODE -ne 0) { throw "Local UI E2E backend exited with code $LASTEXITCODE." }
}
finally {
    foreach ($Name in $Names) {
        if ($null -eq $Previous[$Name]) { Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue }
        else { [Environment]::SetEnvironmentVariable($Name, $Previous[$Name], "Process") }
    }
    if ($Bstr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr) }
    if ($null -ne $DbUrl) { $DbUrl = $null }
    if ($null -ne $SecureDb) { $SecureDb.Dispose() }
    Set-Location $PreviousLocation
}
