# Workspace-scoped command bridge loaded by the current user's PowerShell profile.
# It intercepts only `uvicorn app.main:app ...` from this TTL project. Every other
# Uvicorn command is passed through to the installed uvicorn.exe unchanged.

if (-not (Get-Variable -Name TTLNormalBackendCommandBridgeV1 -Scope Global -ErrorAction SilentlyContinue)) {
    if (Get-Command uvicorn -CommandType Function -ErrorAction SilentlyContinue) {
        throw 'A user-defined uvicorn PowerShell function already exists. TTL command bridge was not installed into this session.'
    }

    function global:uvicorn {
        $ForwardedArguments = @($args | ForEach-Object { [string]$_ })
        $ProjectRoot = 'C:\PROJECTS\trading-truth-layer'
        $BackendRoot = Join-Path $ProjectRoot 'backend'
        $CurrentDirectory = (Get-Location).Path.TrimEnd('\')
        $IsTTLDirectory = ($CurrentDirectory -ieq $ProjectRoot) -or ($CurrentDirectory -ieq $BackendRoot)
        $IsMainApplication = ($ForwardedArguments.Count -gt 0 -and $ForwardedArguments[0] -ceq 'app.main:app')

        if ($IsTTLDirectory -and $IsMainApplication) {
            $StartupScript = Join-Path $BackendRoot 'scripts\Start-TTL-Backend.ps1'
            if (-not (Test-Path -LiteralPath $StartupScript -PathType Leaf)) {
                throw 'TTL normal backend startup integration is missing. No direct Uvicorn fallback is permitted for app.main:app.'
            }
            & $StartupScript -ProjectRoot $ProjectRoot -BackendPort 8001 -UvicornArguments $ForwardedArguments
            return
        }

        $RealUvicorn = Get-Command 'uvicorn.exe' -CommandType Application -ErrorAction Stop |
            Select-Object -First 1
        & $RealUvicorn.Source @ForwardedArguments
    }

    $global:TTLNormalBackendCommandBridgeV1 = $true
}
