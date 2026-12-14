function Invoke-Schtasks {
    param(
        [Parameter(Mandatory = $true)][string[]]$ArgumentList,
        [switch]$IgnoreMissing
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & schtasks.exe @ArgumentList 2>&1
        $code = $LASTEXITCODE
        $text = ($output | ForEach-Object { "$_" }) -join "`n"
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($IgnoreMissing) {
        return @{ Code = 0; Text = $text }
    }
    return @{
        Code = $code
        Text = $text
    }
}

function Register-InteractiveScheduledTask {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$ScriptPath,
        [switch]$DetachWindow,
        [ValidateSet('ONCE', 'MINUTE', 'ONLOGON')]
        [string]$Schedule = 'ONCE'
    )

    if ($DetachWindow) {
        $launcher = Join-Path (Split-Path -Parent $ScriptPath) "open_interactive_console.ps1"
        $tr = "powershell.exe -ExecutionPolicy Bypass -File `"$launcher`" -ScriptPath `"$ScriptPath`""
    } else {
        $tr = "powershell.exe -NoExit -ExecutionPolicy Bypass -File `"$ScriptPath`""
    }

    Invoke-Schtasks -ArgumentList @('/End', '/TN', $Name) -IgnoreMissing | Out-Null
    Start-Sleep -Milliseconds 400

    $createArgs = @('/Create', '/TN', $Name, '/TR', $tr, '/IT', '/F')
    if ($Schedule -eq 'MINUTE') {
        $createArgs += @('/SC', 'MINUTE', '/MO', '1')
    } elseif ($Schedule -eq 'ONLOGON') {
        $createArgs += @('/SC', 'ONLOGON')
    } else {
        $createArgs += @('/SC', 'ONCE', '/ST', '23:59')
    }

    $created = Invoke-Schtasks -ArgumentList $createArgs
    if ($created.Code -ne 0) {
        throw "schtasks /Create $Name failed ($($created.Code)): $($created.Text)"
    }

    $ran = Invoke-Schtasks -ArgumentList @('/Run', '/TN', $Name)
    if ($ran.Code -ne 0) {
        throw "schtasks /Run $Name failed ($($ran.Code)): $($ran.Text)"
    }
}

function Wait-WorkerConsole {
    param(
        [Parameter(Mandatory = $true)][string]$Needle,
        [Parameter(Mandatory = $true)][string]$ScriptName,
        [int]$Seconds = 20
    )

    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        foreach ($proc in (Get-CimInstance Win32_Process)) {
            $cmd = [string]$proc.CommandLine
            if (-not $cmd) {
                continue
            }
            if ($cmd -match [regex]::Escape($Needle) -or $cmd -match [regex]::Escape($ScriptName)) {
                try {
                    $window = Get-Process -Id $proc.ProcessId -ErrorAction Stop
                    if ([int64]$window.MainWindowHandle -ne 0) {
                        return $true
                    }
                } catch {
                }
            }
        }
        Start-Sleep -Milliseconds 500
    }
    return $false
}
