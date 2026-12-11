$ErrorActionPreference = 'Stop'
$backend = Split-Path -Parent $PSScriptRoot
Set-Location $backend

$oldDatabaseUrl = $env:DATABASE_URL
$oldPythonPath = $env:PYTHONPATH
$oldExpectedHost = $env:IEC_EXPECTED_STAGING_HOST
$oldExpectedDb = $env:IEC_EXPECTED_STAGING_DATABASE
$secure = $null
$ptr = [IntPtr]::Zero

try {
    $secure = Read-Host -Prompt 'Paste ROTATED iec-staging PostgreSQL URL (hidden)' -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    $env:DATABASE_URL = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    $env:IEC_EXPECTED_STAGING_HOST = 'ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech'
    $env:IEC_EXPECTED_STAGING_DATABASE = 'neondb'
    $env:PYTHONPATH = "$backend;$backend\app\services"

    python tests\iec_staging_event_delivery_smoke.py
    if ($LASTEXITCODE -ne 0) {
        throw 'IEC staging event-delivery smoke test failed. Do not enable acquisition.'
    }
}
finally {
    if ($ptr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }
    if ($null -ne $secure) { $secure.Dispose() }
    if ($null -ne $oldDatabaseUrl) { $env:DATABASE_URL = $oldDatabaseUrl }
    else { Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue }
    if ($null -ne $oldPythonPath) { $env:PYTHONPATH = $oldPythonPath }
    else { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue }
    if ($null -ne $oldExpectedHost) { $env:IEC_EXPECTED_STAGING_HOST = $oldExpectedHost }
    else { Remove-Item Env:IEC_EXPECTED_STAGING_HOST -ErrorAction SilentlyContinue }
    if ($null -ne $oldExpectedDb) { $env:IEC_EXPECTED_STAGING_DATABASE = $oldExpectedDb }
    else { Remove-Item Env:IEC_EXPECTED_STAGING_DATABASE -ErrorAction SilentlyContinue }
}
