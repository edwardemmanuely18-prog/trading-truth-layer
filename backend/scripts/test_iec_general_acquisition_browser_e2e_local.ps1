param([string]$RepoRoot = "")
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
}
$Backend = Join-Path $RepoRoot "backend"
$E2E = Join-Path $Backend "tests\iec_general_acquisition_browser_e2e.py"
$Contracts = Join-Path $Backend "tests\test_iec_general_acquisition_browser_e2e_contract.py"

$Expected = @{
    "backend/scripts/run_iec_general_acquisition_browser_e2e.ps1" = "b5cbdb5f59ca8314fbd6a2c55f632f9101f21770a319885bda5467fc0fc6fedb"
    "backend/tests/iec_general_acquisition_browser_e2e.py" = "f1b6efc1b3e69af6db77a043bf1add121df1af217a083a875ea2a0ca5a704927"
    "backend/tests/test_iec_general_acquisition_browser_e2e_contract.py" = "0a7f894375e260252763d7979cfed507cfc7f0864c3d7cfc59b7913569ee7e6e"
}

Write-Host "WAVE_17F_LOCAL_HASH_GATE: START"
foreach ($Relative in $Expected.Keys) {
    $Path = Join-Path $RepoRoot ($Relative.Replace("/", "\"))
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Wave 17F file missing: $Relative" }
    $Actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($Expected[$Relative] -ne "TO_BE_FILLED" -and $Actual -ne $Expected[$Relative]) {
        throw "Wave 17F local hash mismatch for $Relative. Actual SHA256=$Actual"
    }
}
Write-Host "WAVE_17F_LOCAL_HASH_GATE: PASS"

$TempPyc = Join-Path $env:TEMP ("TTL_IEC_Wave17F_PyCache_" + [Guid]::NewGuid().ToString("N"))
$OldPyc = [Environment]::GetEnvironmentVariable("PYTHONPYCACHEPREFIX", "Process")
$OldPythonPath = [Environment]::GetEnvironmentVariable("PYTHONPATH", "Process")
$PreviousLocation = Get-Location
try {
    New-Item -ItemType Directory -Path $TempPyc -Force | Out-Null
    $env:PYTHONPYCACHEPREFIX = $TempPyc
    Write-Host "WAVE_17F_PYTHON_COMPILE: START"
    python -m py_compile $E2E $Contracts
    if ($LASTEXITCODE -ne 0) { throw "Wave 17F Python compile failed." }
    Write-Host "WAVE_17F_PYTHON_COMPILE: PASS"

    Write-Host "WAVE_17F_LOCAL_CONTRACT_TESTS: START"
    Set-Location $Backend
    $env:PYTHONPATH = "$Backend\app\services;$Backend;$Backend\tests"
    python -m pytest -q --tb=short tests\test_iec_general_acquisition_browser_e2e_contract.py
    if ($LASTEXITCODE -ne 0) { throw "Wave 17F local browser-E2E contract tests failed." }
    Write-Host "WAVE_17F_LOCAL_CONTRACT_TESTS: PASS"
}
finally {
    if ($null -eq $OldPyc) { Remove-Item Env:PYTHONPYCACHEPREFIX -ErrorAction SilentlyContinue } else { [Environment]::SetEnvironmentVariable("PYTHONPYCACHEPREFIX", $OldPyc, "Process") }
    if ($null -eq $OldPythonPath) { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue } else { [Environment]::SetEnvironmentVariable("PYTHONPATH", $OldPythonPath, "Process") }
    Set-Location $PreviousLocation
    Remove-Item -LiteralPath $TempPyc -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Host "WAVE_17F_LOCAL_ONLY_TESTS: PASS"
Write-Host "No DATABASE_URL requested. No database, staging, or browser E2E was executed."
