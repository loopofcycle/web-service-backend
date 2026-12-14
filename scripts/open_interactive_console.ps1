param(
    [Parameter(Mandatory = $true)]
    [string]$ScriptPath,
    [string]$Title = "worker"
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $ScriptPath)) {
    throw "script not found: $ScriptPath"
}

$repoRoot = Split-Path -Parent (Split-Path -Parent $ScriptPath)
Start-Process -FilePath "powershell.exe" -WorkingDirectory $repoRoot -WindowStyle Normal -ArgumentList @(
    "-NoExit",
    "-ExecutionPolicy", "Bypass",
    "-File", $ScriptPath
)
