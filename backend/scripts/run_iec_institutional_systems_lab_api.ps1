$ErrorActionPreference = "Stop"

$Backend = Split-Path -Parent $PSScriptRoot
$ServerScript = Join-Path $Backend "tests\iec_institutional_systems_lab_api.py"
$HostAddress = "127.0.0.1"
$Port = 8877
$ConfirmationPhrase = "RUN_IEC_INSTITUTIONAL_SYSTEMS_LAB_LOCAL_API"
$ConfirmationEnv = "TTL_IEC_LAB_LOCAL_CONFIRMATION"

if (-not (Test-Path -LiteralPath $ServerScript -PathType Leaf)) {
    throw "Wave 17B sample API module missing. Stop."
}

# Reserve the exact loopback host/port used by the reviewed Wave 16 IEC test
# adapter. If another service (including a prior fixture) owns it, stop.
$Listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse($HostAddress), $Port)
try { $Listener.Start() }
catch { throw "Port 127.0.0.1:8877 is busy. Stop and identify the owner before launching the lab." }
finally { try { $Listener.Stop() } catch { } }

Write-Host "IEC INSTITUTIONAL SYSTEMS LAB - LOCAL ONLY"
Write-Host "Bind: $HostAddress`:$Port"
Write-Host "Profiles: 11 audited canonical categories + Portfolio source class"
Write-Host "Source record declarations: 43 across the audited canonical categories"
Write-Host "Source metric keys: 30 across the audited canonical categories"
Write-Host "Persistence: NONE (process memory only)"
Write-Host "Production mapping bindings: unchanged"
Write-Host "The API is synthetic and unauthenticated by design; never expose it outside loopback."
Write-Host "This is not a vendor connection and does not approve mappings."
Write-Host ""
$Confirmation = Read-Host "Type $ConfirmationPhrase to start this local API"
if ($Confirmation -cne $ConfirmationPhrase) {
    throw "Confirmation mismatch. API not started."
}

$PreviousLocation = Get-Location
$PreviousPath = [Environment]::GetEnvironmentVariable("PYTHONPATH", "Process")
$PreviousConfirmation = [Environment]::GetEnvironmentVariable($ConfirmationEnv, "Process")
$PreviousBytecode = [Environment]::GetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", "Process")
$TestsPath = Join-Path $Backend "tests"
$NewPathParts = @($TestsPath, $Backend)
if (-not [string]::IsNullOrWhiteSpace($PreviousPath)) { $NewPathParts += $PreviousPath }
$env:PYTHONPATH = $NewPathParts -join [System.IO.Path]::PathSeparator
$env:PYTHONDONTWRITEBYTECODE = "1"
[Environment]::SetEnvironmentVariable($ConfirmationEnv, $ConfirmationPhrase, "Process")

try {
    Set-Location $Backend
    Write-Host "Starting synthetic institutional API at http://127.0.0.1:8877"
    Write-Host "Leave this window open while testing. Press Ctrl+C to stop."
    & python "tests\iec_institutional_systems_lab_api.py" --host $HostAddress --port $Port
    if ($LASTEXITCODE -ne 0) { throw "Institutional Systems Lab exited with code $LASTEXITCODE." }
}
finally {
    if ($null -eq $PreviousPath) { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue }
    else { [Environment]::SetEnvironmentVariable("PYTHONPATH", $PreviousPath, "Process") }
    if ($null -eq $PreviousConfirmation) { Remove-Item -LiteralPath "Env:$ConfirmationEnv" -ErrorAction SilentlyContinue }
    else { [Environment]::SetEnvironmentVariable($ConfirmationEnv, $PreviousConfirmation, "Process") }
    if ($null -eq $PreviousBytecode) { Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue }
    else { [Environment]::SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", $PreviousBytecode, "Process") }
    Set-Location $PreviousLocation
}
