param(
    [string]$RepoRoot = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath($RepoRoot)
$Frontend = Join-Path $RepoRoot "frontend"
$Package = Join-Path $Frontend "package.json"
if (-not (Test-Path -LiteralPath $Package -PathType Leaf)) { throw "Frontend package.json missing. Stop." }
if (-not (Test-Path -LiteralPath (Join-Path $Frontend "node_modules") -PathType Container)) { throw "Frontend node_modules missing. Run the project's approved npm install workflow first." }

$HostAddress = "127.0.0.1"
$Port = 3002
$Listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse($HostAddress), $Port)
try { $Listener.Start() }
catch { throw "Port $HostAddress`:$Port is busy. Identify its owner; this script will not stop it." }
finally { try { $Listener.Stop() } catch {} }

$PreviousLocation = Get-Location
$PreviousApiBase = [Environment]::GetEnvironmentVariable("NEXT_PUBLIC_API_BASE_URL", "Process")
$PreviousDistDir = [Environment]::GetEnvironmentVariable("TTL_NEXT_DIST_DIR", "Process")
Write-Host "IEC LOCAL UI E2E FRONTEND"
Write-Host "Local frontend: http://localhost:3002"
Write-Host "API base: http://127.0.0.1:8011"
Write-Host "Isolated Next.js build directory: .next-iec-wave17c"
Write-Host "This is a separate Next.js dev process; localhost:3001 is not modified."
Write-Host "Sign in again at localhost:3002 because browser storage is origin-specific."
try {
    [Environment]::SetEnvironmentVariable("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8011", "Process")
    [Environment]::SetEnvironmentVariable("TTL_NEXT_DIST_DIR", ".next-iec-wave17c", "Process")
    Set-Location $Frontend
    & npm run dev -- --hostname $HostAddress --port $Port
    if ($LASTEXITCODE -ne 0) { throw "Local UI dev server exited with code $LASTEXITCODE." }
}
finally {
    if ($null -eq $PreviousApiBase) { Remove-Item Env:NEXT_PUBLIC_API_BASE_URL -ErrorAction SilentlyContinue }
    else { [Environment]::SetEnvironmentVariable("NEXT_PUBLIC_API_BASE_URL", $PreviousApiBase, "Process") }
    if ($null -eq $PreviousDistDir) { Remove-Item Env:TTL_NEXT_DIST_DIR -ErrorAction SilentlyContinue }
    else { [Environment]::SetEnvironmentVariable("TTL_NEXT_DIST_DIR", $PreviousDistDir, "Process") }
    Set-Location $PreviousLocation
}
