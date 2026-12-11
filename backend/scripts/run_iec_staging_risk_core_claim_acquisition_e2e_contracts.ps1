$ErrorActionPreference = 'Stop'

$ProjectRoot = 'C:\PROJECTS\trading-truth-layer'
$Backend = Join-Path $ProjectRoot 'backend'
$PreviousPythonPath = $env:PYTHONPATH
$PreviousLocation = Get-Location

$CompilePaths = @(
    'tests\iec_staging_risk_core_claim_acquisition_e2e.py',
    'tests\test_iec_staging_risk_core_claim_acquisition_e2e_contract.py'
)

$BaseTests = @(
    'app\services\institutional_evidence_connectivity\tests\test_contracts.py',
    'app\services\institutional_evidence_connectivity\tests\test_pagination_checkpoint.py',
    'app\services\institutional_evidence_connectivity\tests\test_institutional_checkpoint_orchestration.py',
    'app\services\institutional_evidence_connectivity\tests\test_institutional_api_acquisition_contract.py',
    'app\services\institutional_evidence_connectivity\tests\test_source_input_lineage.py',
    'app\services\institutional_evidence_connectivity\tests\test_uea_metric_registry.py',
    'app\services\institutional_evidence_connectivity\tests\test_uea_metric_registry_readback.py',
    'app\services\institutional_evidence_connectivity\tests\test_integration_import_isolation.py',
    'app\services\institutional_evidence_connectivity\tests\test_psc_capability_contract_alignment.py',
    'app\services\institutional_evidence_connectivity\tests\test_institutional_source_dispatch.py',
    'app\services\institutional_evidence_connectivity\tests\test_acquisition_coverage.py',
    'app\services\institutional_evidence_connectivity\tests\test_capability_routing.py',
    'app\services\institutional_evidence_connectivity\tests\test_source_environment_route_enforcement.py',
    'app\services\institutional_evidence_connectivity\tests\test_service_facade.py',
    'app\services\institutional_evidence_connectivity\tests\test_uea_registration_port.py',
    'app\services\institutional_evidence_connectivity\tests\test_institutional_uea_adapter.py'
)

$MappingTests = @(
    'tests\test_iec_staging_claim_matrix_semantics.py',
    'app\services\institutional_evidence_connectivity\tests\test_iec_claim_acquisition_route.py',
    'tests\test_ucs_requirement_mapping.py',
    'tests\test_iec_staging_claim_acquisition_e2e_contract.py',
    'tests\test_iec_staging_risk_core_claim_acquisition_e2e_contract.py'
)
$RiskLoopbackTests = @('app\services\institutional_evidence_connectivity\tests\test_institutional_risk_core_loopback_e2e.py')
$SqlReadbackTests = @('app\services\institutional_evidence_connectivity\tests\test_uea_canonical_sql_readback.py')

# Repository revisions have stored this test in two locations. Prefer the
# historical backend/tests path when present; otherwise resolve a unique copy
# by basename. Never silently skip the mapping test or choose an ambiguous copy.
$ExpectedUcsTestPath = 'tests\test_ucs_requirement_mapping.py'
$ExpectedUcsTestFullPath = Join-Path $Backend $ExpectedUcsTestPath
if (-not (Test-Path -LiteralPath $ExpectedUcsTestFullPath -PathType Leaf)) {
    $UcsTestMatches = @(
        Get-ChildItem -LiteralPath $Backend -Recurse -File -Filter 'test_ucs_requirement_mapping.py' -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -notmatch '\\(\.venv|venv|node_modules|__pycache__|\.git)\\' }
    )
    if ($UcsTestMatches.Count -ne 1) {
        $MatchPaths = ($UcsTestMatches | ForEach-Object { $_.FullName }) -join '; '
        throw "UCS mapping test path is missing or ambiguous. Expected one test_ucs_requirement_mapping.py under backend; found $($UcsTestMatches.Count). Matches: $MatchPaths"
    }
    $BackendPrefix = $Backend.TrimEnd('\') + '\'
    $ResolvedUcsTestPath = $UcsTestMatches[0].FullName.Substring($BackendPrefix.Length).Replace('/', '\')
    for ($Index = 0; $Index -lt $MappingTests.Count; $Index++) {
        if ($MappingTests[$Index] -eq $ExpectedUcsTestPath) {
            $MappingTests[$Index] = $ResolvedUcsTestPath
        }
    }
    Write-Host "IEC_UCS_REQUIREMENT_MAPPING_TEST_RESOLVED: $ResolvedUcsTestPath"
}

function Invoke-PytestGroup([string]$Label, [string[]]$RelativePaths) {
    foreach ($RelativePath in $RelativePaths) {
        if (-not (Test-Path -LiteralPath $RelativePath -PathType Leaf)) {
            throw "Required test path missing for ${Label}: $RelativePath"
        }
    }
    Write-Host "========== $Label =========="
    $SavedPreference = $ErrorActionPreference
    $Lines = @()
    $Code = 2
    try {
        # Windows PowerShell 5.1 may treat native stderr warnings as terminating errors.
        $ErrorActionPreference = 'Continue'
        $Lines = @(& python -m pytest -q $RelativePaths 2>&1 | ForEach-Object { [string]$_ })
        $Code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $SavedPreference
    }
    $Lines | ForEach-Object { Write-Host $_ }
    if ($Code -ne 0) { throw "$Label failed with exit code $Code. Stop; do not run migration or staging." }
    Write-Host "${Label}: PASS"
}

try {
    if (-not (Test-Path -LiteralPath $ProjectRoot -PathType Container)) { throw "Project root missing: $ProjectRoot" }
    if (-not (Test-Path -LiteralPath $Backend -PathType Container)) { throw "Backend directory missing: $Backend" }
    foreach ($Path in ($CompilePaths + $BaseTests + $MappingTests + $RiskLoopbackTests + $SqlReadbackTests)) {
        if (-not (Test-Path -LiteralPath (Join-Path $Backend $Path) -PathType Leaf)) {
            throw "Required test/source file missing: $Path"
        }
    }

    Set-Location $Backend
    $env:PYTHONPATH = if ($PreviousPythonPath) {
        "$Backend\app\services;$Backend;$PreviousPythonPath"
    } else {
        "$Backend\app\services;$Backend"
    }

    Write-Host '========== IEC STAGING HARNESS COMPILE =========='
    python -m py_compile $CompilePaths
    if ($LASTEXITCODE -ne 0) { throw 'IEC staging harness Python compilation failed. Stop.' }
    Write-Host 'IEC_STAGING_HARNESS_PY_COMPILE: PASS'

    Invoke-PytestGroup 'IEC BASE REGRESSION SUITE (EXPECTED 153)' $BaseTests
    Invoke-PytestGroup 'STAGING MAPPING + SAFETY CONTRACTS (EXPECTED 57)' $MappingTests
    Invoke-PytestGroup 'SYNTHETIC RISK-CORE LOOPBACK (EXPECTED 2)' $RiskLoopbackTests
    Invoke-PytestGroup 'CANONICAL SQLITE REGISTRY READBACK (EXPECTED 2)' $SqlReadbackTests

    Write-Host ''
    Write-Host 'IEC_STAGING_HARNESS_LOCAL_TESTS: PASS'
    Write-Host 'No migration, configured-database operation, or staging acquisition was executed.'
}
finally {
    $env:PYTHONPATH = $PreviousPythonPath
    Set-Location $PreviousLocation
}
