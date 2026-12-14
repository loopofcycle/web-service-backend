param(
    [Parameter(Mandatory = $true)]
    [ValidateSet(1, 2, 3)]
    [int]$Number
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "interactive_task.ps1")

$script = Join-Path $PSScriptRoot "run_worker_$Number.ps1"
$needle = "worker_$Number@host"
$scriptName = "run_worker_$Number.ps1"
$openConsole = Join-Path $PSScriptRoot "open_interactive_console.ps1"

function Get-ProcessTreeIds([int[]]$RootIds) {
    if (-not $RootIds) {
        return @()
    }
    $all = @(Get-CimInstance Win32_Process)
    $pending = New-Object System.Collections.Queue
    $seen = @{}
    foreach ($id in $RootIds) {
        if ($id -gt 0) {
            $pending.Enqueue([int]$id)
        }
    }
    while ($pending.Count -gt 0) {
        $id = [int]$pending.Dequeue()
        if ($seen.ContainsKey($id)) {
            continue
        }
        $seen[$id] = $true
        foreach ($proc in $all) {
            if ([int]$proc.ParentProcessId -eq $id) {
                $pending.Enqueue([int]$proc.ProcessId)
            }
        }
    }
    return @($seen.Keys)
}

$roots = @()
foreach ($proc in (Get-CimInstance Win32_Process)) {
    $cmd = [string]$proc.CommandLine
    if (-not $cmd) {
        continue
    }
    if ($cmd -match [regex]::Escape($needle) -or $cmd -match [regex]::Escape($scriptName)) {
        $roots += [int]$proc.ProcessId
    }
}

$tree = @(Get-ProcessTreeIds $roots)
foreach ($id in $tree) {
    if ($id -gt 0 -and $id -ne $PID) {
        Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
    }
}
if ($tree.Count -gt 0) {
    Start-Sleep -Seconds 2
}

& $openConsole -ScriptPath $script -Title "worker_$Number@host"
$started = Wait-WorkerConsole -Needle $needle -ScriptName $scriptName -Seconds 20
if (-not $started) {
    throw "failed to open console for worker_$Number@host"
}
Write-Host "restarted worker_$Number@host"
