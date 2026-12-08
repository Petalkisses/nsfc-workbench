$ErrorActionPreference = 'Stop'
$address = 'http://127.0.0.1:8765/'
function Test-NsfcService {
    try {
        $health = Invoke-RestMethod -Uri ($address + 'api/health') -TimeoutSec 2
        return $health.app -eq 'nsfc-workbench' -and $health.status -eq 'ok'
    } catch { return $false }
}

if (-not (Test-NsfcService)) {
    $runtime = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $runtime)) { throw 'Missing .venv. Run setup.ps1 first.' }
    $storage = Join-Path $PSScriptRoot 'data'
    New-Item -ItemType Directory -Path $storage -Force | Out-Null
    $service = Start-Process -FilePath $runtime -WorkingDirectory $PSScriptRoot `
        -ArgumentList @('-X', 'utf8', 'workbench.py', 'serve') -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $storage 'server-out.log') `
        -RedirectStandardError (Join-Path $storage 'server-error.log')
    $ready = $false
    foreach ($attempt in 1..16) {
        if (Test-NsfcService) { $ready = $true; break }
        if ($service.HasExited) { break }
        Start-Sleep -Milliseconds 250
    }
    if (-not $ready) { throw 'NSFC service did not start. Check data/server-error.log.' }
}
Start-Process $address
