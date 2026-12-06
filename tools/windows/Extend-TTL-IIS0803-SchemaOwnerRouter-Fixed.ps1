[CmdletBinding()]
param(
    [string]$RouterRoot = (Join-Path $env:USERPROFILE 'Downloads\TTL_DATABASE_TARGET_ROUTER_v1.0.0')
)

$ErrorActionPreference = 'Stop'
$ExpectedBeforeSha256 = '5F476F2BC9307B3E41CC0FFDB8772FECF8A40BFACC3E3BB6BF54B1837067766A'
$TargetPath = Join-Path $RouterRoot 'scripts\Invoke-TTLDatabaseTarget.ps1'
$Marker = '# TTL_IIS_0803_ROUTER_SQL_ALLOWLIST_V1_0_0'

function Get-Sha256Hex {
    param([Parameter(Mandatory = $true)][string]$LiteralPath)
    (Get-FileHash -LiteralPath $LiteralPath -Algorithm SHA256).Hash.ToUpperInvariant()
}

function Replace-ExactlyOnce {
    param(
        [Parameter(Mandatory = $true)][string]$Text,
        [Parameter(Mandatory = $true)][string]$Old,
        [Parameter(Mandatory = $true)][string]$New,
        [Parameter(Mandatory = $true)][string]$Label
    )
    $count = ([regex]::Matches($Text, [regex]::Escape($Old))).Count
    if ($count -ne 1) { throw "Expected exactly one '$Label' anchor; found $count. Router remains unchanged." }
    $Text.Replace($Old, $New)
}

if (-not (Test-Path -LiteralPath $TargetPath -PathType Leaf)) {
    throw "Approved standard router not found: $TargetPath"
}
$currentHash = Get-Sha256Hex $TargetPath
if ($currentHash -ne $ExpectedBeforeSha256) {
    throw "Router before-hash mismatch. Expected $ExpectedBeforeSha256; found $currentHash. No file was changed."
}

$sourceBytes = [System.IO.File]::ReadAllBytes($TargetPath)
$hasUtf8Bom = $sourceBytes.Length -ge 3 -and $sourceBytes[0] -eq 0xEF -and $sourceBytes[1] -eq 0xBB -and $sourceBytes[2] -eq 0xBF
$encoding = [System.Text.UTF8Encoding]::new($hasUtf8Bom)
$byteOffset = if ($hasUtf8Bom) { 3 } else { 0 }
$source = $encoding.GetString($sourceBytes, $byteOffset, $sourceBytes.Length - $byteOffset)
$newline = if ($source.Contains("`r`n")) { "`r`n" } else { "`n" }
if ($source.Contains($Marker)) { throw 'IIS 08-03 router extension marker already exists. Refusing duplicate application.' }

$oldExpected = @'
EXPECTED = {
    "03_preflight_automatic_public_artifact_enrollment.sql": ("17b6682acb03fadd984578b6aea6e78d405ff657e7556ef9c33e178efa6f250d", "READ_ONLY"),
    "04_install_automatic_public_artifact_enrollment.sql": ("97a4bcc21f761e99b365d6033b26936cb28616ad64c8b0841640a2e4636141f3", "DDL_INSTALL"),
    "05_verify_automatic_public_artifact_enrollment.sql": ("ef8fbba00b431e837b3ef7feeeac92c1be404aad01c63acb6cc99c40f74c1711", "READ_ONLY"),
}
'@
$newExpected = @'
EXPECTED = {
    "03_preflight_automatic_public_artifact_enrollment.sql": ("17b6682acb03fadd984578b6aea6e78d405ff657e7556ef9c33e178efa6f250d", "READ_ONLY"),
    "04_install_automatic_public_artifact_enrollment.sql": ("97a4bcc21f761e99b365d6033b26936cb28616ad64c8b0841640a2e4636141f3", "DDL_INSTALL"),
    "05_verify_automatic_public_artifact_enrollment.sql": ("ef8fbba00b431e837b3ef7feeeac92c1be404aad01c63acb6cc99c40f74c1711", "READ_ONLY"),
    "014_iis_artifact_integrity_link_v2_preflight.sql": ("979706028df58d74e83f16adeff1760dc9f4591efae6e83ab12c78cceef3f054", "IIS_READ_ONLY"),
    "014_iis_artifact_integrity_link_v2_install.sql": ("9973fa5fb5c9383af7aaa39b5af9d887600c4ab75fc9c3650d6e8b055f081576", "IIS_DDL_INSTALL"),
    "014_iis_artifact_integrity_link_v2_verify.sql": ("042a54a40d0b09dfca1284a88b7aca7a2ef649e2f45140a82fad629af2351a5d", "IIS_READ_ONLY"),
}
'@
$oldExpected = $oldExpected.Replace("`n", $newline).TrimEnd("`r", "`n")
$newExpected = $newExpected.Replace("`n", $newline).TrimEnd("`r", "`n")
$source = Replace-ExactlyOnce $source $oldExpected $newExpected 'schema-owner SQL SHA-256 allowlist'

$oldConfirmation = @'
            if ([System.IO.Path]::GetFileName($SchemaOwnerSqlPath) -eq '04_install_automatic_public_artifact_enrollment.sql') {
                $confirmation = Read-Host 'Type APPLY-AIV2-AUTOMATIC-PROOF-ENROLLMENT-1.0.4 to run the approved acceptance-branch DDL'
                if ($confirmation -cne 'APPLY-AIV2-AUTOMATIC-PROOF-ENROLLMENT-1.0.4') { throw 'SCHEMA_OWNER_DDL_CONFIRMATION_MISMATCH_NO_SQL_EXECUTED' }
            }
'@
$newConfirmation = @'
            $schemaOwnerSqlFileName = [System.IO.Path]::GetFileName($SchemaOwnerSqlPath)
            if ($schemaOwnerSqlFileName -eq '04_install_automatic_public_artifact_enrollment.sql') {
                $confirmation = Read-Host 'Type APPLY-AIV2-AUTOMATIC-PROOF-ENROLLMENT-1.0.4 to run the approved acceptance-branch DDL'
                if ($confirmation -cne 'APPLY-AIV2-AUTOMATIC-PROOF-ENROLLMENT-1.0.4') { throw 'SCHEMA_OWNER_DDL_CONFIRMATION_MISMATCH_NO_SQL_EXECUTED' }
            }
            elseif ($schemaOwnerSqlFileName -eq '014_iis_artifact_integrity_link_v2_install.sql') {
                $confirmation = Read-Host 'Type APPLY-IIS-08-03-ARTIFACT-INTEGRITY-LINK-V2 to run the additive IIS acceptance-branch DDL'
                if ($confirmation -cne 'APPLY-IIS-08-03-ARTIFACT-INTEGRITY-LINK-V2') { throw 'IIS_SCHEMA_OWNER_DDL_CONFIRMATION_MISMATCH_NO_SQL_EXECUTED' }
            }
'@
$oldConfirmation = $oldConfirmation.Replace("`n", $newline).TrimEnd("`r", "`n")
$newConfirmation = $newConfirmation.Replace("`n", $newline).TrimEnd("`r", "`n")
$source = Replace-ExactlyOnce $source $oldConfirmation $newConfirmation 'schema-owner DDL confirmation gate'

$validationPattern = '(?ms)^if mode == "READ_ONLY":\r?\n.*?(?=^if os\.environ\.get\("TTL_DATABASE_TARGET"\))'
$validationMatches = [regex]::Matches($source, $validationPattern)
if ($validationMatches.Count -ne 1) { throw "Expected one SQL transaction validator block; found $($validationMatches.Count). Router remains unchanged." }
$newValidation = @'
if mode == "READ_ONLY":
    if not normalized.startswith("-- TTL AIV2 PRODUCT-WIDE AUTOMATIC ARTIFACT PROOF ENROLLMENT 1.0.4") or "BEGIN READ ONLY;" not in normalized or not normalized.rstrip().endswith("ROLLBACK;"):
        stop("AIV2 read-only SQL transaction contract mismatch")
elif mode == "DDL_INSTALL":
    if not normalized.startswith("-- TTL AIV2 PRODUCT-WIDE AUTOMATIC ARTIFACT PROOF ENROLLMENT 1.0.4") or "BEGIN;" not in normalized or not normalized.rstrip().endswith("COMMIT;"):
        stop("AIV2 DDL transaction contract mismatch")
    if not any(word in normalized for word in ("ALTER TABLE", "CREATE POLICY", "CREATE UNIQUE INDEX")):
        stop("AIV2 additive/constraint DDL not found")
elif mode == "IIS_READ_ONLY":
    if not normalized.startswith("-- IIS-08-03 SHARED ARTIFACT-INTEGRITY LINK") or "BEGIN READ ONLY;" not in normalized or not normalized.rstrip().endswith("ROLLBACK;"):
        stop("IIS read-only SQL transaction/header contract mismatch")
    if "UPDATE " in normalized or "DELETE " in normalized:
        stop("IIS read-only SQL contains a prohibited UPDATE or DELETE statement")
elif mode == "IIS_DDL_INSTALL":
    if not normalized.startswith("-- IIS-08-03 SHARED ARTIFACT-INTEGRITY LINKAGE.") or "BEGIN;" not in normalized or not normalized.rstrip().endswith("COMMIT;"):
        stop("IIS additive DDL transaction/header contract mismatch")
    required = (
        "ALTER TABLE PUBLIC.TTL_IIS_REPORT_ARTIFACTS_V2",
        "ADD COLUMN INTEGRITY_ARTIFACT_ID UUID",
        "ADD COLUMN INTEGRITY_ARTIFACT_VERSION INTEGER",
        "ADD COLUMN INTEGRITY_MANIFEST_SHA256 CHAR(64)",
        "ADD COLUMN INTEGRITY_SIGNING_KEY_ID VARCHAR(96)",
        "FOREIGN KEY (WORKSPACE_ID, INTEGRITY_ARTIFACT_ID, INTEGRITY_ARTIFACT_VERSION)",
        "ON DELETE RESTRICT",
        "CREATE UNIQUE INDEX UQ_IIS0803_ARTIFACT_INTEGRITY_RECORD_V2",
        "TRG_IIS0803_VALIDATE_ARTIFACT_INTEGRITY_LINK_V2",
    )
    missing = [item for item in required if item not in normalized]
    if missing:
        stop("IIS additive DDL contract missing required clauses: " + ", ".join(missing))
    forbidden = (
        "DROP TABLE", "DROP COLUMN", "DELETE FROM",
        "UPDATE PUBLIC.TTL_IIS_REPORT_ARTIFACTS_V2", "GRANT ", "REVOKE ",
    )
    found = [item for item in forbidden if item in normalized]
    if found:
        stop("IIS DDL contains prohibited destructive/privilege clauses: " + ", ".join(found))
else:
    stop("unknown SQL execution mode")
'@
$newValidation = $newValidation.Replace("`n", $newline).TrimEnd("`r", "`n") + $newline
$m = $validationMatches[0]
$source = $source.Substring(0, $m.Index) + $newValidation + $source.Substring($m.Index + $m.Length)
$runnerIndex = $source.IndexOf('$SqlRunner = @''', [System.StringComparison]::Ordinal)
if ($runnerIndex -lt 0) { throw 'Could not find schema-owner SQL runner. Router remains unchanged.' }
$source = $source.Insert($runnerIndex, ($newline + '            ' + $Marker + $newline + '            '))

$tempValidation = Join-Path ([System.IO.Path]::GetTempPath()) ('ttl-iis-router-validate-' + [Guid]::NewGuid().ToString('N') + '.ps1')
try {
    [System.IO.File]::WriteAllText($tempValidation, $source, $encoding)
    $tokens = $null; $parseErrors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($tempValidation, [ref]$tokens, [ref]$parseErrors)
    if ($parseErrors.Count -gt 0) { throw (($parseErrors | ForEach-Object { $_.Message }) -join '; ') }
}
finally {
    if (Test-Path -LiteralPath $tempValidation -PathType Leaf) { Remove-Item -LiteralPath $tempValidation -Force }
}

$localAppData = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $env:USERPROFILE 'AppData\Local' }
$backupRoot = Join-Path $localAppData ('TTL\patch-backups\IIS0803_SchemaOwnerRouter_1.0.0_' + [DateTime]::UtcNow.ToString('yyyyMMdd_HHmmss_fff'))
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
$backupPath = Join-Path $backupRoot 'Invoke-TTLDatabaseTarget.ps1.before'
[System.IO.File]::Copy($TargetPath, $backupPath, $false)
if ((Get-Sha256Hex $backupPath) -ne $ExpectedBeforeSha256) { throw 'Router backup verification failed. Original router remains unchanged.' }

$stagedPath = Join-Path (Split-Path -Parent $TargetPath) ('.ttl-iis-router-stage-' + [Guid]::NewGuid().ToString('N') + '.tmp')
$replaceBackupPath = Join-Path $backupRoot 'Invoke-TTLDatabaseTarget.ps1.atomic-replace-backup'
$restoreTemp = $null
$restoreDisplacedPath = Join-Path $backupRoot 'Invoke-TTLDatabaseTarget.ps1.failed-install-displaced'
try {
    [System.IO.File]::WriteAllText($stagedPath, $source, $encoding)
    $stagedHash = Get-Sha256Hex $stagedPath
    if ($stagedHash -eq $ExpectedBeforeSha256) { throw 'Staged router did not change.' }
    if ((Get-Sha256Hex $TargetPath) -ne $ExpectedBeforeSha256) { throw 'Router changed after preflight; refusing overwrite.' }
    if (Test-Path -LiteralPath $replaceBackupPath) { throw 'Atomic replacement backup already exists.' }

    # .NET File.Replace requires a valid unused backup path; passing $null breaks Windows PowerShell 5.1.
    [System.IO.File]::Replace($stagedPath, $TargetPath, $replaceBackupPath)
    $afterHash = Get-Sha256Hex $TargetPath
    if ($afterHash -ne $stagedHash) { throw 'Post-install router hash does not match staged source.' }

    $tokens = $null; $parseErrors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($TargetPath, [ref]$tokens, [ref]$parseErrors)
    if ($parseErrors.Count -gt 0) { throw 'Post-install PowerShell parser check failed.' }
    $installedText = [System.IO.File]::ReadAllText($TargetPath, $encoding)
    foreach ($requiredText in @($Marker, 'IIS_DDL_INSTALL', 'IIS_READ_ONLY', 'APPLY-IIS-08-03-ARTIFACT-INTEGRITY-LINK-V2')) {
        if (-not $installedText.Contains($requiredText)) { throw "Post-install verification missing: $requiredText" }
    }
    if ((Get-Sha256Hex $replaceBackupPath) -ne $ExpectedBeforeSha256) { throw 'Atomic replacement backup differs from audited original.' }
}
catch {
    $currentTargetHash = $null
    if (Test-Path -LiteralPath $TargetPath -PathType Leaf) { $currentTargetHash = Get-Sha256Hex $TargetPath }

    if ($currentTargetHash -eq $stagedHash -and (Test-Path -LiteralPath $backupPath -PathType Leaf)) {
        if (Test-Path -LiteralPath $restoreDisplacedPath) { throw "Restore backup path already exists; preserve recovery source: $backupPath" }
        $restoreTemp = Join-Path (Split-Path -Parent $TargetPath) ('.ttl-iis-router-restore-' + [Guid]::NewGuid().ToString('N') + '.tmp')
        [System.IO.File]::Copy($backupPath, $restoreTemp, $false)
        [System.IO.File]::Replace($restoreTemp, $TargetPath, $restoreDisplacedPath)
        if ((Get-Sha256Hex $TargetPath) -ne $ExpectedBeforeSha256) { throw "Automatic restoration failed. Preserve recovery source: $backupPath" }
    }
    elseif ($currentTargetHash -ne $ExpectedBeforeSha256) {
        throw "Router is no longer the audited original; no overwrite attempted. Current hash: $currentTargetHash. Recovery source: $backupPath"
    }
    throw
}
finally {
    if ($restoreTemp -and (Test-Path -LiteralPath $restoreTemp -PathType Leaf)) { Remove-Item -LiteralPath $restoreTemp -Force }
    if (Test-Path -LiteralPath $stagedPath -PathType Leaf) { Remove-Item -LiteralPath $stagedPath -Force }
}

Write-Host 'TTL IIS-08-03 SCHEMA-OWNER ROUTER EXTENSION INSTALLED' -ForegroundColor Green
Write-Host "Router: $TargetPath"
Write-Host "Before SHA-256: $ExpectedBeforeSha256"
Write-Host "After SHA-256: $afterHash"
Write-Host "Verified backup: $backupPath"
Write-Host "Atomic replacement backup: $replaceBackupPath"
Write-Host 'AIV2 allowlist remains intact; only three hash-pinned IIS SQL scripts were added.'
Write-Host 'IIS SQL remains restricted to notifications_acceptance / schema_owner / neondb_owner.'
Write-Host 'IIS DDL requires APPLY-IIS-08-03-ARTIFACT-INTEGRITY-LINK-V2.'
Write-Host 'No SQL was executed and no .env, DATABASE_URL, production config, records or RLS settings were changed.'
