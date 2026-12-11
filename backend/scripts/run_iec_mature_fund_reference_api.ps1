$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ApiScript = Join-Path $RepoRoot 'backend\tests\iec_mature_fund_reference_api.py'
$BaselineScript = Join-Path $RepoRoot 'backend\tests\iec_institutional_systems_lab_api.py'
$HostAddress = '127.0.0.1'
$Port = 8878
$ConfirmationName = 'TTL_MATURE_FUND_LOCAL_CONFIRMATION'
$RequiredConfirmation = 'RUN_MERIDIAN_CROWN_MATURE_FUND_API_LOCAL'
$DefaultRunId = '079169a1964b409b'

if (-not (Test-Path -LiteralPath $ApiScript -PathType Leaf)) {
    throw "Mature fund API script not found: $ApiScript"
}
if (-not (Test-Path -LiteralPath $BaselineScript -PathType Leaf)) {
    throw "Reviewed baseline IEC API script not found: $BaselineScript. No fallback API will be substituted."
}

# Run side-by-side with the original Wave 17B fixture on 8877.
# Do not kill or modify any existing process; only check 8878 for availability.
$listener = $null
try {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
} catch {
    $listener = $null
}
if ($listener) {
    throw "Port $Port already has a listener. Choose another verified free port and create a source-policy patch for it. No process was stopped."
}

$probe = New-Object System.Net.Sockets.TcpClient
try {
    $probe.Connect($HostAddress, $Port)
    throw "Port $Port is already accepting connections. Choose another verified free port and create a source-policy patch for it. No process was stopped."
} catch [System.Net.Sockets.SocketException] {
    # Expected when the exact loopback endpoint is free.
} finally {
    $probe.Dispose()
}

Write-Host ''
Write-Host 'MERIDIAN CROWN CAPITAL PARTNERS — SYNTHETIC MATURE-FUND REFERENCE API' -ForegroundColor Cyan
Write-Host "Institution: Meridian Crown Capital Partners (Synthetic)"
Write-Host "Endpoint: http://${HostAddress}:$Port"
Write-Host 'Persistence: NONE | Network: loopback only | Source metrics: reported, not independently verified'
Write-Host 'Wave 17B stays on 8877. This API serves 12 additional Meridian Crown profiles on 8878.'
Write-Host ''
$confirmation = Read-Host "Type $RequiredConfirmation to start the local TEST API"
if ($confirmation -cne $RequiredConfirmation) {
    throw 'Start cancelled. Exact confirmation was not entered; no server was started.'
}

$oldConfirmation = [Environment]::GetEnvironmentVariable($ConfirmationName, 'Process')
$oldRunId = [Environment]::GetEnvironmentVariable('TTL_IEC_LAB_RUN_ID', 'Process')
if ([string]::IsNullOrWhiteSpace($oldRunId)) {
    $env:TTL_IEC_LAB_RUN_ID = $DefaultRunId
}
$env:TTL_MATURE_FUND_LOCAL_CONFIRMATION = $RequiredConfirmation

Push-Location $RepoRoot
try {
    Write-Host ''
    Write-Host 'Starting the confirmed loopback-only API. Press Ctrl+C to stop it.' -ForegroundColor Green
    python $ApiScript --repo-root $RepoRoot --host $HostAddress --port $Port
    if ($LASTEXITCODE -ne 0) {
        throw "Mature fund API exited with code $LASTEXITCODE. Review the source-contract/startup diagnostics above."
    }
} finally {
    Pop-Location
    if ($null -eq $oldConfirmation) {
        Remove-Item Env:\TTL_MATURE_FUND_LOCAL_CONFIRMATION -ErrorAction SilentlyContinue
    } else {
        $env:TTL_MATURE_FUND_LOCAL_CONFIRMATION = $oldConfirmation
    }
    if ($null -eq $oldRunId) {
        Remove-Item Env:\TTL_IEC_LAB_RUN_ID -ErrorAction SilentlyContinue
    } else {
        $env:TTL_IEC_LAB_RUN_ID = $oldRunId
    }
}
