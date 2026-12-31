[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [string]$IbkrPythonClientPath
)

$ErrorActionPreference = "Stop"
$bridgeRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $bridgeRoot

$requirementsPath = Join-Path $bridgeRoot "requirements.txt"
$configPath = Join-Path $bridgeRoot "config.json"
$bridgeScript = Join-Path $bridgeRoot "ttl_ibkr_bridge.py"
$manifestPath = Join-Path $bridgeRoot "SOURCE-MANIFEST.sha256"
$venvPath = Join-Path $bridgeRoot ".ttl-ibkr-bridge-venv"
$venvPython = Join-Path $venvPath "Scripts\python.exe"
$dependencyMarker = Join-Path $venvPath ".requirements-sha256"
$sdkMarker = Join-Path $venvPath ".ibkr-pythonclient-sha256"

foreach ($requiredPath in @($requirementsPath, $configPath, $bridgeScript)) {
    if (-not (Test-Path -LiteralPath $requiredPath -PathType Leaf)) {
        throw "Required TTL IBKR Bridge file is missing: $([IO.Path]::GetFileName($requiredPath))"
    }
}

if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
    $manifestEntries = @{}
    foreach ($line in Get-Content -LiteralPath $manifestPath -Encoding UTF8) {
        if ([string]::IsNullOrWhiteSpace($line)) { continue }
        $manifestMatch = [regex]::Match($line, '^([0-9a-fA-F]{64})  ([A-Za-z0-9._/-]+)$')
        if (-not $manifestMatch.Success) { throw "The source manifest contains an invalid entry." }
        $expectedHash = $manifestMatch.Groups[1].Value.ToLowerInvariant()
        $relativePath = $manifestMatch.Groups[2].Value
        if ($relativePath.StartsWith("/") -or $relativePath -match '(^|/)\.\.(/|$)') {
            throw "The source manifest contains an unsafe path."
        }
        if ($manifestEntries.ContainsKey($relativePath)) { throw "The source manifest contains a duplicate path." }
        $manifestEntries[$relativePath] = $true
        $nativeRelativePath = $relativePath.Replace("/", [IO.Path]::DirectorySeparatorChar)
        $targetPath = [IO.Path]::GetFullPath((Join-Path $bridgeRoot $nativeRelativePath))
        $rootPrefix = [IO.Path]::GetFullPath($bridgeRoot).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
        if (-not $targetPath.StartsWith($rootPrefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw "The source manifest path escapes the package folder."
        }
        if (-not (Test-Path -LiteralPath $targetPath -PathType Leaf)) { throw "A manifest file is missing: $relativePath" }
        $actualHash = (Get-FileHash -LiteralPath $targetPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actualHash -ne $expectedHash) { throw "Source integrity verification failed for: $relativePath" }
    }
    foreach ($required in @("Start-TTL-IBKR-Bridge.ps1", "ttl_ibkr_bridge.py", "requirements.txt", "config.json")) {
        if (-not $manifestEntries.ContainsKey($required)) { throw "The source manifest does not cover required file: $required" }
    }
    Write-Host "Source manifest verification: PASS"
} else {
    Write-Host "Source manifest: not present (reviewed local development checkout)."
}

# Use a Python runtime already installed locally; this launcher never downloads Python.
$pythonExecutable = $null
$pythonPrefixArguments = @()
$pythonProbe = "import struct,sys; print(str(sys.version_info.major)+'.'+str(sys.version_info.minor)+'|'+str(struct.calcsize('P')*8))"
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCommand) {
    $probeOutput = & $pythonCommand.Source -c $pythonProbe 2>$null
    if ($LASTEXITCODE -eq 0 -and ($probeOutput -join "").Trim() -eq "3.12|64") {
        $pythonExecutable = $pythonCommand.Source
    }
}
if (-not $pythonExecutable) {
    $launcherCommand = Get-Command py -ErrorAction SilentlyContinue
    if ($launcherCommand) {
        $probeOutput = & $launcherCommand.Source -3.12 -c $pythonProbe 2>$null
        if ($LASTEXITCODE -eq 0 -and ($probeOutput -join "").Trim() -eq "3.12|64") {
            $pythonExecutable = $launcherCommand.Source
            $pythonPrefixArguments = @("-3.12")
        }
    }
}
if (-not $pythonExecutable) { throw "Python 3.12 (64-bit) is required. Install it for the current Windows user, then retry." }

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    Write-Host "Creating a private Python 3.12 environment in the bridge folder..."
    & $pythonExecutable @pythonPrefixArguments -m venv $venvPath
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        throw "Could not create the private TTL IBKR Bridge Python environment."
    }
}
$venvProbe = & $venvPython -c $pythonProbe 2>$null
if ($LASTEXITCODE -ne 0 -or ($venvProbe -join "").Trim() -ne "3.12|64") {
    throw "The private bridge environment is not a supported 64-bit Python 3.12 environment."
}

# Locate the IBKR-issued TWS API Python source. IBKR documents this under
# <install root>\source\pythonclient. A path can also be supplied explicitly.
$requestedSdkPath = $IbkrPythonClientPath
if ([string]::IsNullOrWhiteSpace($requestedSdkPath)) { $requestedSdkPath = $env:IBKR_PYTHONCLIENT_PATH }
$sdkCandidates = @()
if (-not [string]::IsNullOrWhiteSpace($requestedSdkPath)) {
    $sdkCandidates += $requestedSdkPath
} else {
    foreach ($installRoot in (Get-ChildItem -LiteralPath "C:\" -Directory -Filter "TWS API*" -ErrorAction SilentlyContinue)) {
        $sdkCandidates += (Join-Path $installRoot.FullName "source\pythonclient")
    }
}
$resolvedSdkPath = $null
foreach ($candidate in $sdkCandidates) {
    if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
    $resolvedCandidate = [IO.Path]::GetFullPath($candidate.Trim().Trim('"'))
    $setupPath = Join-Path $resolvedCandidate "setup.py"
    $packagePath = Join-Path $resolvedCandidate "ibapi"
    if ((Test-Path -LiteralPath $setupPath -PathType Leaf) -and (Test-Path -LiteralPath $packagePath -PathType Container)) {
        $resolvedSdkPath = $resolvedCandidate
        break
    }
}
if (-not $resolvedSdkPath) {
    throw "The official IBKR TWS API Python source was not found. Install the Windows 64-bit TWS API from https://download2.interactivebrokers.com/installers/tws-api/index.html, then pass -IbkrPythonClientPath with its source\pythonclient folder when it is outside C:\TWS API <version>\source\pythonclient."
}

$sdkFiles = @(
    Get-ChildItem -LiteralPath $resolvedSdkPath -File -Recurse |
        Sort-Object FullName
)
if ($sdkFiles.Count -eq 0) {
    throw "The official IBKR Python API source folder contains no files."
}
$sdkFileHashes = @(
    foreach ($sdkFile in $sdkFiles) {
        $relativeSdkPath = $sdkFile.FullName.Substring($resolvedSdkPath.TrimEnd([IO.Path]::DirectorySeparatorChar).Length).TrimStart([IO.Path]::DirectorySeparatorChar)
        $fileDigest = (Get-FileHash -LiteralPath $sdkFile.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        "$relativeSdkPath|$fileDigest"
    }
)
$sdkHasher = [Security.Cryptography.SHA256]::Create()
try {
    $sdkDigestBytes = $sdkHasher.ComputeHash([Text.Encoding]::UTF8.GetBytes(($sdkFileHashes -join [Environment]::NewLine)))
    $sdkDigest = ([BitConverter]::ToString($sdkDigestBytes)).Replace("-", "").ToLowerInvariant()
}
finally {
    $sdkHasher.Dispose()
}
$sdkIdentity = $resolvedSdkPath + "|" + $sdkDigest
$installedSdkIdentity = ""
if (Test-Path -LiteralPath $sdkMarker -PathType Leaf) {
    $installedSdkIdentity = (Get-Content -LiteralPath $sdkMarker -Raw).Trim()
}
$versionProbe = "from importlib.metadata import version; v=version('ibapi'); print(v); raise SystemExit(0 if v.strip() else 2)"
$installedApiVersion = & $venvPython -c $versionProbe 2>$null
$apiPackageInstalled = $LASTEXITCODE -eq 0
if ($installedSdkIdentity -ne $sdkIdentity -or -not $apiPackageInstalled) {
    Write-Host "Preparing the official IBKR Python API build tools in the private environment..."
    & $venvPython -m pip install --disable-pip-version-check setuptools
    if ($LASTEXITCODE -ne 0) { throw "Could not prepare the official IBKR Python API installation tools." }

    Write-Host "Installing the official IBKR Python API source into the private environment..."
    Push-Location -LiteralPath $resolvedSdkPath
    try {
        & $venvPython -m pip install --disable-pip-version-check --no-build-isolation --force-reinstall .
        if ($LASTEXITCODE -ne 0) { throw "The official IBKR Python API package could not be installed from the supplied local source directory." }
    }
    finally {
        Pop-Location
    }
    Set-Content -LiteralPath $sdkMarker -Value $sdkIdentity -Encoding ASCII
}

$requirementsHash = (Get-FileHash -LiteralPath $requirementsPath -Algorithm SHA256).Hash.ToLowerInvariant()
$installedHash = ""
if (Test-Path -LiteralPath $dependencyMarker -PathType Leaf) {
    $installedHash = (Get-Content -LiteralPath $dependencyMarker -Raw).Trim().ToLowerInvariant()
}
if ($installedHash -ne $requirementsHash) {
    Write-Host "Installing TTL bridge HTTP dependencies into the private environment..."
    & $venvPython -m pip install --disable-pip-version-check --requirement $requirementsPath
    if ($LASTEXITCODE -ne 0) { throw "TTL bridge dependency installation failed. Check network access; Windows security settings were not changed." }
    Set-Content -LiteralPath $dependencyMarker -Value $requirementsHash -Encoding ASCII
}

$importProbe = "import httpx; import ibapi.client; from importlib.metadata import version; from app.services.evidence_acquisition.gateway_engine.adapters.ibkr_gateway_adapter import IBKRGatewayAdapter; print('IBKR Python API package version: '+version('ibapi'))"
& $venvPython -c $importProbe
if ($LASTEXITCODE -ne 0) { throw "The official IBKR API dependency or canonical Gateway adapter import check failed." }
& $venvPython $bridgeScript --version
if ($LASTEXITCODE -ne 0) { throw "The TTL IBKR Bridge version smoke test failed." }
& $venvPython $bridgeScript --help | Out-Null
if ($LASTEXITCODE -ne 0) { throw "The TTL IBKR Bridge command-line smoke test failed." }
$configProbe = "from pathlib import Path; from ttl_ibkr_bridge import load_config; load_config(Path('config.json')); print('Connection configuration validation: PASS')"
& $venvPython -c $configProbe
if ($LASTEXITCODE -ne 0) { throw "The connection-specific bridge configuration validation failed." }

if ($CheckOnly) {
    Write-Host "Pilot validation: PASS. No IBKR socket connection or TTL pairing request was made."
    return
}
Write-Host ""
Write-Host "Starting the TTL IBKR API Bridge."
Write-Host "Keep IB Gateway or Trader Workstation open and authenticated."
Write-Host "Press Ctrl+C to stop the bridge."
Write-Host ""
& $venvPython $bridgeScript --config $configPath
if ($LASTEXITCODE -ne 0) { throw "The TTL IBKR Bridge exited with code $LASTEXITCODE." }
