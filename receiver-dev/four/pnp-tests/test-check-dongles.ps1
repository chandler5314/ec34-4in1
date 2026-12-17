#Requires -Version 5.1
# Offline tests only. The scoped mock replaces the PnP query for every case.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
$check = Join-Path (Split-Path -Parent $PSScriptRoot) 'check-dongles.ps1'

function New-Ec34TestNode {
    param([string[]]$Ids, [string]$Class = 'USB', [string]$Name = 'SENSITIVE', [string]$Status = 'OK')
    [pscustomobject]@{ HardwareID = $Ids; PNPClass = $Class; Name = $Name; Status = $Status }
}

function Invoke-Ec34MockPreflight {
    param([object[]]$Nodes, [switch]$Fail)
    function Get-CimInstance {
        [CmdletBinding()]
        param([string]$ClassName, [string]$Filter, [string[]]$Property)
        if ($Fail) { throw 'SENSITIVE' }
        if ($ClassName -ne 'Win32_PnPEntity' -or $Filter -notmatch 'Present = TRUE' -or
            $Filter -notmatch '046D' -or $Filter -notmatch '1D50' -or $Filter -notmatch '615E' -or
            ($Property -join ',') -ne 'HardwareID,Name,Status,PNPClass') {
            throw 'Unexpected query'
        }
        $Nodes
    }
    $result = (& $check) -join [Environment]::NewLine
    if ($result -match 'SENSITIVE|MI_[0-9A-F]{2}|VID_|PID_') { throw 'Unexpected identifier in output' }
    if (!$Fail -and $result -match '无法读取') { throw 'Mock query failed' }
    $result
}

$bolt = New-Ec34TestNode -Ids 'USB\VID_046D&PID_C548&REV_0110','USB\VID_046D&PID_C548'
$child = New-Ec34TestNode -Ids 'USB\VID_046D&PID_C548&MI_02','HID\VID_046D&PID_C548'
$other = New-Ec34TestNode -Ids 'USB\VID_046D&PID_C52F'
$unifying = New-Ec34TestNode -Ids 'USB\vid_046d&pid_c52b'
$second = New-Ec34TestNode -Ids 'USB\VID_046D&PID_C532' -Status 'Error'
$port = New-Ec34TestNode -Ids 'USB\VID_1D50&PID_615E&REV_0100&MI_01','USB\VID_1D50&PID_615E&MI_01' -Class Ports -Name 'SENSITIVE (COM17)'
$otherPort = New-Ec34TestNode -Ids 'USB\VID_1D50&PID_615F&MI_01' -Class Ports -Name 'SENSITIVE (COM21)'

$output = Invoke-Ec34MockPreflight -Nodes @()
if ($output -notmatch '未识别到已知' -or $output -notmatch '未发现 EC34') { throw 'Empty' }
$output = Invoke-Ec34MockPreflight -Nodes $bolt,$child
if ($output -notmatch '仅识别到 Bolt' -or [regex]::Matches($output, '046D:C548').Count -ne 1) { throw 'Bolt' }
$output = Invoke-Ec34MockPreflight -Nodes $other,$child
if ($output -notmatch '未识别到已知' -or $output -notmatch '046D:C52F' -or $output -match '046D:C548') { throw 'Unknown or child' }
$output = Invoke-Ec34MockPreflight -Nodes $unifying,$second
if ($output -notmatch '仅识别到优联' -or $output -notmatch '046D:C532' -or $output -notmatch '状态异常') { throw 'Unifying' }
$output = Invoke-Ec34MockPreflight -Nodes $unifying,$bolt,$bolt,$port,$otherPort
if ($output -notmatch '同时检测' -or $output -notmatch '046D:C52B' -or $output -match 'COM21' -or
    [regex]::Matches($output, 'COM17').Count -ne 1 -or [regex]::Matches($output, '046D:C548').Count -ne 2) { throw 'Mixed' }
$output = Invoke-Ec34MockPreflight -Nodes @() -Fail
if ($output -notmatch '无法读取' -or $output -match '未识别到已知') { throw 'Failed query' }
Write-Output 'PASS: 6 read-only PnP scenarios, no live queries'
exit 0
