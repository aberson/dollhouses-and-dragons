[CmdletBinding()]
param([ipaddress]$LanIp)

$ErrorActionPreference = "Stop"
$projectDir = Split-Path -Parent $PSScriptRoot
if (-not $LanIp) {
    $routes = Get-NetIPConfiguration | Where-Object {
        $_.IPv4DefaultGateway -and $_.IPv4Address -and $_.NetAdapter.Status -eq "Up"
    } | Sort-Object { $_.NetIPv4Interface.InterfaceMetric }
    if (-not $routes) { throw "No active IPv4 gateway. Supply -LanIp with the home network IPv4 address." }
    $LanIp = [ipaddress](@($routes)[0].IPv4Address[0].IPAddress)
}
if ($LanIp.AddressFamily -ne "InterNetwork" -or [ipaddress]::IsLoopback($LanIp) -or
    $LanIp.Equals([ipaddress]::Any)) {
    throw "Supply a home network IPv4 address."
}
Push-Location (Join-Path $projectDir "frontend")
try {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "The frontend build failed." }
} finally {
    Pop-Location
}
$previousLanIp = $env:DND_LAN_IP
Push-Location $projectDir
try {
    $env:DND_LAN_IP = $LanIp.IPAddressToString
    Write-Host "Parent: http://localhost:8420/parent"
    Write-Host "Children: http://${env:DND_LAN_IP}:8420/child"
    & uv run python -m dnd.main --host 0.0.0.0 --port 8420
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    $env:DND_LAN_IP = $previousLanIp
    Pop-Location
}
