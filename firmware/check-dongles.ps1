#Requires -Version 5.1
<#
.SYNOPSIS
    查看已连接的优联、Bolt 和可能属于 EC34 的 USB 串口。
.EXAMPLE
    .\check-dongles.ps1
.NOTES
    只查询 Windows 即插即用设备列表。使用硬件型号匹配，忽略接收器的子接口。
    不打开 HID 或串口，不查询配对列表，不显示序列号和设备实例路径。
    USB 型号参考
    https://github.com/torvalds/linux/blob/master/drivers/hid/hid-ids.h
    https://github.com/pwr-Solaar/Solaar/blob/master/lib/logitech_receiver/base_usb.py
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$known = @{
    C52B = '优联 Unifying'
    C532 = '优联 Unifying'
    C548 = 'Logi Bolt'
}

function Get-Ec34UsbSummary {
    # Limit the WMI query to present Logitech USB nodes and the project's ZMK VID/PID.
    $filter = "Present = TRUE AND (DeviceID LIKE 'USB\\VID[_]046D&PID[_]%' OR DeviceID LIKE 'USB\\VID[_]1D50&PID[_]615E%')"
    $nodes = Get-CimInstance -ClassName Win32_PnPEntity -Filter $filter -Property HardwareID,Name,Status,PNPClass -ErrorAction Stop
    foreach ($node in $nodes) {
        $status = switch ([string]$node.Status) {
            'OK' { 'OK' }
            'Error' { 'Error' }
            'Degraded' { 'Degraded' }
            default { 'Unknown' }
        }
        foreach ($id in $node.HardwareID) {
            # A composite device usually has several MI_* children and multiple hardware IDs.
            if ($id -match '^USB\\VID_046D&PID_([0-9A-F]{4})(?:&REV_[0-9A-F]{4})?$') {
                $product = $Matches[1].ToUpperInvariant()
                $label = $known[$product]
                if (!$label) { $label = '其他罗技 USB 设备，类型待确认' }
                [pscustomobject]@{ Id = "046D:$product"; Label = $label; Status = $status }
                break
            }
            if ($node.PNPClass -eq 'Ports' -and
                $id -match '^USB\\VID_1D50&PID_615E(?:&REV_[0-9A-F]{4})?(?:&MI_[0-9A-F]{2})?$' -and
                $node.Name -match '(?<![A-Z0-9])(COM[1-9][0-9]{0,4})(?![A-Z0-9])') {
                $port = $Matches[1].ToUpperInvariant()
                [pscustomobject]@{ Id = '1D50:615E'; Label = "EC34 / ZMK 候选串口 $port"; Status = $status }
                break
            }
        }
    }
}

Write-Output 'EC34 连接检查（只读）'
try {
    $items = @(Get-Ec34UsbSummary | Sort-Object Id, Label)
} catch {
    Write-Output '无法读取 Windows 即插即用设备列表。请在本机 Windows PowerShell 中重试，或打开设备管理器查看硬件 ID。'
    exit 2
}
foreach ($item in $items) {
    Write-Output ('  {0}  {1}  {2}' -f $item.Id, $item.Label, $item.Status)
}

$bolt = @($items | Where-Object { $_.Id -eq '046D:C548' })
$unifying = @($items | Where-Object { $_.Id -in '046D:C52B', '046D:C532' })
if ($bolt.Count -and $unifying.Count) {
    Write-Output '同时检测到两种接收器。请在配对工具中选中本次要测试的接收器。'
} elseif ($bolt.Count) {
    Write-Output '仅识别到 Bolt 接收器。请走 Bolt 测试流程，优联测试需要单独的 Unifying 接收器。'
} elseif ($unifying.Count) {
    Write-Output '仅识别到优联接收器。请走 Unifying 测试流程，Bolt 测试需要单独的 Logi Bolt 接收器。'
} else {
    Write-Output '未识别到已知的优联或 Bolt 接收器。请核对接收器标志，插入 USB 接口后再次运行。'
}
if (@($items | Where-Object { $_.Status -ne 'OK' }).Count) {
    Write-Output '有设备状态异常或未知。请先在设备管理器中确认状态，再测试相应设备。'
}
if (@($items | Where-Object { $_.Id -eq '1D50:615E' }).Count) {
    Write-Output '多个 ZMK 设备可共用此型号编号。请通过插拔键盘前后的端口变化确认 EC34。'
} else {
    Write-Output '未发现 EC34 候选串口。查看诊断信息时，请使用 USB 数据线并确认固件启用了串口。'
}
Write-Output '此检查只确认 USB 设备是否可见，无法判断无线配对或按键传输是否成功。'
