# Restrict inbound Windows Firewall rules for Enhanced BIM.
# Default is a report of planned changes. Pass -Apply to modify rules.
# Do not run this from an unattended agent session; apply later from an elevated
# local or LAN/NetBird console on the Windows host.

[CmdletBinding()]
param(
    [switch]$Apply,
    [string]$NetbirdInterfaceAlias = "wt0",
    [switch]$AllowMissingNetbird
)

$ErrorActionPreference = "Stop"

$RulePrefix = "EnhancedBIM"
$PublicTcpPorts = @(80, 443)
$PrivateTcpPorts = @(5000, 5432, 6379)
$RdpPort = 3389
$LoopbackAddresses = @("127.0.0.1", "::1")

function Test-IsAdministrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-RulePortFilter {
    param($Rule)
    return Get-NetFirewallPortFilter -AssociatedNetFirewallRule $Rule
}

function Get-RuleAddressFilter {
    param($Rule)
    return Get-NetFirewallAddressFilter -AssociatedNetFirewallRule $Rule
}

function Get-RuleApplicationFilter {
    param($Rule)
    return Get-NetFirewallApplicationFilter -AssociatedNetFirewallRule $Rule
}

function Get-RuleInterfaceFilter {
    param($Rule)
    return Get-NetFirewallInterfaceFilter -AssociatedNetFirewallRule $Rule
}

function ConvertTo-PortList {
    param($LocalPort)
    $ports = @()
    foreach ($value in @($LocalPort)) {
        if ($null -eq $value) { continue }
        $text = [string]$value
        if ($text -eq "Any" -or $text -eq "") { continue }
        foreach ($part in $text.Split(",")) {
            $trimmed = $part.Trim()
            if ($trimmed -match "^\d+$") {
                $ports += [int]$trimmed
            } elseif ($trimmed -match "^(\d+)-(\d+)$") {
                $start = [int]$Matches[1]
                $end = [int]$Matches[2]
                foreach ($wanted in @($PublicTcpPorts + $PrivateTcpPorts + @($RdpPort))) {
                    if ($wanted -ge $start -and $wanted -le $end) {
                        $ports += $wanted
                    }
                }
            }
        }
    }
    return $ports
}

function Test-PortFilterIsAny {
    param($PortFilter)
    foreach ($value in @($PortFilter.LocalPort)) {
        if ([string]$value -eq "Any") { return $true }
    }
    return $false
}

function Test-RemoteAddressIsPublic {
    param($AddressFilter)
    foreach ($value in @($AddressFilter.RemoteAddress)) {
        $text = [string]$value
        if ($text -eq "Any" -or $text -eq "*" -or $text -eq "Internet" ) {
            return $true
        }
    }
    return $false
}

function Test-IsDockerRule {
    param($Rule)
    $program = [string](Get-RuleApplicationFilter -Rule $Rule).Program
    $name = [string]$Rule.DisplayName
    $group = [string]$Rule.DisplayGroup
    return (
        $name -match "Docker" -or
        $group -match "Docker" -or
        $program -match "docker|com\.docker\.backend|Docker Desktop"
    )
}

function Test-IsRdpRule {
    param($Rule)
    $portFilter = Get-RulePortFilter -Rule $Rule
    $ports = ConvertTo-PortList -LocalPort $portFilter.LocalPort
    $name = [string]$Rule.DisplayName
    $group = [string]$Rule.DisplayGroup
    return (
        $ports -contains $RdpPort -or
        $name -match "Remote Desktop" -or
        $group -match "Remote Desktop"
    )
}

function Write-Plan {
    param([string]$Message)
    Write-Host $Message
}

function Get-NetbirdAdapter {
    param([string]$Alias)
    $exact = Get-NetAdapter -Name $Alias -ErrorAction SilentlyContinue
    if ($exact) { return $exact }
    return Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object {
        $_.InterfaceAlias -eq $Alias -or
        $_.Name -eq $Alias -or
        $_.InterfaceDescription -match "NetBird|Wintun" -or
        $_.InterfaceAlias -match "^wt0"
    } | Select-Object -First 1
}

function Ensure-FirewallRule {
    param(
        [string]$DisplayName,
        [hashtable]$Parameters
    )
    $existing = Get-NetFirewallRule -DisplayName $DisplayName -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Plan "KEEP  $DisplayName"
        if ($Apply) {
            $ruleUpdate = @{
                DisplayName = $DisplayName
                Enabled     = "True"
                Action      = "Allow"
            }
            foreach ($key in @("Protocol", "LocalPort", "RemoteAddress", "Profile")) {
                if ($Parameters.ContainsKey($key)) {
                    $ruleUpdate[$key] = $Parameters[$key]
                }
            }
            Set-NetFirewallRule @ruleUpdate | Out-Null
            if ($Parameters.ContainsKey("InterfaceAlias")) {
                $existing | Get-NetFirewallInterfaceFilter | Set-NetFirewallInterfaceFilter -InterfaceAlias $Parameters.InterfaceAlias | Out-Null
            }
        }
        return
    }
    Write-Plan "ADD   $DisplayName"
    if ($Apply) {
        New-NetFirewallRule -DisplayName $DisplayName -Direction Inbound -Action Allow -Enabled True @Parameters | Out-Null
    }
}

if ($Apply -and -not (Test-IsAdministrator)) {
    throw "Run -Apply from an elevated PowerShell on the Windows host."
}

$netbirdAdapter = Get-NetbirdAdapter -Alias $NetbirdInterfaceAlias
$netbirdAlias = if ($netbirdAdapter) { $netbirdAdapter.InterfaceAlias } else { $null }
if ($Apply -and -not $netbirdAlias -and -not $AllowMissingNetbird) {
    throw "NetBird adapter '$NetbirdInterfaceAlias' was not found. Connect NetBird, or re-run with -AllowMissingNetbird to limit RDP to the local subnet only."
}

$inboundRules = @(Get-NetFirewallRule -Direction Inbound -ErrorAction Stop)
$dockerRules = @($inboundRules | Where-Object { $_.Action -eq "Allow" -and (Test-IsDockerRule -Rule $_) })
$rdpRules = @($inboundRules | Where-Object { $_.Enabled -eq "True" -and $_.Action -eq "Allow" -and (Test-IsRdpRule -Rule $_) })

Write-Host "Enhanced BIM firewall plan"
Write-Host "Mode: $(if ($Apply) { 'APPLY' } else { 'REPORT ONLY' })"
Write-Host "Docker inbound allow rules: $($dockerRules.Count)"
Write-Host "RDP inbound allow rules: $($rdpRules.Count)"
if ($netbirdAlias) {
    Write-Host "NetBird adapter: $netbirdAlias"
} else {
    Write-Host "NetBird adapter: not found (looked for $NetbirdInterfaceAlias)"
}
Write-Host ""

foreach ($rule in $dockerRules) {
    $portFilter = Get-RulePortFilter -Rule $rule
    $ports = ConvertTo-PortList -LocalPort $portFilter.LocalPort
    $needsNarrowing = (Test-PortFilterIsAny -PortFilter $portFilter) -or
        (@($PrivateTcpPorts | Where-Object { $ports -contains $_ }).Count -gt 0) -or
        ($ports.Count -eq 0)
    if (-not $needsNarrowing -and ($ports -contains 80) -and ($ports -contains 443) -and ($ports.Count -eq 2)) {
        Write-Plan "KEEP  Docker rule already limited to 80,443: $($rule.DisplayName)"
        continue
    }
    if (-not $needsNarrowing) {
        Write-Plan "SKIP  Docker rule with unrelated ports: $($rule.DisplayName) [$($portFilter.LocalPort)]"
        continue
    }
    Write-Plan "NARROW Docker inbound allow to TCP 80,443: $($rule.DisplayName) [$($portFilter.Protocol) $($portFilter.LocalPort)]"
    if ($Apply) {
        Set-NetFirewallRule -Name $rule.Name -Protocol TCP -LocalPort $PublicTcpPorts | Out-Null
    }
}

foreach ($port in $PublicTcpPorts) {
    Ensure-FirewallRule -DisplayName "$RulePrefix Public TCP $port" -Parameters @{
        Protocol  = "TCP"
        LocalPort = $port
        Profile   = "Any"
    }
}

foreach ($port in $PrivateTcpPorts) {
    foreach ($rule in $inboundRules) {
        if ($rule.DisplayName -like "$RulePrefix *") { continue }
        if ($rule.Action -ne "Allow") { continue }
        $portFilter = Get-RulePortFilter -Rule $rule
        $ports = ConvertTo-PortList -LocalPort $portFilter.LocalPort
        if ($ports -notcontains $port) { continue }
        $addressFilter = Get-RuleAddressFilter -Rule $rule
        if (-not (Test-RemoteAddressIsPublic -AddressFilter $addressFilter)) { continue }
        Write-Plan "DISABLE public allow for TCP ${port}: $($rule.DisplayName)"
        if ($Apply) {
            Disable-NetFirewallRule -Name $rule.Name | Out-Null
        }
    }

    Ensure-FirewallRule -DisplayName "$RulePrefix Loopback TCP $port" -Parameters @{
        Protocol      = "TCP"
        LocalPort     = $port
        RemoteAddress = $LoopbackAddresses
        Profile       = "Any"
    }
}

if (-not $netbirdAlias) {
    Write-Plan "WARN  NetBird adapter missing; RDP would be limited to LocalSubnet only"
}

foreach ($rule in $rdpRules) {
    if ($rule.DisplayName -like "$RulePrefix *") { continue }
    $addressFilter = Get-RuleAddressFilter -Rule $rule
    $interfaceFilter = Get-RuleInterfaceFilter -Rule $rule
    $alreadyLocal = -not (Test-RemoteAddressIsPublic -AddressFilter $addressFilter)
    $alreadyNetbird = $netbirdAlias -and (@($interfaceFilter.InterfaceAlias) -contains $netbirdAlias)
    if ($alreadyLocal -or $alreadyNetbird) {
        Write-Plan "KEEP  RDP rule already scoped: $($rule.DisplayName)"
        continue
    }
    Write-Plan "LIMIT RDP rule to LocalSubnet: $($rule.DisplayName) [$($addressFilter.RemoteAddress)]"
    if ($Apply) {
        Set-NetFirewallRule -Name $rule.Name -RemoteAddress LocalSubnet | Out-Null
    }
}

Ensure-FirewallRule -DisplayName "$RulePrefix RDP TCP LocalSubnet" -Parameters @{
    Protocol      = "TCP"
    LocalPort     = $RdpPort
    RemoteAddress = "LocalSubnet"
    Profile       = "Any"
}
Ensure-FirewallRule -DisplayName "$RulePrefix RDP UDP LocalSubnet" -Parameters @{
    Protocol      = "UDP"
    LocalPort     = $RdpPort
    RemoteAddress = "LocalSubnet"
    Profile       = "Any"
}

if ($netbirdAlias) {
    Ensure-FirewallRule -DisplayName "$RulePrefix RDP TCP NetBird" -Parameters @{
        Protocol       = "TCP"
        LocalPort      = $RdpPort
        InterfaceAlias = $netbirdAlias
        Profile        = "Any"
    }
    Ensure-FirewallRule -DisplayName "$RulePrefix RDP UDP NetBird" -Parameters @{
        Protocol       = "UDP"
        LocalPort      = $RdpPort
        InterfaceAlias = $netbirdAlias
        Profile        = "Any"
    }
}

Write-Host ""
if ($Apply) {
    Write-Host "Firewall rules updated. Re-run this script after Docker Desktop starts if it recreates an allow-all inbound rule."
} else {
    Write-Host "Report only. Re-run with -Apply from an elevated PowerShell to change rules."
}
