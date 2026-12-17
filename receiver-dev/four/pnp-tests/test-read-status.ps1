#Requires -Version 5.1
# No device access. Dot source -List under a mock, never supply a port.
$ErrorActionPreference = 'Stop'
function Get-PnpDevice {
    [CmdletBinding()] param([switch]$PresentOnly, [string]$Class)
    if (!$PresentOnly -or $Class -ne 'Ports') { throw 'Unexpected query' }
}
$statusScript = Join-Path (Split-Path -Parent $PSScriptRoot) 'read-status.ps1'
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
'PASS: Bolt v1/v2, incomplete frames, strict filtering, Unifying, diagnostics and four-mode status'
