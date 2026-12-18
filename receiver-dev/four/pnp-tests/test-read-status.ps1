#Requires -Version 5.1
# No device access. Dot source -List under a mock, never supply a port.
$ErrorActionPreference = 'Stop'
function Get-PnpDevice {
    [CmdletBinding()] param([switch]$PresentOnly, [string]$Class)
    if (!$PresentOnly -or $Class -ne 'Ports') { throw 'Unexpected query' }
}
$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
$statusScript = Join-Path $root 'firmware/read-status.ps1'
. $statusScript -List | Out-Null
function Test-Ec34Frame {
    param([string]$Kind, [string]$SerialText, [string[]]$Expected)
    $got = @(ConvertFrom-Ec34Status -Mode $Kind -Text $SerialText)
    if ($got.Count -ne $Expected.Count -or ($got -join '|') -cne ($Expected -join '|')) {
        throw "Unexpected $Kind output"
    }
}
$bolt = @(
    'slot=4 slot4=free fd72_adv=1 links=1 mode_writes=0 mode_live=0'
    'accept=0 reject=1 waiting=0 complete=0 failed=0 last_level=1 sec_err=0 drop=0'
    'online=0 level=0 hid_ccc=0 route4=0 ready=0 queued=0'
)
$detail = 'EC34B/2 adv_err=-12 save_err=-5 mode_reads=1 mode_err=0 cause=2 key_err=0 bond=0'
$uni = @(
    'EC34U/1 state=connect saved=1 usb=1 force=1 err=0 pair_rc=-116 attempts=7'
    'EC34U/1 stage=4 radio=1 acks=3 reports=0 overflow=0'
)
$general = 'EC34F/1 engine=ble mode=4 saved=4 slot=4 usb=1 output=0 ready=1 busy=0 err=0'
$eol = [Environment]::NewLine
$frame = ($bolt -join $eol) + $eol
Test-Ec34Frame Bolt ("uart:~> bolt" + $eol + $detail + $eol + $frame) (@($detail) + $bolt)
Test-Ec34Frame Bolt $frame $bolt
$limited = @($bolt[0] + ' limited=1') + $bolt[1..2]
Test-Ec34Frame Bolt (($limited -join $eol) + $eol) $limited
Test-Ec34Frame Bolt ((($limited -join $eol) + $eol).Replace('limited=1','limited=9')) @()
Test-Ec34Frame Bolt ($detail + ' unexpected' + $eol + $frame) $bolt
Test-Ec34Frame Bolt ($detail + $eol + $frame.TrimEnd()) @()
Test-Ec34Frame Bolt ($frame.Replace('mode_writes=0', 'unknown=0')) @()
Test-Ec34Frame Unifying (($uni -join $eol) + $eol) $uni
$diag = @(
    'EC34D/1 uptime_ms=4294967294 sessions=3 losses=2 recoveries=2 fast=1 offline=0'
    'EC34D/1 last_ms=7249 cause=tick rc=5'
)
$diagFrame = ($diag -join $eol) + $eol
Test-Ec34Frame Diagnostics $diagFrame $diag
$burst = @(
    'EC34Q/1 rev=223 key=123 media=2 gate=0 masked=2'
    'EC34Q/1 handoff=1 retry=6 rescued=5 exhausted=0 aux=0'
)
$bf=($burst -join $eol)+$eol
Test-Ec34Frame Burst $bf $burst
Test-Ec34Frame Burst ($bf.TrimEnd()) @()
Test-Ec34Frame Burst ($bf.Replace('rev=223','rev=222')) @()
Test-Ec34Frame Burst ($bf.Replace('gate=0','gate=-1')) @()
Test-Ec34Frame Burst ($bf.Replace('retry=6','retry=6 extra')) @()
Test-Ec34Frame Burst ($bf.Replace('key=123','key=10000000000')) @()
Test-Ec34Frame Diagnostics $bf @()
'PASS: V22.3 burst counters and malformed frames'
$recovery = 'EC34Q/2 extra=4294967295 saved=20 scan=6 quick=2 neutral_fail=1'
$burst224 = @($burst[0].Replace('rev=223','rev=224'), $burst[1], $recovery)
$bf224 = ($burst224 -join $eol) + $eol
Test-Ec34Frame Burst ("uart:~> ec34burst" + $eol + $bf224) $burst224
Test-Ec34Frame Burst ($bf224.Replace($eol,"`n")) $burst224
# A separate read can end at any digit of the last line or before that line.
for ($i=0; $i -le $bf224.TrimEnd().Length; $i++) {
    Test-Ec34Frame Burst ($bf224.Substring(0,$i)) @()
}
Test-Ec34Frame Burst ($burst[0] + $eol + $bf224) $burst224
Test-Ec34Frame Burst ($burst224[0] + $eol + $burst224[1] + $eol + $bf) $burst
Test-Ec34Frame Burst ($bf224.Replace('rev=224','rev=225')) @()
Test-Ec34Frame Burst ($bf224.Replace('EC34Q/2','EC34Q/1')) @()
Test-Ec34Frame Burst ($bf224.Replace($burst[1],$recovery)) @()
foreach ($bad in 'extra=10000000000','saved=-1','scan=9 quick=2 scan=6','quick=x','neutral_fail=0 extra') {
    $field=$bad.Split('=')[0]
    Test-Ec34Frame Burst ($bf224 -replace "$field=[0-9]+",$bad) @()
}
Test-Ec34Frame Diagnostics $bf224 @()
'PASS: V22.4 recovery counters, strict revisions, fragmented input and V22.3 compatibility'
$idle = 'EC34D/2 idle_extra=32 idle_ok=25 idle_exhausted=7'
Test-Ec34Frame Diagnostics ($idle + $eol + $diagFrame) (@($idle) + $diag)
Test-Ec34Frame Diagnostics ($idle + ' unexpected' + $eol + $diagFrame) $diag
Test-Ec34Frame Diagnostics ($idle + $eol) @()
$gap = 'EC34D/3 keepalives=5432 late=0 max_gap_ms=17 failed_gap_ms=14 hf_latched=1'
Test-Ec34Frame Diagnostics ($gap + $eol + $diagFrame) (@($gap) + $diag)
Test-Ec34Frame Diagnostics ($gap.Replace('hf_latched=1','hf_latched=2') + $eol + $diagFrame) $diag
Test-Ec34Frame Diagnostics ($gap + $eol) @()
$outage='EC34D/4 short=2 last_out_ms=40 max_out_ms=81 total_out_ms=121'
Test-Ec34Frame Diagnostics ($outage + $eol + $gap + $eol + $diagFrame) (@($outage,$gap) + $diag)
Test-Ec34Frame Diagnostics ($outage + ' pass' + $eol + $gap + $eol + $diagFrame) (@($gap) + $diag)
Test-Ec34Frame Diagnostics ($outage + $eol + $diagFrame) $diag
Test-Ec34Frame Diagnostics ($diagFrame.TrimEnd()) @()
Test-Ec34Frame Diagnostics ($diagFrame.Replace('cause=tick','cause=invalid')) @()
Test-Ec34Frame Diagnostics ($diagFrame.Replace('losses=2','losses=-2')) @()
Test-Ec34Frame Diagnostics ($diagFrame.Replace('offline=0','offline=0 bad')) @()
Test-Ec34Frame Diagnostics (($uni -join $eol) + $eol) @()
Test-Ec34Frame Four ($general + $eol) @($general)
$health=@(
    'EC34H/1 rev=220 ms=4294967295 stage=5 age=3500 level=4 sub=3 sessions=4 drops=3 reason=8'
    'EC34H/1 interval=8 latency=0 sup=400 changes=2 kept=3 auth=2 edges=1 route=0'
    'EC34H/1 done=750 peak=2010 late=2 slow=12 err=-12 usb=25 scan=153 gaps=1'
    'EC34H/1 adv=11 arc=-12 relink=3 cause=6 rc=0 event=104 full=0'
)
$hf=($health -join $eol)+$eol
Test-Ec34Frame Health ('ec34health'+$eol+$hf) $health
Test-Ec34Frame Health $hf.TrimEnd() @()
foreach ($old in 'rev=220','stage=5','level=4','sub=3','cause=6','arc=-12','scan=153') {
    Test-Ec34Frame Health ($hf.Replace($old,'unknown=0')) @()
}
Test-Ec34Frame Health ($hf.Replace('cause=6','cause=5')) @()
Test-Ec34Frame Health ($hf.Replace('sub=3','sub=4')) @()
Test-Ec34Frame Health ($hf.Replace('stage=5','stage=7')) @()
$health221 = @(
    $health[0].Replace('rev=220','rev=221')
    'EC34H/1 interval=6 latency=60 sup=400 changes=0 kept=1 auth=0 edges=1 route=0 auto=0 rc_auto=0'
    $health[2]
    $health[3]
)
$hf221 = ($health221 -join $eol) + $eol
Test-Ec34Frame Health $hf221 $health221
Test-Ec34Frame Health ($health[0] + $eol + $hf221) $health221
Test-Ec34Frame Health ($health221[0] + $eol + $hf) $health
$failed = $hf221.Replace('auto=0 rc_auto=0','auto=4294967295 rc_auto=-12')
Test-Ec34Frame Health $failed ($failed.TrimEnd() -split $eol)
Test-Ec34Frame Health $hf221.TrimEnd() @()
Test-Ec34Frame Health ($hf.Replace('rev=220','rev=221')) @()
Test-Ec34Frame Health ($hf221.Replace('rev=221','rev=220')) @()
$hf222 = $hf221.Replace('rev=221','rev=222')
Test-Ec34Frame Health $hf222 ($hf222.TrimEnd() -split $eol)
Test-Ec34Frame Health ($hf221.Replace('rev=221','rev=223')) @()
Test-Ec34Frame Health ($hf221.Replace('rev=221','rev=224')) @()
foreach ($value in 'mv=3450 pct=0 err=0','mv=3900 pct=61 err=0','mv=4200 pct=100 err=0','mv=-1 pct=-1 err=-61') {
    $voltage = "EC34V/1 rev=222 $value queries=10"
    Test-Ec34Frame Battery ($voltage + $eol) @($voltage)
    $uniVoltage=$voltage.Replace('rev=222','rev=223')
    Test-Ec34Frame Battery ($uniVoltage + $eol) @($uniVoltage)
    $uni224=$voltage.Replace('rev=222','rev=224')
    Test-Ec34Frame Battery ($uni224 + $eol) @($uni224)
    Test-Ec34Frame Battery ($uni224.Replace('rev=224','rev=225') + $eol) @()
    Test-Ec34Frame Battery $voltage @()
    Test-Ec34Frame Battery ($voltage + ' extra' + $eol) @()
}
foreach ($bad in 'mv=0 pct=100 err=0','mv=4500 pct=100 err=0','mv=3600 pct=101 err=0','mv=-1 pct=-1 err=0') {
    Test-Ec34Frame Battery ("EC34V/1 rev=222 $bad queries=0" + $eol) @()
}
'PASS: V22.2 health, V22.2 to V22.4 battery, invalid and missing readings, partial frames'
foreach ($bad in 'auto=0','rc_auto=0','auto=-1 rc_auto=0','auto=1 rc_auto=x','rc_auto=0 auto=1',
                  'auto=0 rc_auto=0 extra','auto=12345678901 rc_auto=0','auto=1 rc_auto=-12345678901') {
    Test-Ec34Frame Health ($hf221.Replace('auto=0 rc_auto=0',$bad)) @()
}
foreach ($rev in 211,212,220,221,222) {
    $post=@(
        "EC34T/1 stale=0 overflow=0 timeout=0 errors=0 zeros=0 exhausted=0 rev=$rev"
        'EC34M/1 sent=1 errors=0 no_ccc=0 legacy=0 closes=0 reason=0'
        'EC34P/1 n=0 r=0 w=0 op=0 h=0 errors=0 end=0 err=0 eop=0 eh=0'
        'EC34P/1 gatt=0 gap=0 bas=0 dis=0 hid=0 fd72=0 dir=0 tries=0 drc=-12'
        'EC34P/1 info=0 map=0 ref=0 input=0 ccc=0 dr=0 fr=0 fw=0 rx6=0 len6=0'
    )
    Test-Ec34Frame Post (($post -join $eol)+$eol) $post
}
'PASS: V22 and V22.1 link counters, strict revision checks, truncated input and V21.1/V21.2 compatibility'
'PASS: Bolt v1/v2, incomplete frames, strict filtering, Unifying, diagnostics and four-mode status'
