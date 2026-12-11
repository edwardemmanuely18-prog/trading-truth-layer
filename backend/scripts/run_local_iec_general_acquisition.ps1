$ErrorActionPreference = "Stop"

# Local-only activation profile for the existing TTL backend. This launcher uses
# the repository's normal application settings/database URL and normal login.
# It never provisions a login, substitutes a staging URL, or starts another port.
$Backend = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Backend
$PreviousLocation = Get-Location
$OldPythonPath = [Environment]::GetEnvironmentVariable("PYTHONPATH", "Process")
$Names = @(
    "ENVIRONMENT",
    "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
    "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV",
    "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING",
    "TTL_IEC_GENERAL_ACQUISITION_ALLOW_LOCAL_TEST",
    "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE",
    "TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS"
)
$OldValues = @{}
foreach ($Name in $Names) {
    $OldValues[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process")
}

try {
    Set-Location $Backend

    # Never override a configuration that explicitly identifies itself as production.
    $ConfiguredEnvironment = [string]$env:ENVIRONMENT
    if ([string]::IsNullOrWhiteSpace($ConfiguredEnvironment)) {
        foreach ($EnvFile in @((Join-Path $Backend ".env"), (Join-Path $RepoRoot ".env"))) {
            if (Test-Path -LiteralPath $EnvFile -PathType Leaf) {
                $Match = Select-String -LiteralPath $EnvFile -Pattern '^\s*ENVIRONMENT\s*=\s*["'']?([^"''#\s]+)' | Select-Object -First 1
                if ($Match) {
                    $ConfiguredEnvironment = [string]$Match.Matches[0].Groups[1].Value
                    break
                }
            }
        }
    }
    if ($ConfiguredEnvironment.Trim().ToLowerInvariant() -in @("production", "prod")) {
        throw "The current app configuration declares a production environment. Local synthetic acquisition refuses to start."
    }

    $env:PYTHONPATH = "$Backend\app\services;$Backend;$Backend\tests"

    # Resolve only non-secret database metadata using the same app configuration.
    $DbInfoRaw = python -c "import json; from app.core.db import database_url; print(json.dumps({'driver': str(database_url.drivername or ''), 'host': str(database_url.host or ''), 'database': str(database_url.database or '')}))"
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($DbInfoRaw)) {
        throw "Could not resolve the existing application's database identity. No server was started."
    }
    $DbInfo = $DbInfoRaw | ConvertFrom-Json
    if ([string]::IsNullOrWhiteSpace([string]$DbInfo.database)) {
        throw "The existing application database name could not be resolved. No server was started."
    }

    Write-Host "TTL IEC LOCAL SYNTHETIC-RISK MODE"
    Write-Host "Existing database target only (no credentials): driver=$($DbInfo.driver); host=$($DbInfo.host); database=$($DbInfo.database)"
    Write-Host "This does NOT switch the database. Do not continue if this is a production database."
    $Approval = Read-Host "Type I_CONFIRM_NON_PRODUCTION_DATABASE to continue"
    if ($Approval -cne "I_CONFIRM_NON_PRODUCTION_DATABASE") {
        throw "Non-production database confirmation not supplied. Server was not started."
    }

    $PortOwner = Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue
    if ($PortOwner) {
        throw "Port 8001 is occupied. Stop the current backend gracefully first; this script will not kill processes."
    }

    $FixtureSocket = $null
    try {
        $FixtureSocket = [System.Net.Sockets.TcpClient]::new()
        $Connect = $FixtureSocket.BeginConnect("127.0.0.1", 8877, $null, $null)
        if (-not $Connect.AsyncWaitHandle.WaitOne(1200)) {
            throw "Synthetic fixture 127.0.0.1:8877 is not reachable. No backend was started."
        }
        $FixtureSocket.EndConnect($Connect)
    }
    catch {
        throw "Synthetic fixture 127.0.0.1:8877 is not reachable. Start/check the existing fixture before continuing. No backend was started."
    }
    finally {
        if ($FixtureSocket) { $FixtureSocket.Dispose() }
    }

    if ([string]::IsNullOrWhiteSpace($env:TTL_IEC_CURSOR_ENCRYPTION_KEY)) {
        throw "Stable TTL_IEC_CURSOR_ENCRYPTION_KEY is not present in this PowerShell session. Do not regenerate it; use the original configured session."
    }

    # Local tier remains non-production. Only the exact Wave16 source/schema/role
    # and 127.0.0.1:8877 fixture can use the in-application TEST_ONLY mapping.
    $env:ENVIRONMENT = "development"
    $env:TTL_IEC_GENERAL_ACQUISITION_ENABLED = "true"
    $env:TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV = "true"
    $env:TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING = "true"
    $env:TTL_IEC_GENERAL_ACQUISITION_ALLOW_LOCAL_TEST = "true"
    $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = "true"
    $env:TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS = "600"

    # Prove the process-local activation flags did not alter the resolved DB target.
    $ActivatedDbRaw = python -c "import json; from app.core.db import database_url; print(json.dumps({'driver': str(database_url.drivername or ''), 'host': str(database_url.host or ''), 'database': str(database_url.database or '')}))"
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($ActivatedDbRaw)) {
        throw "Could not re-check database identity under the local activation profile. No server was started."
    }
    $ActivatedDb = $ActivatedDbRaw | ConvertFrom-Json
    if ([string]$ActivatedDb.driver -ne [string]$DbInfo.driver -or
        [string]$ActivatedDb.host -ne [string]$DbInfo.host -or
        [string]$ActivatedDb.database -ne [string]$DbInfo.database) {
        throw "Database target changed after local activation flags were applied. No server was started."
    }
    Write-Host "DATABASE_TARGET_STABLE_AFTER_LOCAL_FLAGS: PASS"

    Write-Host "WAVE16_LOCAL_APPLICATION_RESOLVER: ENABLED"
    Write-Host "PRODUCTION_GENERAL_SOURCE_MAPPING_BINDINGS: UNCHANGED_EMPTY"
    Write-Host "LOGIN_IDENTITY: EXISTING APPLICATION ACCOUNT (NO TEMPORARY LOGIN)"
    Write-Host "API_BIND: 127.0.0.1:8001"
    Write-Host "FRONTEND_TARGET: http://localhost:3001 (left running)"
    Write-Host "Press Ctrl+C once to stop; this launcher restores its process environment on exit."

    python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
    if ($LASTEXITCODE -ne 0) {
        throw "TTL backend exited with code $LASTEXITCODE."
    }
}
finally {
    foreach ($Name in $Names) {
        $Value = $OldValues[$Name]
        if ($null -eq $Value) {
            Remove-Item "Env:$Name" -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($Name, $Value, "Process")
        }
    }
    if ($null -eq $OldPythonPath) {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    } else {
        [Environment]::SetEnvironmentVariable("PYTHONPATH", $OldPythonPath, "Process")
    }
    Set-Location $PreviousLocation
}
