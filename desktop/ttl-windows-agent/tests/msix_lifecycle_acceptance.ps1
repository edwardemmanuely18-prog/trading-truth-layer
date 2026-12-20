[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PackagePath,

    [Parameter(Mandatory = $true)]
    [string]$PackageName
)

$ErrorActionPreference = "Stop"

function Assert-Condition {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}

function Invoke-CheckedTool {
    param([string]$Executable, [string[]]$Arguments, [string]$FailureMessage)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$FailureMessage (exit code $LASTEXITCODE)"
    }
}

function Get-InstalledTtlPackage {
    $result = Get-AppxPackage -Name $PackageName -ErrorAction SilentlyContinue | Select-Object -First 1
    return $result
}

function Invoke-IdentityProbe {
    param([string]$Mode)
    & python "tests\msix_lifecycle_identity_probe.py" $Mode
    if ($LASTEXITCODE -ne 0) {
        throw "DPAPI lifecycle probe '$Mode' failed with exit code $LASTEXITCODE."
    }
}

function Assert-InstalledPackage {
    param([string]$ExpectedVersion, [string]$ExpectedFamilyName, [string]$ExpectedPublisher)

    $installed = Get-InstalledTtlPackage
    Assert-Condition ($null -ne $installed) "TTL Windows Agent is not registered for the CI user."
    Assert-Condition ($installed.Version.ToString() -eq $ExpectedVersion) "Installed package version mismatch: expected $ExpectedVersion, got $($installed.Version)."
    Assert-Condition ($installed.PackageFamilyName -eq $ExpectedFamilyName) "Package family name changed during lifecycle operation."
    Assert-Condition ($installed.Publisher -eq $ExpectedPublisher) "Package publisher changed during lifecycle operation."
    Assert-Condition (Test-Path (Join-Path $installed.InstallLocation "TTLWindowsAgent.exe")) "Installed Agent executable is missing."
    Assert-Condition (Test-Path (Join-Path $installed.InstallLocation "TTLWindowsAgentStartup.exe")) "Installed startup launcher is missing."
    return $installed
}

function Assert-StartupTaskDisabled {
    param([string]$InstallLocation)

    $manifestPath = Join-Path $InstallLocation "AppxManifest.xml"
    [xml]$manifest = Get-Content -Path $manifestPath -Raw
    $task = $manifest.SelectSingleNode("//*[local-name()='StartupTask' and @TaskId='TTLWindowsAgentStartup']")
    Assert-Condition ($null -ne $task) "The installed package does not register TTLWindowsAgentStartup."
    Assert-Condition ($task.GetAttribute("Enabled").ToLowerInvariant() -eq "false") "The startup task is not disabled by default."
}

function Invoke-AgentVersionSmoke {
    param([string]$InstallLocation)

    $agent = Join-Path $InstallLocation "TTLWindowsAgent.exe"
    $process = Start-Process -FilePath $agent -ArgumentList "--version" -PassThru -Wait
    Assert-Condition ($process.ExitCode -eq 0) "The installed Agent --version smoke test failed with exit code $($process.ExitCode)."
}

function Invoke-UnpairedBackgroundStartupSmoke {
    param([string]$InstallLocation)

    # Windows protects executable files under the package install directory.
    # The real startup task is launched by Windows as a packaged extension;
    # direct Start-Process against its payload is not a valid activation test.
    # Exercise the exact packaged binaries from a disposable user-writable
    # directory so the frozen launcher can start its sibling Agent process.
    $launcherSmokeRoot = Join-Path $testRoot "startup-launcher-smoke"
    New-Item -ItemType Directory -Force -Path $launcherSmokeRoot | Out-Null
    Copy-Item (Join-Path $InstallLocation "TTLWindowsAgentStartup.exe") $launcherSmokeRoot -Force
    Copy-Item (Join-Path $InstallLocation "TTLWindowsAgent.exe") $launcherSmokeRoot -Force

    $launcher = Join-Path $launcherSmokeRoot "TTLWindowsAgentStartup.exe"
    $process = Start-Process -FilePath $launcher -WorkingDirectory $launcherSmokeRoot -PassThru -Wait
    Assert-Condition ($process.ExitCode -eq 0) "The packaged startup launcher returned exit code $($process.ExitCode)."

    $logFile = Join-Path $script:AgentDataRoot "logs\agent.log"
    $expectedLog = "Background sign-in launch skipped first-run activation because this Windows user has not paired the Agent yet."
    $deadline = (Get-Date).AddSeconds(30)
    $observed = $false
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $logFile) {
            $content = Get-Content -Path $logFile -Raw
            if ($content.Contains($expectedLog)) {
                $observed = $true
                break
            }
        }
        Start-Sleep -Seconds 1
    }
    Assert-Condition $observed "The unpaired startup launcher did not take the quiet background-exit path."
}

function New-TestSignedPackage {
    param(
        [string]$SourcePackage,
        [string]$DestinationPackage,
        [string]$CertificatePath,
        [string]$CertificatePassword,
        [string]$SignToolPath
    )

    Copy-Item -Path $SourcePackage -Destination $DestinationPackage -Force
    Invoke-CheckedTool -Executable $SignToolPath -Arguments @("sign", "/fd", "SHA256", "/a", "/f", $CertificatePath, "/p", $CertificatePassword, $DestinationPackage) -FailureMessage "SignTool failed to sign the CI lifecycle package."
    Invoke-CheckedTool -Executable $SignToolPath -Arguments @("verify", "/pa", "/v", $DestinationPackage) -FailureMessage "SignTool could not verify the CI lifecycle package."
}

$originalLocalAppData = $env:LOCALAPPDATA
$localAppDataBase = Join-Path $env:RUNNER_TEMP "ttl-msix-lifecycle-localappdata"
$script:AgentDataRoot = Join-Path $localAppDataBase "Trading Truth Layer\Windows Agent"
$env:LOCALAPPDATA = $localAppDataBase

$legacyRunPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$legacyRunValueName = "TTLWindowsAgent"
$legacyRunBefore = $null
$certificate = $null
$certificateThumbprint = $null
$installedPackageFullName = $null
$packageInstallAttempted = $false
$testRoot = Join-Path $env:RUNNER_TEMP "ttl-msix-lifecycle-acceptance"
$testSignedPackage = Join-Path $testRoot "TTLWindowsAgent-current-signed.msix"
$upgradeSource = Join-Path $testRoot "upgrade-source"
$upgradePackage = Join-Path $testRoot "TTLWindowsAgent-upgrade.msix"
$upgradeSignedPackage = Join-Path $testRoot "TTLWindowsAgent-upgrade-signed.msix"

try {
    Assert-Condition (Test-Path $PackagePath) "MSIX package not found: $PackagePath"
    New-Item -ItemType Directory -Force -Path $testRoot | Out-Null
    New-Item -ItemType Directory -Force -Path $localAppDataBase | Out-Null

    $legacyRunBefore = (Get-ItemProperty -Path $legacyRunPath -Name $legacyRunValueName -ErrorAction SilentlyContinue).$legacyRunValueName

    $programFilesX86 = [Environment]::GetEnvironmentVariable("ProgramFiles(x86)")
    $windowsKitRoot = Join-Path $programFilesX86 "Windows Kits\10\bin"
    $makeAppx = Get-ChildItem -Path $windowsKitRoot -Filter "MakeAppx.exe" -Recurse -ErrorAction Stop |
        Where-Object { $_.FullName -match "\\x64\\MakeAppx\.exe$" } |
        Sort-Object FullName -Descending |
        Select-Object -First 1
    $signTool = Get-ChildItem -Path $windowsKitRoot -Filter "SignTool.exe" -Recurse -ErrorAction Stop |
        Where-Object { $_.FullName -match "\\x64\\SignTool\.exe$" } |
        Sort-Object FullName -Descending |
        Select-Object -First 1
    Assert-Condition ($null -ne $makeAppx) "Windows SDK MakeAppx.exe was not found."
    Assert-Condition ($null -ne $signTool) "Windows SDK SignTool.exe was not found."

    # Read package identity from the generated package; never infer Publisher.
    $sourceUnpacked = Join-Path $testRoot "source-unpacked"
    Invoke-CheckedTool -Executable $makeAppx.FullName -Arguments @("unpack", "/p", $PackagePath, "/d", $sourceUnpacked) -FailureMessage "MakeAppx could not unpack the internal lifecycle source package."
    [xml]$sourceManifest = Get-Content -Path (Join-Path $sourceUnpacked "AppxManifest.xml") -Raw
    $identityNode = $sourceManifest.SelectSingleNode("/*[local-name()='Package']/*[local-name()='Identity']")
    Assert-Condition ($null -ne $identityNode) "The package manifest is missing its Identity element."
    Assert-Condition ($identityNode.GetAttribute("Name") -eq $PackageName) "Package identity does not match the expected internal validation identity."
    $publisher = $identityNode.GetAttribute("Publisher")
    $baseVersionText = $identityNode.GetAttribute("Version")
    Assert-Condition (-not [string]::IsNullOrWhiteSpace($publisher)) "Package Publisher is empty."

    # Short-lived CI certificate. Its Subject exactly matches the manifest Publisher.
    $certificateParameters = @{
        Type = "Custom"
        Subject = $publisher
        KeyAlgorithm = "RSA"
        KeyLength = 2048
        KeyUsage = "DigitalSignature"
        KeyExportPolicy = "Exportable"
        CertStoreLocation = "Cert:\CurrentUser\My"
        TextExtension = @(
            "2.5.29.37={text}1.3.6.1.5.5.7.3.3",
            "2.5.29.19={text}"
        )
    }
    $certificate = New-SelfSignedCertificate @certificateParameters
    $certificateThumbprint = $certificate.Thumbprint
    $certificatePfx = Join-Path $testRoot "msix-lifecycle-ci.pfx"
    $certificateCer = Join-Path $testRoot "msix-lifecycle-ci.cer"
    $certificatePassword = "ttl-msix-ci-" + [guid]::NewGuid().ToString("N")
    $securePassword = ConvertTo-SecureString -String $certificatePassword -AsPlainText -Force
    Export-PfxCertificate -Cert $certificate -FilePath $certificatePfx -Password $securePassword -Force | Out-Null
    Export-Certificate -Cert $certificate -FilePath $certificateCer -Force | Out-Null
    Import-Certificate -FilePath $certificateCer -CertStoreLocation "Cert:\LocalMachine\TrustedPeople" -ErrorAction Stop | Out-Null

    # The uploaded PR artifact remains unsigned; install only a disposable copy.
    New-TestSignedPackage -SourcePackage $PackagePath -DestinationPackage $testSignedPackage -CertificatePath $certificatePfx -CertificatePassword $certificatePassword -SignToolPath $signTool.FullName

    Write-Host "LIFECYCLE 1/5: clean per-user installation"
    Assert-Condition ($null -eq (Get-InstalledTtlPackage)) "Clean install acceptance requires the internal package to be absent before installation."
    $packageInstallAttempted = $true
    Add-AppxPackage -Path $testSignedPackage -ErrorAction Stop
    $installed = Get-InstalledTtlPackage
    Assert-Condition ($null -ne $installed) "The internal MSIX package was not registered after installation."
    $basePackageVersion = $installed.Version.ToString()
    $baseFamilyName = $installed.PackageFamilyName
    $basePublisher = $installed.Publisher
    Assert-Condition ($basePublisher -eq $publisher) "Installed package Publisher differs from the manifest Publisher."
    Assert-StartupTaskDisabled -InstallLocation $installed.InstallLocation
    Invoke-AgentVersionSmoke -InstallLocation $installed.InstallLocation

    # Exercise the packaged launcher with no local identity. It must exit quietly
    # and must not open first-run activation during a background sign-in launch.
    Invoke-UnpairedBackgroundStartupSmoke -InstallLocation $installed.InstallLocation
    Assert-Condition (-not (Test-Path (Join-Path $script:AgentDataRoot "device-identity.dpapi.json"))) "Unpaired background startup unexpectedly created a device identity."

    Invoke-IdentityProbe -Mode "seed"
    Invoke-IdentityProbe -Mode "verify"

    Write-Host "LIFECYCLE 2/5: in-place upgrade with stable package family identity"
    $baseVersion = [version]$baseVersionText
    $upgradeVersion = "{0}.{1}.{2}.{3}" -f $baseVersion.Major, $baseVersion.Minor, $baseVersion.Build, ($baseVersion.Revision + 1)

    Copy-Item -Path $sourceUnpacked -Destination $upgradeSource -Recurse -Force
    [xml]$upgradeManifest = Get-Content -Path (Join-Path $upgradeSource "AppxManifest.xml") -Raw
    $upgradeIdentity = $upgradeManifest.SelectSingleNode("/*[local-name()='Package']/*[local-name()='Identity']")
    $upgradeIdentity.SetAttribute("Version", $upgradeVersion)
    $xmlSettings = [System.Xml.XmlWriterSettings]::new()
    $xmlSettings.Encoding = [System.Text.UTF8Encoding]::new($false)
    $xmlSettings.Indent = $true
    $xmlWriter = [System.Xml.XmlWriter]::Create((Join-Path $upgradeSource "AppxManifest.xml"), $xmlSettings)
    try {
        $upgradeManifest.Save($xmlWriter)
    }
    finally {
        $xmlWriter.Dispose()
    }

    Invoke-CheckedTool -Executable $makeAppx.FullName -Arguments @("pack", "/d", $upgradeSource, "/p", $upgradePackage, "/o") -FailureMessage "MakeAppx could not build the lifecycle upgrade package."
    New-TestSignedPackage -SourcePackage $upgradePackage -DestinationPackage $upgradeSignedPackage -CertificatePath $certificatePfx -CertificatePassword $certificatePassword -SignToolPath $signTool.FullName

    Add-AppxPackage -Path $upgradeSignedPackage -ForceApplicationShutdown -ErrorAction Stop
    $upgraded = Assert-InstalledPackage -ExpectedVersion $upgradeVersion -ExpectedFamilyName $baseFamilyName -ExpectedPublisher $basePublisher
    Assert-StartupTaskDisabled -InstallLocation $upgraded.InstallLocation
    Invoke-AgentVersionSmoke -InstallLocation $upgraded.InstallLocation
    Invoke-IdentityProbe -Mode "verify"

    Write-Host "LIFECYCLE 3/5: uninstall preserves user identity and settings"
    $installedPackageFullName = $upgraded.PackageFullName
    Remove-AppxPackage -Package $installedPackageFullName -ErrorAction Stop
    $installedPackageFullName = $null
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline -and $null -ne (Get-InstalledTtlPackage)) {
        Start-Sleep -Seconds 1
    }
    Assert-Condition ($null -eq (Get-InstalledTtlPackage)) "Remove-AppxPackage did not remove the package registration."
    Invoke-IdentityProbe -Mode "verify"

    Write-Host "LIFECYCLE 4/5: reinstall retains the existing per-user DPAPI identity"
    Add-AppxPackage -Path $upgradeSignedPackage -ErrorAction Stop
    $reinstalled = Assert-InstalledPackage -ExpectedVersion $upgradeVersion -ExpectedFamilyName $baseFamilyName -ExpectedPublisher $basePublisher
    Assert-StartupTaskDisabled -InstallLocation $reinstalled.InstallLocation
    Invoke-AgentVersionSmoke -InstallLocation $reinstalled.InstallLocation
    Invoke-IdentityProbe -Mode "verify"

    Write-Host "LIFECYCLE 5/5: package removal and legacy startup registry boundary"
    $installedPackageFullName = $reinstalled.PackageFullName
    Remove-AppxPackage -Package $installedPackageFullName -ErrorAction Stop
    $installedPackageFullName = $null
    $packageInstallAttempted = $false
    Assert-Condition ($null -eq (Get-InstalledTtlPackage)) "The package remained registered after final uninstall."
    Invoke-IdentityProbe -Mode "verify"

    $legacyRunAfter = (Get-ItemProperty -Path $legacyRunPath -Name $legacyRunValueName -ErrorAction SilentlyContinue).$legacyRunValueName
    Assert-Condition ($legacyRunAfter -eq $legacyRunBefore) "MSIX install/uninstall modified the legacy HKCU Run startup entry."

    Write-Host "PASS: MSIX install, startup launcher, upgrade, DPAPI continuity, uninstall and reinstall acceptance."
}
finally {
    try {
        if ($packageInstallAttempted) {
            $remaining = Get-InstalledTtlPackage
            if ($null -ne $remaining) {
                Remove-AppxPackage -Package $remaining.PackageFullName -ErrorAction SilentlyContinue
            }
        }
    }
    catch {
        Write-Warning "Could not remove the MSIX package created by this lifecycle test during cleanup: $($_.Exception.Message)"
    }

    if ($certificateThumbprint) {
        Remove-Item -Path "Cert:\LocalMachine\TrustedPeople\$certificateThumbprint" -Force -ErrorAction SilentlyContinue
        Remove-Item -Path "Cert:\CurrentUser\My\$certificateThumbprint" -Force -ErrorAction SilentlyContinue
    }

    if (Test-Path $testRoot) {
        Remove-Item -Path $testRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path $localAppDataBase) {
        Remove-Item -Path $localAppDataBase -Recurse -Force -ErrorAction SilentlyContinue
    }
    $env:LOCALAPPDATA = $originalLocalAppData
}
