$ErrorActionPreference = "Continue"
try {
    $host.UI.RawUI.WindowTitle = "worker-control (keep open for Admin Restart)"
} catch {
}

$controlDir = Join-Path $PSScriptRoot ".control"
$restartScript = Join-Path $PSScriptRoot "restart_interactive_worker.ps1"
$log = Join-Path $controlDir "watcher.log"
New-Item -ItemType Directory -Force -Path $controlDir | Out-Null

function Write-Log([string]$Message) {
    $line = "{0}  {1}" -f (Get-Date -Format "HH:mm:ss"), $Message
    Write-Host $line
    Add-Content -Path $log -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue
}

Write-Log "watching $controlDir for admin restart flags"

while ($true) {
    foreach ($n in 1, 2, 3) {
        $flag = Join-Path $controlDir "restart_$n"
        if (-not (Test-Path $flag)) {
            continue
        }
        Remove-Item $flag -Force -ErrorAction SilentlyContinue
        Write-Log "restart worker_$n@host"
        try {
            & $restartScript -Number $n
            Write-Log "opened console for worker_$n@host"
            Start-Sleep -Seconds 10
        } catch {
            Write-Log "restart worker_$n failed: $_"
        }
    }
    Start-Sleep -Seconds 1
}
