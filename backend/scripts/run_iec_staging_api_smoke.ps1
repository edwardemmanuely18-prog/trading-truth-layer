$ErrorActionPreference = 'Stop'
$backend = Split-Path -Parent $PSScriptRoot
Set-Location $backend

$previousDatabaseUrl = $env:DATABASE_URL
$previousPythonPath = $env:PYTHONPATH
$secure = $null
$ptr = [IntPtr]::Zero

try {
    $secure = Read-Host -Prompt "Paste NEW iec-staging PostgreSQL URL (input hidden)" -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    $env:DATABASE_URL = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    $env:PYTHONPATH = "$backend;$backend\app\services"

    python tests\iec_staging_api_smoke.py
    if ($LASTEXITCODE -ne 0) {
        throw "IEC staging API smoke test failed. See output above."
    }
}
finally {
    if ($ptr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }
    if ($null -ne $secure) {
        $secure.Dispose()
    }
    if ($null -ne $previousDatabaseUrl) {
        $env:DATABASE_URL = $previousDatabaseUrl
    } else {
        Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
    }
    if ($null -ne $previousPythonPath) {
        $env:PYTHONPATH = $previousPythonPath
    } else {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    }
}
