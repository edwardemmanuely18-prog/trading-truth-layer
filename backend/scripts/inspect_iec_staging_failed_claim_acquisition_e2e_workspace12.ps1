$ErrorActionPreference = "Stop"

$Backend = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Backend
$RecoveryPath = Join-Path $Backend "tests\iec_staging_claim_acquisition_recovery_workspace12_preflight.py"
$ExpectedHost = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
$ExpectedDatabase = "neondb"
$WorkspaceId = 12
$OwnerUserId = 12
$ConfirmationToken = "READONLY_IEC_E2E_PREFLIGHT_WORKSPACE_12_OWNER_12"

if (-not (Test-Path -LiteralPath $RecoveryPath -PathType Leaf)) {
    throw "Recovery helper is missing. No database operation performed."
}
Write-Host "This read-only preflight is restricted to synthetic workspace 12 / owner 12."
Write-Host "It checks synthetic identity and inventory; the deletion block has been removed."
Write-Host "It does not enable acquisition or allow fixture loopback."
$Confirmation = Read-Host "Type $ConfirmationToken to begin recovery preflight"
if ($Confirmation -cne $ConfirmationToken) {
    throw "Recovery confirmation mismatch. No database URL was requested and no operation was performed."
}

$SecureDatabaseUrl = Read-Host -Prompt "Paste the ROTATED dedicated iec-staging PostgreSQL URL (hidden input)" -AsSecureString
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
    throw "Database URL could not be parsed. Value suppressed; no app import or cleanup performed."
}
if (-not $ParsedDatabaseUrl.Scheme.StartsWith("postgresql", [StringComparison]::OrdinalIgnoreCase) -and $ParsedDatabaseUrl.Scheme -ne "postgres") {
    $StagingDatabaseUrl = $null
    throw "Only PostgreSQL is permitted. No cleanup performed."
}
if ($ParsedDatabaseUrl.Host.ToLowerInvariant() -ne $ExpectedHost -or $ParsedDatabaseName.ToLowerInvariant() -ne $ExpectedDatabase) {
    $StagingDatabaseUrl = $null
    throw "Safety stop: URL host/database do not match the reviewed iec-staging target. Value suppressed; no cleanup performed."
}

$EnvNames = @(
    "DATABASE_URL", "PYTHONPATH", "ENVIRONMENT",
    "TTL_IEC_CLAIM_ACQUISITION_ENABLED", "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE",
    "IEC_EXPECTED_STAGING_HOST", "IEC_EXPECTED_STAGING_DATABASE",
    "IEC_RECOVERY_WORKSPACE_ID", "IEC_RECOVERY_OWNER_USER_ID", "TTL_FIXTURE_BEARER_TOKEN"
)
$PreviousEnvironment = @{}
foreach ($Name in $EnvNames) { $PreviousEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process") }
$PreviousLocation = Get-Location
$PythonExitCode = 2
try {
    $env:DATABASE_URL = $StagingDatabaseUrl
    $env:PYTHONPATH = "$Backend\app\services;$Backend"
    $env:ENVIRONMENT = "test"
    $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED = "false"
    $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = "false"
    $env:IEC_EXPECTED_STAGING_HOST = $ExpectedHost
    $env:IEC_EXPECTED_STAGING_DATABASE = $ExpectedDatabase
    $env:IEC_RECOVERY_WORKSPACE_ID = [string]$WorkspaceId
    $env:IEC_RECOVERY_OWNER_USER_ID = [string]$OwnerUserId
    Remove-Item Env:TTL_FIXTURE_BEARER_TOKEN -ErrorAction SilentlyContinue
    Set-Location $Backend
    Write-Host "`nConnecting to guarded iec-staging target. URL is hidden." -ForegroundColor Cyan
    python "tests\iec_staging_claim_acquisition_recovery_workspace12_preflight.py"
    $PythonExitCode = $LASTEXITCODE
    if ($PythonExitCode -ne 0) { throw "Recovery stopped/failed (exit=$PythonExitCode). Do not rerun until the output is reviewed." }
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
    Write-Host "`nWORKSPACE12 READONLY PREFLIGHT PASSED; NO CLEANUP EXECUTED." -ForegroundColor Green
    Write-Host "Acquisition remained disabled throughout recovery."
}
