$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$Port = if ($env:PORT) { $env:PORT } else { 18881 }

# seekdb / pyseekdb and PowerContext run in WSL, so start the app through WSL.
$linuxRoot = (wsl.exe wslpath -a ($ProjectRoot -replace '\\', '/') | Out-String).Trim()
if (-not $linuxRoot.StartsWith("/")) {
    throw "WSL workspace is not available. Install/start WSL, or use bash scripts/start_app.sh."
}

Write-Host "Starting RecallCoach on port $Port (WSL: $linuxRoot) ..." -ForegroundColor Green
if ($env:RECALLCOACH_PYTHON) {
    $command = "cd '$linuxRoot' && PYTHON='$($env:RECALLCOACH_PYTHON)' PORT=$Port bash scripts/start_app.sh"
} else {
    $command = "cd '$linuxRoot' && PORT=$Port bash scripts/start_app.sh"
}
wsl.exe bash -lc $command
