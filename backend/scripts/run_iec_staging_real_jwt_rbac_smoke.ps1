$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $PSScriptRoot)

$secure = Read-Host -Prompt "Paste the ROTATED iec-staging PostgreSQL URL" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
$oldDatabaseUrl = $env:DATABASE_URL
$oldPythonPath = $env:PYTHONPATH
$oldAcquisitionEnabled = $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED
$oldLoopbackAllowed = $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE

try {
    $connectionUrl = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    if ([string]::IsNullOrWhiteSpace($connectionUrl)) {
        throw "No staging URL was captured. Run the script again and paste the URL after the prompt appears."
    }
    if ($connectionUrl -notmatch '^postgres(?:ql)?://') {
        throw "Expected a raw PostgreSQL URL copied from Neon > Branches > iec-staging > Connect."
    }

    $env:DATABASE_URL = $connectionUrl
    $connectionUrl = $null
    $env:IEC_EXPECTED_STAGING_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
    $env:IEC_EXPECTED_STAGING_DATABASE = "neondb"
    # This smoke proves auth/RBAC and that the new route remains disabled.
    $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED = "false"
    $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = "false"
    if ([string]::IsNullOrWhiteSpace($oldPythonPath)) {
        $env:PYTHONPATH = "$PWD;$PWD\app\services"
    } else {
        $env:PYTHONPATH = "$PWD;$PWD\app\services;$oldPythonPath"
    }

    python tests\iec_staging_real_jwt_rbac_smoke.py
    if ($LASTEXITCODE -ne 0) {
        throw "IEC staging real JWT/RBAC smoke test failed. Do not run acquisition tests."
    }
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    if ($null -ne $oldDatabaseUrl) { $env:DATABASE_URL = $oldDatabaseUrl }
    else { Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue }
    if ($null -ne $oldPythonPath) { $env:PYTHONPATH = $oldPythonPath }
    else { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue }
    Remove-Item Env:IEC_EXPECTED_STAGING_HOST -ErrorAction SilentlyContinue
    Remove-Item Env:IEC_EXPECTED_STAGING_DATABASE -ErrorAction SilentlyContinue
    if ($null -ne $oldAcquisitionEnabled) { $env:TTL_IEC_CLAIM_ACQUISITION_ENABLED = $oldAcquisitionEnabled }
    else { Remove-Item Env:TTL_IEC_CLAIM_ACQUISITION_ENABLED -ErrorAction SilentlyContinue }
    if ($null -ne $oldLoopbackAllowed) { $env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE = $oldLoopbackAllowed }
    else { Remove-Item Env:TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE -ErrorAction SilentlyContinue }
    $secure.Dispose()
}
