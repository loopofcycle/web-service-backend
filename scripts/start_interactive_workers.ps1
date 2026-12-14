$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "interactive_task.ps1")

& (Join-Path $PSScriptRoot "start_worker_control.ps1")

foreach ($n in 1, 2, 3) {
    $script = Join-Path $PSScriptRoot "run_worker_$n.ps1"
    Register-InteractiveScheduledTask -Name "web-service-worker$n" -ScriptPath $script -Schedule ONCE -DetachWindow
    Write-Host "started web-service-worker$n"
    if ($n -lt 3) {
        Start-Sleep -Seconds 12
    }
}

Write-Host "Workers 1-3 launched as interactive desktop tasks from $root"
