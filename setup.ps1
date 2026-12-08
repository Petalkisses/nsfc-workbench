$ErrorActionPreference = 'Stop'
& python -X utf8 (Join-Path $PSScriptRoot 'deploy.py') setup
exit $LASTEXITCODE
