#Requires -Version 5.0
<#
.SYNOPSIS
List matching USB CDC ports, or read EC34 keyboard status on one chosen port.
.EXAMPLE
.\read-status.ps1 -List
#>
[CmdletBinding()]
param(
    [ValidateSet('Unifying', 'Bolt', 'Four', 'Diagnostics','Att','Post','Health','Battery','Burst')] [string] $Mode,
    [ValidatePattern('\ACOM[1-9][0-9]{0,4}\z')] [string] $Port,
    [ValidateRange(1, 30)] [int] $Count = 1,
    [switch] $List
)

function Get-Ec34CdcPort {
    try {
        $devices = Get-PnpDevice -PresentOnly -Class Ports -ErrorAction Stop
    } catch {
        if ($_.FullyQualifiedErrorId -like 'CmdletizationQuery_NotFound*') { return }
        throw 'Unable to check connected USB ports using Get-PnpDevice.'
    }
    foreach ($device in $devices) {
        if ($device.Status -eq 'OK' -and $device.Service -eq 'usbser' -and
            $device.InstanceId -match '\AUSB\\VID_1D50&PID_615E&MI_[0-9A-F]{2}\\[^\\]+\z' -and
            $device.FriendlyName -match '\((COM[1-9][0-9]{0,4})\)\s*\z') {
            $Matches[1].ToUpperInvariant()
        }
    }
}

function ConvertFrom-Ec34Status {
    param([string] $Mode, [string] $Text)
    # Accept a complete, ordered frame only. Never echo prompts or raw serial text.
    $num = '-?[0-9]{1,10}'
    if ($Mode -eq 'Unifying') {
        $patterns = @(
            "^EC34U/1 state=(boot|usb|unpaired|pair|connect|online|retry|fault) saved=[01] usb=[01] force=[01] err=$num pair_rc=$num attempts=$num$"
            "^EC34U/1 stage=$num radio=[01] acks=[0-9]{1,10} reports=$num overflow=$num$"
        )
    } elseif ($Mode -eq 'Diagnostics') {
        $countPattern = '[0-9]{1,10}'
        $patterns = @(
            "^EC34D/1 uptime_ms=$countPattern sessions=$countPattern losses=$countPattern recoveries=$countPattern fast=$countPattern offline=$countPattern$"
            "^EC34D/1 last_ms=$countPattern cause=(none|report|tick|overflow|radio) rc=$num$"
        )
    } elseif ($Mode -eq 'Burst') {
        $cnt='[0-9]{1,10}'
        $burstBase=@(
            "^EC34Q/1 rev=(223|224) key=$cnt media=$cnt gate=$cnt masked=$cnt$"
            "^EC34Q/1 handoff=$cnt retry=$cnt rescued=$cnt exhausted=$cnt aux=$cnt$"
        )
        $burst224=$burstBase + "^EC34Q/2 extra=$cnt saved=$cnt scan=$cnt quick=$cnt neutral_fail=$cnt$"
        $patterns=$burstBase
    } elseif ($Mode -eq 'Battery') {
        $patterns=@('^EC34V/1 rev=22[234] (mv=(2[5-9][0-9]{2}|3[0-9]{3}|4[0-3][0-9]{2}|4400) pct=([0-9]|[1-9][0-9]|100) err=0|mv=-1 pct=-1 err=-[1-9][0-9]{0,9}) queries=[0-9]{1,10}$')
    } elseif ($Mode -eq 'Health') {
        $cnt='[0-9]{1,10}'
        $radio = "^EC34H/1 interval=$cnt latency=$cnt sup=$cnt changes=$cnt kept=$cnt auth=$cnt edges=$cnt route=$cnt"
        $radioByRevision = @{
            '220' = $radio + '$'
            '221' = $radio + " auto=$cnt rc_auto=$num$"
            '222' = $radio + " auto=$cnt rc_auto=$num$"
        }
        $patterns=@(
            "^EC34H/1 rev=(220|221|222) ms=$cnt stage=[0-6] age=$cnt level=[0-4] sub=[0-3] sessions=$cnt drops=$cnt reason=$cnt$"
            $radioByRevision['220']
            "^EC34H/1 done=$cnt peak=$cnt late=$cnt slow=$cnt err=$num usb=$cnt scan=$cnt gaps=$cnt$"
            "^EC34H/1 adv=$cnt arc=$num relink=$cnt cause=[0236] rc=$num event=$cnt full=$cnt$"
        )
    } elseif ($Mode -eq 'Post') {
        $cnt='[0-9]{1,10}'
        $patterns=@(
            "^EC34P/1 n=$cnt r=$cnt w=$cnt op=$cnt h=$cnt errors=$cnt end=$cnt err=$cnt eop=$cnt eh=$cnt$"
            "^EC34P/1 gatt=$cnt gap=$cnt bas=$cnt dis=$cnt hid=$cnt fd72=$cnt dir=[01] tries=$cnt drc=$num$"
            "^EC34P/1 info=$cnt map=$cnt ref=$cnt input=$cnt ccc=$cnt dr=$cnt fr=$cnt fw=$cnt rx6=$cnt len6=$cnt$"
        )
    } elseif ($Mode -eq 'Att') {
        $cnt='[0-9]{1,10}'
        $patterns=@(
            "^EC34A/1 mtu=$cnt info=$cnt find=$cnt type=$cnt read=$cnt blob=$cnt group=$cnt write=$cnt cmd=$cnt multi=$cnt$"
            "^EC34A/1 gatt=$cnt gap=$cnt bas=$cnt dis=$cnt hid=$cnt fd72=$cnt var=$cnt prep=$cnt exec=$cnt$"
            "^EC34A/1 op=$cnt handle=$cnt notfound=$cnt errors=$cnt err_op=$cnt err=$cnt opened=$cnt pnp=$cnt mode=$cnt seen=$cnt kind=$cnt post=$cnt$"
        )
    } elseif ($Mode -eq 'Bolt') {
        $patterns = @(
            "^slot=[0-9]{1,2} slot4=(free|bound|occupied) fd72_adv=[01] links=$num mode_writes=$num mode_live=[01]( limited=[01])?$"
            "^accept=$num reject=$num waiting=$num complete=$num failed=$num last_level=$num sec_err=$num drop=$num$"
            "^online=[01] level=$num hid_ccc=[01] route4=[01] ready=[01] queued=$num$"
        )
    } elseif ($Mode -eq 'Four') {
        $patterns = @(
            "^EC34F/1 engine=(ble|uni) mode=[0-468] saved=[0-468] slot=[0-5] usb=[01] output=[0-3] ready=[01] busy=[01] err=$num$"
        )
    } else { return }
    $lines = $Text -split '[\r\n]+'
    $frame = @()
    # The last fragment may end in the middle of a counter.
    for ($i = 0; $i -lt $lines.Count - 1; $i++) {
        $line = $lines[$i]
        if ($line -cmatch $patterns[0]) {
            $frame = @()
            # Select the exact second line again on each fresh Health header.
            if ($Mode -eq 'Health') { $patterns[1] = $radioByRevision[$Matches[1]] }
            # V22.4 adds a mandatory third line, possibly in the next serial read.
            if ($Mode -eq 'Burst') {
                if ($Matches[1] -eq '224') { $patterns = $burst224 }
                else { $patterns = $burstBase }
            }
        }
        if ($line -cnotmatch $patterns[$frame.Count]) {
            $frame = @()
            continue
        }
        $frame += $line
        if ($frame.Count -eq $patterns.Count) {
            # The new firmware prefixes a diagnostic line. Still read older
            # three-line builds, and never forward arbitrary shell output.
            $before = $i - $frame.Count
            if ($Mode -eq 'Post' -and $before -ge 0 -and
                $lines[$before] -cmatch "^EC34M/1 sent=$cnt errors=$cnt no_ccc=$cnt legacy=$cnt closes=$cnt reason=$cnt$") {
                $frame = @($lines[$before]) + $frame
                if ($before -ge 1 -and
                    $lines[$before - 1] -cmatch "^EC34T/1 stale=$cnt overflow=$cnt timeout=$cnt errors=$cnt zeros=$cnt exhausted=$cnt( rev=(21[12]|22[012]))?$") {
                    $frame = @($lines[$before - 1]) + $frame
                }
            }
            if ($Mode -eq 'Diagnostics' -and $before -ge 0 -and
                $lines[$before] -cmatch "^EC34D/3 keepalives=$countPattern late=$countPattern max_gap_ms=$countPattern failed_gap_ms=$countPattern hf_latched=[01]$") {
                if ($before -ge 1 -and
                    $lines[$before - 1] -cmatch "^EC34D/4 short=$countPattern last_out_ms=$countPattern max_out_ms=$countPattern total_out_ms=$countPattern$") {
                    if ($before -ge 2 -and $lines[$before-2] -cmatch "^EC34D/5 same_try=$countPattern same_ack=$countPattern same_miss=$countPattern$") {
                        return @($lines[$before-2], $lines[$before-1], $lines[$before]) + $frame
                    }
                    return @($lines[$before - 1], $lines[$before]) + $frame
                }
                return @($lines[$before]) + $frame
            }
            if ($Mode -eq 'Diagnostics' -and $before -ge 0 -and
                $lines[$before] -cmatch "^EC34D/2 idle_extra=$countPattern idle_ok=$countPattern idle_exhausted=$countPattern$") {
                return @($lines[$before]) + $frame
            }
            if ($Mode -eq 'Bolt' -and $before -ge 0 -and
                $lines[$before] -cmatch "^EC34B/2 adv_err=$num save_err=$num mode_reads=$num mode_err=$num cause=[0-6] key_err=$num bond=[01]$") {
                if ($before -ge 1 -and $lines[$before - 1] -cmatch "^EC34I/1 private=[01] ready=[01] err=$num requested=[01] offered=[01] layout=$num$") {
                    return @($lines[$before - 1], $lines[$before]) + $frame
                }
                return @($lines[$before]) + $frame
            }
            return $frame
        }
    }
}

$ports = @(Get-Ec34CdcPort)
if ($List -or !$Port) {
    if (!$ports.Count) {
        'No connected 1D50:615E USB CDC ports found.'
    } else {
        $ports | Sort-Object -Unique
    }
    return
}
if (!$Mode) { throw 'Select Four, Unifying, Diagnostics, Burst, Bolt, Health, Battery, Att or Post with -Mode and -Port.' }
if (@($ports | Where-Object { $_ -eq $Port }).Count -ne 1) {
    throw 'Selected port is not a unique connected 1D50:615E USB CDC port.'
}

$query = switch ($Mode) {
    'Four'     { "ec34`r" }
    'Battery'  { "ec34battery`r" }
    'Unifying' { "ec34u`r" }
    'Diagnostics' { "ec34diag`r" }
    'Burst'       { "ec34burst`r" }
    'Att'     { "ec34att`r" }
    'Post'    { "ec34post`r" }
    'Health'  { "ec34health`r" }
    'Bolt'     { "bolt`r" }
    default    { throw 'Unknown mode.' }
}
$serial = [System.IO.Ports.SerialPort]::new($Port.ToUpperInvariant(), 115200)
try {
    $serial.DtrEnable = $true
    $serial.WriteTimeout = 750
    $serial.Open()
    Start-Sleep -Milliseconds 350
    for ($poll = 0; $poll -lt $Count; $poll++) {
        if ($poll) { Start-Sleep -Seconds 1 }
        $serial.DiscardInBuffer()
        $serial.Write($query)
        $clock = [System.Diagnostics.Stopwatch]::StartNew()
        $data = ''
        do {
            Start-Sleep -Milliseconds 50
            $data += $serial.ReadExisting()
            if ($data.Length -gt 4096) { throw 'Status response too large.' }
            $report = @(ConvertFrom-Ec34Status -Mode $Mode -Text $data)
        } while (!$report.Count -and $clock.ElapsedMilliseconds -lt 2500)
        if (!$report.Count) { throw 'Missing status frame.' }
        $report
    }
} catch {
    throw 'No complete EC34 status. Check the firmware mode, USB connection and port availability.'
} finally {
    $serial.Dispose()
}
