$ErrorActionPreference = "Continue"

foreach ($n in 1, 2, 3) {
    schtasks /End /TN "web-service-worker$n" 2>$null | Out-Null
}

Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -match 'python' -and $_.CommandLine -match 'celery') -or
    $_.Name -eq 'Revit.exe'
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}

Write-Host "Stopped interactive workers and Revit. Control watcher is still running so Admin Restart can open new consoles."
