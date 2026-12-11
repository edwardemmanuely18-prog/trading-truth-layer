$ErrorActionPreference = 'Stop'

$backend = Split-Path -Parent $PSScriptRoot
Set-Location $backend

$old = @{}
$names = @(
    'DATABASE_URL', 'PYTHONPATH', 'ENVIRONMENT',
    'TTL_IEC_CLAIM_ACQUISITION_ENABLED', 'TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE',
    'IEC_EXPECTED_STAGING_HOST', 'IEC_EXPECTED_STAGING_DATABASE'
)
foreach ($name in $names) { $old[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
$secure = $null
$ptr = [IntPtr]::Zero

try {
    $secure = Read-Host -Prompt 'Paste the ROTATED iec-staging PostgreSQL URL (hidden input)' -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    $connectionUrl = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    if ([string]::IsNullOrWhiteSpace($connectionUrl)) { throw 'No staging URL was captured.' }
    if ($connectionUrl -notmatch '^postgres(?:ql)?://') {
        throw 'Expected a raw PostgreSQL URL from the dedicated Neon iec-staging branch.'
    }

    # These values are process-scoped and deliberately keep acquisition disabled.
    $env:DATABASE_URL = $connectionUrl
    $connectionUrl = $null
    $env:ENVIRONMENT = 'test'
    $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED = 'false'
    $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = 'false'
    $env:IEC_EXPECTED_STAGING_HOST = 'ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech'
    $env:IEC_EXPECTED_STAGING_DATABASE = 'neondb'

    if ([string]::IsNullOrWhiteSpace($old['PYTHONPATH'])) {
        $env:PYTHONPATH = "$backend;$backend\app\services"
    } else {
        $env:PYTHONPATH = "$backend;$backend\app\services;$($old['PYTHONPATH'])"
    }

    python tests\iec_staging_claim_acquisition_schema_preflight.py
    if ($LASTEXITCODE -ne 0) {
        throw 'Claim-acquisition schema preflight failed. Do not start fixture acquisition.'
    }
}
finally {
    if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
    if ($null -ne $secure) { $secure.Dispose() }
    foreach ($name in $names) {
        if ($null -ne $old[$name]) { [Environment]::SetEnvironmentVariable($name, $old[$name], 'Process') }
        else { [Environment]::SetEnvironmentVariable($name, $null, 'Process') }
    }
}
