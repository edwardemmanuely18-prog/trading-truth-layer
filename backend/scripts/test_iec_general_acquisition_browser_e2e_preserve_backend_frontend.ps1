$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Backend
$PreviousLocation = Get-Location
$OldPythonPath = [Environment]::GetEnvironmentVariable("PYTHONPATH", "Process")
$OldNoBytecode = [Environment]::GetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", "Process")
$OldPycPrefix = [Environment]::GetEnvironmentVariable("PYTHONPYCACHEPREFIX", "Process")
$TempPyc = Join-Path $env:TEMP ("TTL_IEC_PreserveBackendFrontend_Pyc_" + [Guid]::NewGuid().ToString("N"))
try {
    Set-Location $RepoRoot
    $env:PYTHONPATH = "$Backend\app\services;$Backend;$Backend\tests"
    $env:PYTHONDONTWRITEBYTECODE = "1"
    $env:PYTHONPYCACHEPREFIX = $TempPyc
    New-Item -ItemType Directory -Path $TempPyc -Force | Out-Null

    Write-Host "IEC PRESERVE-BACKEND/FRONTEND E2E CONTRACT TESTS: START"
    python -m pytest -q -p no:cacheprovider --tb=short `
        "backend\tests\test_iec_general_acquisition_browser_e2e_preserve_backend_frontend_contract.py" `
        "backend\tests\test_iec_general_acquisition_browser_e2e_contract.py"
    if ($LASTEXITCODE -ne 0) { throw "Preserve-backend/frontend browser-E2E contract tests failed." }

    Write-Host "IEC PRESERVE-BACKEND/FRONTEND PYTHON SYNTAX: START"
    python -m py_compile `
        "backend\tests\iec_general_acquisition_browser_e2e.py" `
        "backend\tests\test_iec_general_acquisition_browser_e2e_preserve_backend_frontend_contract.py"
    if ($LASTEXITCODE -ne 0) { throw "Browser-E2E Python syntax compilation failed." }

    $PowerShellFiles = @(
        "backend\scripts\run_iec_general_acquisition_browser_e2e_preserve_backend_frontend.ps1",
        "backend\scripts\test_iec_general_acquisition_browser_e2e_preserve_backend_frontend.ps1"
    )
    foreach ($Relative in $PowerShellFiles) {
        $ParseTokens = $null
        $ParseErrors = $null
        [System.Management.Automation.Language.Parser]::ParseFile(
            (Join-Path $RepoRoot $Relative),
            [ref]$ParseTokens,
            [ref]$ParseErrors
        ) | Out-Null
        if ($ParseErrors.Count -gt 0) {
            $SafeErrors = ($ParseErrors | ForEach-Object { $_.Message }) -join "; "
            throw "PowerShell parse failed for $Relative : $SafeErrors"
        }
    }
    Write-Host "IEC PRESERVE-BACKEND/FRONTEND POWERSHELL PARSE: PASS"
    Write-Host "IEC PRESERVE-BACKEND/FRONTEND LOCAL TESTS: PASS"
}
finally {
    if ($null -eq $OldPythonPath) { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue } else { [Environment]::SetEnvironmentVariable("PYTHONPATH", $OldPythonPath, "Process") }
    if ($null -eq $OldNoBytecode) { Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue } else { [Environment]::SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", $OldNoBytecode, "Process") }
    if ($null -eq $OldPycPrefix) { Remove-Item Env:PYTHONPYCACHEPREFIX -ErrorAction SilentlyContinue } else { [Environment]::SetEnvironmentVariable("PYTHONPYCACHEPREFIX", $OldPycPrefix, "Process") }
    Set-Location $PreviousLocation
    Remove-Item -LiteralPath $TempPyc -Recurse -Force -ErrorAction SilentlyContinue
}
