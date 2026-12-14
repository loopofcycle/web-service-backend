$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "watch_worker_control.ps1"
Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and $_.CommandLine -match 'watch_worker_control.ps1'
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}

$open = Join-Path $PSScriptRoot "open_interactive_console.ps1"
& $open -ScriptPath $script -Title "worker-control"
Write-Host "started worker-control console (keep it open so Admin Restart can open worker windows)"
