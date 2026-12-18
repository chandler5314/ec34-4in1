"""Run EC34's linked Thumb code against in-memory Zephyr and transport stubs.
Never accesses a device, generates radio packets, or emits system input.
"""
from pathlib import Path
import struct
import sys
ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parents[1]/"bolt/testdeps"), str(ROOT.parents[2]/"ec34-review/build-env/pydeps")]
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_R0,
                              UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_CPU_ARM_CORTEX_M4)
if not __debug__:
    raise RuntimeError("Run without -O")
STOP, SP, BIND, STUB = 0xe5000, 0x2003ff00, 0x20030000, 0xe6000
regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
with (ROOT/"build/zephyr/zmk.elf").open("rb") as stream:
    elf = ELFFile(stream)
    sym = {s.name: s["st_value"] for s in elf.get_section_by_name(".symtab").iter_symbols()}
    segments = [(seg["p_vaddr"],seg.data()) for seg in elf.iter_segments()
                if seg["p_type"] == "PT_LOAD" and seg["p_filesz"]]

BOOT, USB, UNPAIRED, PAIRING, SEARCHING, ONLINE, RETRY, FAULT = range(8)
def put(address, value):
    cpu.mem_write(sym[address] if isinstance(address,str) else address, struct.pack("<I", value & 0xffffffff))

def get(address):
    return int.from_bytes(cpu.mem_read(sym[address] if isinstance(address,str) else address, 4), "little")

def run(name, *args):
    for r, v in zip(regs, args):
        cpu.reg_write(r,v)
    cpu.reg_write(UC_ARM_REG_SP,SP)
    cpu.reg_write(UC_ARM_REG_LR,STOP | 1)
    try:
        cpu.emu_start(sym[name] | 1, STOP, count=2200000 if t.get("integrated") else 800000)
    except Exception:
        print("failure calling", name, "PC", hex(cpu.reg_read(UC_ARM_REG_PC)), "phase",get("phase"))
        raise
    assert cpu.reg_read(UC_ARM_REG_PC) == STOP, (name,hex(cpu.reg_read(UC_ARM_REG_PC)),get("phase"))
    return cpu.reg_read(UC_ARM_REG_R0)

def stop():
    cpu.reg_write(UC_ARM_REG_PC, STOP | 1)

def mock(uc, addr, size, name):
    a,b,c,d = [uc.reg_read(r) for r in regs]
    rc=0
    if name == "zmk_usb_is_hid_ready":
        rc = int(t["usb"])
    elif name == "zmk_endpoint_send_report":
        t["usb_calls"].append(a)
    elif name == "zmk_keymap_layer_active":
        assert a == 1
        rc = t["fn"]
    elif name == "z_impl_k_msgq_put":
        if len(t["queue"]) >= 32:
            rc = -1
        else:
            t["queue"].append(bytes(cpu.mem_read(b,12)))
    elif name == "z_impl_k_msgq_purge":
        t["queue"].clear()
    elif name == "z_impl_k_msgq_get":
        assert get("phase") == ONLINE
        session = get("uni_sessions")
        if "sweep" in t:
            if session==1:
                if not t["visited"]:
                    assert 0<c<=328 and not d
                    t["ms"] += (c*1000+16384)//32768
                else:
                    assert (c,d)==(0,0)
                rc=-1
            else:
                assert session==2 and not t["queue"] and t["neutral_ok"]
                put("park_requested",1)
                put("command",3)
                rc=-1
        elif "cross" in t and session == 2:
            assert bool(get("wait_release")) == t["guard"]
            if t["cross"]:
                state = t["cross"].pop(0)
                cpu.mem_write(b, bytes(state).ljust(8,b"\0")+struct.pack("<I",session))
            else:
                put("park_requested",1)
                put("command",3)
                rc=-1
        elif "rapid" in t:
            rc = rapid_poll(b, c, session)
        elif "media_recovery" in t:
            if session == 1 and not t["polls"]:
                t["polls"] += 1
                put(t["media_ptr"],t["usage"])
                cpu.mem_write(b,struct.pack("<HH3xBI",t["usage"],0,1,session))
            elif session == 1 and t["media_recovery"] == "release":
                assert t["polls"] == 1
                t["polls"] += 1
                put(t["media_ptr"],0)
                cpu.mem_write(b,struct.pack("<HH3xBI",0,0,1,session))
            elif session == 1:
                # The key is still held when the keepalive fails.
                t["ms"] += (c*1000 + 16384)//32768
                rc = -1
            else:
                assert session == 2 and t["neutral_before_online"]
                assert bool(get("wait_release")) == (t["media_recovery"] == "held")
                put("park_requested",1)
                put("command",3)
                rc = -1
        elif "media_inputs" in t:
            assert session == 1 and not get("wait_release")
            if t["media_inputs"]:
                cpu.mem_write(b, t["media_inputs"].pop(0))
            else:
                put("park_requested", 1)
                put("command", 3)
                rc = -1
        elif t.get("fail_ticks") or t.get("rf_fault"):
            rc = -1
        elif session <= len(t.get("fail_reports", ())):
            # Five failed attempts for the same neutral in-session frame.
            # Leave another frame queued to check reset_link() discards it.
            assert not t["queue"]
            t["ms"] += t["fail_reports"][session-1]
            t["retry"] = 5
            t["queue"].append(bytes(8) + struct.pack("<I", session))
            cpu.mem_write(b, t["queue"][0])
        elif t.get("stale"):
            # Simulate a preempted producer finishing after the purge.
            assert not t["queue"] and session > 1
            t["stale"] = False
            cpu.mem_write(b, bytes(8) + struct.pack("<I", session-1))
        elif t.get("await_retry"):
            # A failed keepalive is still due. The worker must poll input
            # without blocking before the next attempt.
            assert (c, d) == (0, 0)
            t["await_retry"] = False
            t["polled_retry"] = True
            rc = -1
        elif t.get("idle_ms", 0) > 0:
            # Emulate the requested Zephyr queue timeout with a 32768 Hz clock.
            # No keyboard events arrive until this interval has passed.
            assert d == 0 and 0 < c <= 328
            wait = (c * 1000 + 16384) // 32768
            assert 1 <= wait <= 10
            if t.get("jitter") and len(t["idle_ticks"]) == 1:
                assert wait == 10
                wait += 11  # wake at 21 ms instead of the requested 10 ms
            t["ms"] += wait
            t["idle_ms"] -= wait
            uc.reg_write(UC_ARM_REG_R0, 0xffffffff)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            return
        else:
            t["polls"]+=1
            if t["polls"] == 1:
                assert get("wait_release") == 0
                cpu.mem_write(b,bytes(8) + struct.pack("<I", session))
            else:
                put("park_requested",1)
                put("command",3)
                t["usb"]=True
                rc = -1
    elif name == "ec34_radio_ok":
        rc = int(not t["suspended"])
    elif name == "ec34_storage_ready":
        rc=1
    elif name == "ec34_radio_init":
        t["init"]+=1
        put(a+16,STUB | 1)
        put(a+20,STUB | 1)
        put(a+24,(STUB+4) | 1)
    elif name == "ec34_load":
        if t["bound"]:
            put(b,12000)
        else:
            rc = -2
    elif name == "z_impl_sys_csrand_get":
        cpu.mem_write(a,bytes(range(1,b+1)) if t.get("integrated") else bytes(b))
    elif name == "unifying_pair":
        assert get("phase")==PAIRING
        assert not t["suspended"]
        t["pairs"]+=1
        if t["cancel"]:
            put("park_requested",1)
            put("command",3)
            rc=1
        elif t.get("pair_timeout"):
            t["ms"] += 30000
            rc=5
    elif name == "ec34_reserve":
        t["reserves"].append(b)
        if t["err"]:
            rc = -5
        else:
            put(c,b+8192)
    elif name == "unifying_connect":
        assert not t["suspended"]
        t["connect"]+=1
        if t["connect"]==2 and "cross" in t:
            cpu.mem_write(t["hid"], t["at_reconnect"])
        t["connect_backoff"].append(t["backoff"])
        if t["connect"] > 1:
            t["ms"] += t.get("search_ms", 0)
        if t["disconnect"] and t["connect"] == 1:
            rc=5
        if t["connect"] in t.get("miss", ()):
            rc=1
        if t["connect"] in t.get("miss_tx", ()):
            rc=5
        if t["connect"] in t.get("miss_release", ()):
            t["retry"] = 5
    elif name == "unifying_tick":
        if t.get("fail_ticks"):
            t["fail_ticks"] -= 1
            rc=5
        elif t.get("rf_fault"):
            t["suspended"]=True
            rc=5
    elif name == "unifying_encrypted_keystroke":
        if "cross" in t and get("phase")==ONLINE:
            t["seen"].append(tuple(x for x in cpu.mem_read(b,6) if x))
        else:
            assert not any(cpu.mem_read(b,6)) and not c
        assert t["reserves"] and get("counter") < get("limit")
        assert get(a+20) == get("counter")
        t["encrypted"].append(get("counter"))
        if get("phase") == SEARCHING and t.get("park_release") == t["connect"]:
            put("park_requested", 1)
            put("command", 3)
        if get("phase")==ONLINE and t.get("interrupt_tx"):
            interrupt=t.pop("interrupt_tx")
            rc=5
            if interrupt=="park":
                put("park_requested",1)
                put("command",3)
            else:
                assert interrupt=="overflow"
                put("overrun",1)
                t["queue"].append(bytes(12))
        elif t["retry"]:
            t["retry"]-=1
            rc=5
        else:
            put(a+20,get(a+20)+1)
            if t.get("full_after_ack") and get("phase")==ONLINE:
                rc=14
    elif name in ("z_impl_k_uptime_ticks","clock"):
        rc=t["ms"] if name=="clock" else (t["ms"]*32768+999)//1000
        if name != "clock": uc.reg_write(UC_ARM_REG_R1,rc >> 32)
    elif name == "z_impl_k_sleep":
        if get("phase")==RETRY:
            assert t["suspended"], "HF clock still held during reconnect backoff"
            assert (a,b)==(656,0), "expected 20 ms per sleep at 32768 Hz"
            t["backoff"]+=1
            if t.get("park_backoff") == t["backoff"]:
                put("park_requested", 1)
                put("command", 3)
        t["ms"]+=(a * 1000 + 16384) // 32768
        if get("phase")==UNPAIRED or get("parked"):
            stop()
            return
    elif name == "ec34_radio_idle":
        t["suspended"]=True
        t["idle"]+=1
    elif name == "ec34_radio_wake":
        if t.get("lost") and get("phase") == PAIRING and t["wake_calls"] == 1:
            assert not t["reserves"] and not get("has_pair") and not t["allocated"]
            t["step"] = 0
        t["suspended"]=False
        t["wake_calls"]+=1
    elif name == "shell_fprintf_normal":
        # AAPCS: variadic words start in r2, r3 then continue on stack.
        fmt = bytes(cpu.mem_read(b,192)).split(b"\0",1)[0].decode()
        args = [c,d] + [get(uc.reg_read(UC_ARM_REG_SP)+4*i) for i in range(fmt.count("%")-2)]
        t["shell"].append((fmt,args))
    else:
        assert name in ("set","z_impl_device_is_ready",
                        "k_work_reschedule","k_work_cancel_delayable")
    uc.reg_write(UC_ARM_REG_R0,rc & 0xffffffff)
    uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))

def setup(**kw):
    global cpu,t
    cpu=Uc(UC_ARCH_ARM, UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    cpu.mem_map(0,0x100000)
    cpu.mem_map(0x20000000,0x40000)
    for a,b in segments: cpu.mem_write(a,b)
    t=dict(usb=True,usb_calls=[],fn=1,queue=[],polls=0,bound=False,init=0,pairs=0,
           cancel=False,err=False,reserves=[],connect=0,disconnect=False,encrypted=[],
           retry=0,ms=100,idle=0,suspended=False,backoff=0,wake_calls=0,connect_backoff=[],shell=[])
    t.update(kw)
    for name in ("zmk_usb_is_hid_ready zmk_endpoint_send_report zmk_keymap_layer_active "
                 "z_impl_k_msgq_put z_impl_k_msgq_get z_impl_k_msgq_purge ec34_radio_ok "
                 "ec34_storage_ready ec34_radio_init ec34_load z_impl_sys_csrand_get "
                 "unifying_pair ec34_reserve unifying_connect unifying_encrypted_keystroke "
                 "z_impl_k_uptime_ticks z_impl_k_sleep ec34_radio_idle ec34_radio_wake "
                 "unifying_tick z_impl_device_is_ready k_work_reschedule k_work_cancel_delayable "
                 "shell_fprintf_normal").split():
        if kw.get("rf") and name in ("ec34_radio_idle","ec34_radio_ok","ec34_radio_wake"):
            continue
        if kw.get("integrated") and name in ("ec34_radio_init","unifying_pair","unifying_connect",
                                              "unifying_tick","unifying_encrypted_keystroke"):
            continue
        addr=sym[name]&~1
        cpu.hook_add(UC_HOOK_CODE,mock,name,addr,addr)
    for addr,name in ((STUB,"set"),(STUB+4,"clock")):
        cpu.hook_add(UC_HOOK_CODE,mock,name,addr,addr)

setup()
run("switch_output",USB)
k=run("zmk_hid_get_keyboard_report")
c=run("zmk_hid_get_consumer_report")
cpu.mem_write(k+1,bytes([2,0,0x59,0,0,0,0,0]))
cpu.mem_write(c+1,bytes([0x92,1]))
run("switch_output",USB)
assert run("__wrap_zmk_hid_get_keyboard_report")==k
assert run("__wrap_zmk_hid_get_consumer_report")==c
run("__wrap_zmk_endpoint_send_report",7)
assert t["usb_calls"]==[7] and not t["queue"]
for state in (BOOT,UNPAIRED,PAIRING,SEARCHING,RETRY,ONLINE):
    put("phase",state)
    assert cpu.mem_read(run("__wrap_zmk_hid_get_keyboard_report"),9)==bytes([1])+bytes(8)
    assert cpu.mem_read(run("__wrap_zmk_hid_get_consumer_report"),13)==bytes([2])+bytes(12)
    for page in (7,12):
        run("__wrap_zmk_endpoint_send_report",page)
assert t["usb_calls"]==[7] and t["queue"]==[bytes([0x59,0,0,0,0,0,2,0])+bytes(4),bytes([0x92,1,0,0,0,0,0,1])+bytes(4)]
assert get("uni_offline") == 10
put("forced",1)
run("__wrap_zmk_hid_keyboard_clear")
run("__wrap_zmk_hid_consumer_clear")
assert cpu.mem_read(k+3,1)[0]==0x59 and cpu.mem_read(c+1,1)[0]==0x92
for i in range(36): run("__wrap_zmk_endpoint_send_report",7)
assert get("overrun")==get("drops")==1 and len(t["queue"])==32
assert get("uni_offline") == 10  # online overflow has its own counter
run("reset_link")
assert not t["queue"] and not get("overrun")
run("switch_output",USB)
assert get("wait_release")
run("__wrap_zmk_endpoint_send_report",7)
assert t["usb_calls"]==[7]
run("__wrap_zmk_hid_keyboard_clear")
run("__wrap_zmk_hid_consumer_clear")
run("__wrap_zmk_endpoint_send_report",7)
assert not get("wait_release") and t["usb_calls"]==[7,7]
print("PASS USB/GET_REPORT isolation, HID snapshots, held-key transition and overflow purge")

setup()
put(BIND+4,1)
run("pressed",BIND)
run("released",BIND)
run("held",0)
assert not get("command")
run("pressed",BIND)
t["fn"]=0
run("held",0)
assert not get("command")
t["fn"]=1
run("held",0)
assert get("command")==1
for cmd in (2,3):
    put(BIND+4,cmd)
    run("pressed",BIND)
    assert get("command")==cmd
print("PASS Fn pairing hold guard, cancellation and output selection")

for connected, bound in ((False,False),(True,False)):
    setup(usb=connected,bound=bound)
    run("worker",0,0,0)
    assert get("phase")==UNPAIRED and get("forced")
    assert t["init"]==t["connect"]==t["pairs"]==0 and not t["reserves"]
print("PASS no unsolicited pairing, USB muted during Unifying boot and unpaired inactivity")

setup(cancel=True,bound=True)
put("command",1)
run("worker",0,0,0)
assert get("parked")==1 and get("has_pair")==1 and t["pairs"]==1 and not t["reserves"]
print("PASS aborted pairing keeps stored association, quiesces before changing engines")
for bound in (False, True):
    setup(bound=bound,pair_timeout=True)
    put("command",1)
    run("worker",0,0,0)
    assert t["pairs"]==1 and get("has_pair")==int(bound)
    assert get("pair_result")==(-116 & 0xffffffff)  # Zephyr ETIMEDOUT
    assert t["connect"]==int(bound)
    assert t["reserves"]==([12000] if bound else [])
    assert get("parked") if bound else get("phase")==UNPAIRED
print("PASS pairing timeout keeps previous slot and reconnects only if already bound")
setup(err=True)
put("command",1)
run("worker",0,0,0)
assert get("phase")==FAULT and not get("has_pair")
assert t["reserves"]==[0] and not t["connect"] and not t["encrypted"]
assert get("pair_result")==0xfffffffb
print("PASS failed first pairing save never starts a session")
setup()
put("command",1)
run("worker",0,0,0)
assert get("parked")==1 and get("progress")==6 and t["pairs"]==1
assert t["reserves"]==[0] and t["encrypted"]==[0,1,2] and get("reports")==1
assert t["idle"] and get("forced")
print("PASS simulated successful association, pre-reserve, online, key-up, pause")
for connected in (False,True):
    setup(usb=connected,bound=True,disconnect=True,retry=2)
    run("worker",0,0,0)
    assert t["pairs"]==0 and t["connect"]==2 and t["reserves"]==[12000]
    assert t["backoff"]==25 and t["wake_calls"]==2
    assert t["encrypted"]==[12000,12000,12000,12001,12002]
    assert get("parked")==1 and get("forced")
    assert get("uni_sessions")==1 and get("uni_losses")==get("uni_fast")==get("uni_recoveries")==0
print("PASS battery and wired reconnect, HF clock released during backoff, counter discipline")

for connected in (False,True):
    setup(usb=connected, bound=True, fail_reports=(0,), stale=True)
    run("worker",0,0,0)
    assert t["connect_backoff"] == [0,0] and get("parked")
    assert t["encrypted"] == [12000] + [12001]*5 + [12002,12003,12004]
    assert get("reports")==1 and not t["queue"] and not t["stale"]
    assert get("last_error")==0 and t["pairs"]==0 and t["reserves"]==[12000]
    before = t["encrypted"].copy()
    assert run("diag_cmd",BIND,1,0)==0
    assert len(t["shell"])==5 and before==t["encrypted"] and not get("command")
    (same_fmt,same_stats),(out_fmt,out_stats),(prefix,stats),(first,counts),(second,loss) = t["shell"]
    assert same_fmt=="EC34D/5 same_try=%u same_ack=%u same_miss=%u\n"
    assert same_stats == [0, 0, 0]
    assert out_fmt=="EC34D/4 short=%u last_out_ms=%u max_out_ms=%u total_out_ms=%u\n"
    assert out_stats == [0, 0, 0, 0]
    assert prefix=="EC34D/3 keepalives=%u late=%u max_gap_ms=%u failed_gap_ms=%u hf_latched=%u\n"
    assert stats == [0, 0, 0, 0, 0]
    assert first=="EC34D/1 uptime_ms=%u sessions=%u losses=%u recoveries=%u fast=%u offline=%u\n"
    assert counts == [t["ms"],2,1,1,1,0], counts
    assert second=="EC34D/1 last_ms=%u cause=%s rc=%d\n"
    assert loss[0]==100 and bytes(cpu.mem_read(loss[1],7))==b"report\0" and loss[2]==5
print("PASS immediate retry after online loss, stale frames rejected, read-only ec34diag output")

setup(bound=True, fail_ticks=5, miss=(2,3))
run("worker",0,0,0)
assert t["connect_backoff"] == [0,0,25,50] and get("parked")
assert get("uni_sessions")==2 and get("uni_losses")==get("uni_recoveries")==get("uni_fast")==1
assert get("uni_loss_cause")==2 and get("uni_loss_rc")==5 and get("last_error")==0
assert t["pairs"]==0 and t["reserves"]==[12000]
def outages():
    return [get(k) for k in ("uni_short", "uni_last_out_ms", "uni_max_out_ms", "uni_total_out_ms")]
assert outages() == [0, 1000, 1000, 1000]
assert get("uni_scan")==3 and get("uni_quick")==get("uni_extra")==0
print("PASS five generic tick failures and unclassified search errors retain normal fallback")

for start in (100,0xffffff00):
    setup(bound=True, ms=start, fail_reports=(0,1000,3980))
    run("worker",0,0,0)
    # 1000 ms + 20 ms sleep + 3980 ms reaches the cooldown exactly.
    assert t["connect_backoff"] == [0,0,1,1] and get("parked")
    assert get("uni_sessions")==4 and get("uni_losses")==get("uni_recoveries")==3
    assert get("uni_fast")==2 and get("uni_loss_at")==((start+5000)&0xffffffff)
    assert outages() == [1, 0, 20, 20]
    assert t["pairs"]==0 and t["reserves"]==[12000]
print("PASS 5 s fast-retry rate limit, including 32-bit uptime wrap")

for failure in ("miss_tx", "miss_release"):
    # First immediate retry, then 20 ms before search #3. That search or
    # its initial neutral release fails, so #4 gets a 20 ms retry.
    # The second outage spans the low-word uptime wrap. Search time counts.
    setup(bound=True, ms=0xfffffff0, fail_reports=(0, 0, 0), search_ms=7, **{failure:(3,)})
    run("worker",0,0,0)
    assert t["connect_backoff"] == [0,0,1,2,3] and get("parked")
    assert get("uni_fast")==1 and get("uni_recoveries")==get("uni_losses")==3
    assert outages() == [2, 27, 54, 88], outages()
    assert get("uni_scan")==4 and get("uni_quick")==1
    assert get("uni_neutral_fail")==int(failure=="miss_release")
    assert get("reports")==1 and not t["queue"] and t["pairs"]==0
    assert run("diag_cmd",BIND,1,0)==0 and t["shell"][1][1] == outages()
print("PASS repeated loss waits 20 ms, warm rescan and neutral failure, outage accounting across wrap")

for wired in (False, True):
    for failure in ("miss_tx", "miss_release"):
        for count in (1, 2, 3, 6, 21):
            setup(usb=wired, bound=True, ms=0xffffffe0, fail_reports=(0,), search_ms=9,
                  **{failure:tuple(range(2,2+count))})
            run("worker",0,0,0)
            # At 9 ms per sweep, miss 18 ends at 4762 ms, miss 19
            # at 5071 ms. No rearming during the same outage.
            waits = [1,4][:count] + [15]*max(0,min(18,count)-2) + [25]*max(0,count-18)
            expected = [0,0]
            for delay in waits:
                expected.append(expected[-1]+delay)
            assert get("parked") and t["connect_backoff"]==expected
            assert get("uni_quick")==min(count,2) and get("uni_scan")==count+1
            assert get("uni_neutral_fail")==count*int(failure=="miss_release")
            elapsed = 20*sum(waits) + (count+1)*9
            assert outages()==[0,elapsed,elapsed,elapsed] and not t["queue"]
            assert get("uni_losses")==get("uni_recoveries")==get("reports")==1
            assert not t["pairs"] and not t["usb_calls"]
    for age,wait in ((499,1),(500,25),(501,25)):
        setup(usb=wired, bound=True, ms=0xffffff00, fail_reports=(0,), search_ms=age, miss_tx=(2,))
        run("worker",0,0,0)
        assert t["connect_backoff"]==[0,0,wait] and get("uni_quick")==int(age<500)
    setup(usb=wired,bound=True,miss_tx=(1,2,3))
    run("worker",0,0,0)
    assert t["connect_backoff"]==[0,25,50,75] and not get("uni_quick") and not get("uni_scan")
    for cancel in (1,2,5,6):
        setup(usb=wired,bound=True,fail_reports=(0,),miss_tx=(2,3,4),park_backoff=cancel)
        run("worker",0,0,0)
        assert t["backoff"]==cancel and get("parked") and not t["queue"]
        assert get("uni_losses")==1 and not get("uni_recoveries") and not get("reports")
print("PASS 36 wired/battery search cases: 20/80/300/500 ms, neutral, cold start, cancellation, long absence")

for where in ("park_backoff", "park_release"):
    args = {"park_backoff":1} if where == "park_backoff" else {"park_release":3}
    setup(bound=True, fail_reports=(0, 0), search_ms=5, **args)
    run("worker",0,0,0)
    assert get("parked") and not t["queue"] and not get("reports")
    assert get("uni_sessions")==get("uni_losses")==2 and get("uni_recoveries")==1
    assert outages()==[1, 5, 5, 5]
setup(bound=True, fail_reports=(0,), search_ms=10)
put("uni_total_out_ms", 0xfffffffd)
run("worker",0,0,0)
assert outages()==[0, 10, 10, 0xffffffff]
print("PASS intentional switch cancels unfinished outage, completed total saturates")

setup(bound=True,rf_fault=True)
run("worker",0,0,0)
assert t["connect"]==1 and get("phase")==FAULT and get("uni_losses")==1
assert get("uni_loss_cause")==4 and get("uni_loss_rc")==0xfffffffb
assert get("uni_fast")==get("uni_recoveries")==0
print("PASS unhealthy radio remains fail-closed, no accelerated retry")

setup(usb=False,bound=True,err=True)
run("worker",0,0,0)
assert get("phase")==FAULT and not t["encrypted"] and not get("forced")
assert get("last_error")==0xfffffffb
print("PASS failed counter reservation disables wireless transmission")
print("All checks use emulated CPU and transport stubs, no receiver is involved.")

# Exercise the linked library as well, replacing only the chip callbacks.
# All responses below are inert, local parser fixtures, not captures.
def memory_boundary(uc, addr, size, name):
    a,b = (uc.reg_read(r) for r in regs[:2])
    rc = 0
    if name == "malloc":
        assert 0 < a <= 64
        rc = t["heap"]
        t["allocated"].add(rc)
        t["heap"]+=64
        assert t["heap"] < 0x20030000
        cpu.mem_write(rc,b"\xcd"*64)
    elif name == "free":
        t["allocated"].remove(a)
    elif name == "ec34_radio_init":
        for i in range(7): put(a+i*4,STUB+0x100+i*4+1)
        put(a+28,sym["unifying_encrypt"] | 1)
    elif name == "ms":
        rc=t["ms"] & 0xffffffff
    elif name == "available":
        rc=bool(t["reply"])
    elif name == "size":
        rc=len(t["reply"])
    elif name == "read":
        assert b == len(t["reply"])
        cpu.mem_write(a,t["reply"])
        t["reply"]=b""
        rc=b
    elif name == "send":
        assert b in (5,10,22), b
        message=cpu.mem_read(a,b)
        assert (sum(message)&255)==0, ("bad client checksum",get("phase"),b,t["step"])
        if "sweep" in t:
            channel = t["channel"]
            if get("phase")==ONLINE:
                assert b==5 and get("uni_sessions")==1
                t["visited"].append(channel)
                t["ms"]+=2
                rc=1
            elif b==10:
                assert get("phase")==SEARCHING and message[1]==0x50
                if not get("uni_sessions"):
                    rc=int(channel!=t["sweep"])
                else:
                    t["rescan"].append((channel,t["backoff"]))
                    rc=int(len(t["rescan"])<=50 or channel!=t["sweep"])
                t["ms"]+=2*rc
            else:
                assert b==22 and get("phase")==SEARCHING and channel==t["sweep"]
                if get("uni_sessions")==1: t["neutral_ok"]=True
        elif "rapid" in t:
            rc = rapid_send(bytes(message))
        elif get("phase")==PAIRING:
            t["step"]+=1
            if t["step"] == 1: t["token"]=message[0]
            if t["step"] == 3:
                # Pin the existing keyboard capability bytes as transmitted.
                # Only a real receiver can confirm its stored report bitmap.
                assert b==22 and message[11:13]==bytes([0x1e,0x40])
            if t["step"] in (2,4,6):
                assert b==5
                i=t["step"]//2-1
                if i == t.get("lose_reply") and not t.get("lost"):
                    # Elapse the attempt deadline without delivering this reply.
                    t["ms"] += 1900
                    t["lost"] = True
                    uc.reg_write(UC_ARM_REG_R0, 0)
                    uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
                    return
                response=bytearray([22,22,10][i])
                response[0]=t["token"] if i==0 else 0
                response[2]=[1,2,6][i]
                response[-1]=(-sum(response))&255
                t["reply"]=bytes(response)
        elif "media_recovery" in t and get("phase")==SEARCHING and b==10 and message[1]==0x50:
            t["wake"]+=1
        elif "media_recovery" in t and b == 10:
            assert message[1] == 0xc3 and message[6:9] == bytes(3)
            keys = struct.unpack_from("<HH",message,2)
            phase = get("phase")
            if phase == ONLINE and not t["media_seen"]:
                assert keys == (t["usage"],0)
            elif phase == ONLINE:
                assert t["media_recovery"] == "release" and keys == (0,0)
                rc = 1  # exhaust all immediate release retries
            else:
                assert phase == SEARCHING and get("uni_sessions") == 1
                assert keys == (0,0) and not t["neutral_before_online"]
                t["neutral_before_online"] = True
            t["media_seen"].append((phase, keys))
        elif get("phase") == ONLINE and b == 10 and "media_inputs" in t:
            # Inspect only the synthetic Consumer Control payload at the fake
            # transport boundary. The common checksum assertion above applies.
            assert message[1] == 0xc3 and message[6:9] == bytes(3)
            assert struct.unpack_from("<HH", message, 2) == t["media_expected"][0]
            if t["drop_release"] and t["media_expected"][0] == (0, 0):
                t["drop_release"] = False
                rc = 1  # lost ACK, next attempt must repeat the same release
            else:
                t["media_expected"].pop(0)
        elif get("phase") == ONLINE and b == 5:
            t["idle_ticks"].append(t["ms"])
            if t.get("media_recovery") == "held":
                rc = 1
            if t.get("jitter") and len(t["idle_ticks"]) == 2:
                t["await_retry"] = True
                rc = 1
            if t.get("fade") and get("uni_sessions") == 1:
                mode = t["fade"]
                t["visited"].append(t["channel"])
                if len(t["visited"]) == 1:
                    t["ms"] += 6 if mode == "late" else 2
                    rc = 1
                    if mode == "input":
                        t["idle_ms"] = 0  # neutral event wins next poll
                    elif mode == "cancel":
                        put("park_requested",1)
                        put("command",3)
                elif mode in ("stay","move","out","slow","six","seven","eight","abort"):
                    attempt = len(t["visited"])
                    anchor = {"stay":77, "move":5, "six":77, "seven":5, "eight":77}.get(mode)
                    rc = int(attempt < {"six":6,"seven":7,"eight":8}.get(mode,1)
                             or t["channel"] != anchor)
                    if rc: t["ms"] += 5 if mode=="slow" else 2
                    if mode=="abort" and attempt==6:
                        put("park_requested",1)
                        put("command",3)
                cap = {"slow":5, "abort":6}.get(mode,8)
                if rc and mode not in ("input","cancel") and len(t["visited"]) < cap:
                    t["await_retry"] = True
        elif b==22:
            t["key_up"]+=1
        else:
            t["wake"]+=1
            if t.get("fade") and not get("uni_sessions"):
                # Establish the first session at the last channel in the list.
                t["search"].append(t["channel"])
                rc = int(t["channel"] != 77)
    elif name == "channel":
        if t.get("fade") == "fault" and get("phase")==ONLINE and a==77:
            rc=1
            t["suspended"]=True
        else:
            t["channel"]=a
    else:
        assert name in ("address","channel")
    uc.reg_write(UC_ARM_REG_R0,int(rc))
    uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))

for missing, silence in ((None, 0), (0, 0), (1, 0), (2, 0), (None, 6000), (None, 300)):
    setup(integrated=True, heap=0x20020000, allocated=set(), reply=b"", step=0, key_up=0,
          wake=0, lose_reply=missing, lost=False, idle_ms=silence, idle_ticks=[],
          jitter=silence == 300, ms=0xfffff700 if silence == 6000 else 100)
    for i, name in enumerate(("send","read","available","size","address","channel","ms")):
        addr=STUB+0x100+i*4
        cpu.hook_add(UC_HOOK_CODE,memory_boundary,name,addr,addr)
    for name in ("malloc","free","ec34_radio_init"):
        addr=sym[name]&~1
        cpu.hook_add(UC_HOOK_CODE,memory_boundary,name,addr,addr)
    put("command",1)
    run("worker",0,0,0)
    assert t["lost"] == (missing is not None)
    assert get("attempts") == (1 if missing is None else 2)
    assert not t["allocated"]
    assert (t["step"],t["wake"],t["key_up"])==(7,1,3),t
    assert get("parked")==1 and get("progress")==6 and get("reports")==1
    assert len(t["reserves"])==1 and get("counter")==t["reserves"][0]+3
    if silence:
        times = t["idle_ticks"]
        assert len(times) > 1 and times[-1] - times[0] >= silence - 40
        gaps = [y - x for x, y in zip(times, times[1:])]
        stats = [get(k) for k in ("uni_keepalives","uni_late","uni_max_gap_ms","uni_failed_gap_ms")]
        if t["jitter"]:
            assert gaps[:2] == [21, 0] and all(g == 14 for g in gaps[2:]), gaps
            assert t["polled_retry"] and not t["await_retry"]
            assert stats == [len(times) - 1, 1, 21, 21], stats
        else:
            assert times[0] < 2**32 <= times[-1]
            assert all(g == 14 for g in gaps), gaps
            assert stats == [len(times), 0, 14, 0], stats
        assert get("attempts") == 1 and t["polls"] == 2
print("PASS real device-side library in ARM image: synthetic replies, checksums, wake, encrypted releases, balanced allocations")
print("PASS missing reply in each of three pairing rounds: no premature save, single retry and successful recovery")
print("PASS 14 ms idle gap across uptime wrap, 21 ms late failure, immediate retry, no re-pair")

# Produce snapshots through the linked keymap, ZMK HID API and endpoint
# wrapper. Use a fresh worker below to avoid recursively entering Unicorn
# from a queue hook. All data stays in the emulated session.
setup()
put("phase", ONLINE)
put("uni_sessions", 1)
expected = []
for pos, down, first, second in [
        (24, True, 0xe9, 0), (24, False, 0, 0),  # Fn + Up
        (29, True, 0xe2, 0), (29, False, 0, 0),  # mute
        (30, True, 0xea, 0), (30, False, 0, 0),  # volume down
        (31, True, 0xe9, 0), (31, False, 0, 0),  # Fn + Right
        (29, True, 0xe2, 0), (31, True, 0xe2, 0xe9),
        (29, False, 0xe9, 0), (31, False, 0, 0)]:
    binding = sym["zmk_keymap"] + 12 * (34 + pos)
    usage = get(binding + 4)
    assert usage >> 16 == 12
    assert run("zmk_hid_press" if down else "zmk_hid_release", usage) == 0
    assert run("__wrap_zmk_endpoint_send_report", usage >> 16) == 0
    expected.append((first, second))
    assert len(t["queue"]) == len(expected) and not t["usb_calls"]
    assert t["queue"][-1] == struct.pack("<HH3xBI", first, second, 1, 1)

setup(integrated=True, bound=True, heap=0x20020000, allocated=set(), reply=b"",
      step=0, key_up=0, wake=0, idle_ticks=[], media_inputs=t["queue"],
      media_expected=expected.copy(), drop_release=True)
for i, name in enumerate(("send","read","available","size","address","channel","ms")):
    addr = STUB + 0x100 + i * 4
    cpu.hook_add(UC_HOOK_CODE, memory_boundary, name, addr, addr)
for name in ("malloc","free","ec34_radio_init"):
    addr = sym[name] & ~1
    cpu.hook_add(UC_HOOK_CODE, memory_boundary, name, addr, addr)
run("worker", 0, 0, 0)
assert not t["media_inputs"] and not t["media_expected"] and not t["drop_release"]
assert get("parked") and get("reports") == len(expected) and not get("uni_losses")
assert not t["usb_calls"] and not t["allocated"] and not get("attempts")
assert (t["wake"], t["key_up"]) == (1, 2)  # only connect and park use keyboard releases
assert get("counter") == t["reserves"][0] + 2
print("PASS Unifying linked Fn mute, volume down and volume up (Up/Right), releases, compact chord, lost release ACK and USB isolation")

# Exercise the worker and the linked library through a full loss/reconnect.
# The reconnect must clear a possible held media key before accepting input.
for usage in (0xe2,0xe9,0xea):
    for fault in ("release","held"):
        for wired in (False,True):
            setup(integrated=True,bound=True,usb=wired,heap=0x20020000,allocated=set(),
                  reply=b"",step=0,key_up=0,wake=0,idle_ticks=[],media_recovery=fault,
                  usage=usage,media_seen=[],neutral_before_online=False)
            t["media_ptr"]=run("zmk_hid_get_consumer_report")+1
            for i,name in enumerate(("send","read","available","size","address","channel","ms")):
                addr=STUB+0x100+i*4
                cpu.hook_add(UC_HOOK_CODE,memory_boundary,name,addr,addr)
            for name in ("malloc","free","ec34_radio_init"):
                addr=sym[name]&~1
                cpu.hook_add(UC_HOOK_CODE,memory_boundary,name,addr,addr)
            run("worker",0,0,0)
            expected=[(ONLINE,(usage,0))]
            if fault=="release": expected += [(ONLINE,(0,0))]*5
            expected.append((SEARCHING,(0,0)))
            assert t["media_seen"]==expected and get("parked") and t["wake"]==2
            assert get("uni_sessions")==2 and get("uni_losses")==get("uni_recoveries")==1
            assert get("uni_loss_cause")== (1 if fault=="release" else 2)
            assert not get("attempts") and not t["usb_calls"] and not t["allocated"]
print("PASS Unifying 12 media recoveries: held through link loss or five missing release ACKs, neutral before online, USB on/off, no replay")

# Inert ACK model only. Run the actual worker, client library and channel
# callback. No real hardware, saved peer or scan is involved.
for mode,expected,stats in [
        ("stay", [77,77], [1,1,0]), ("move", [77,77,5], [1,0,1]),
        ("out", [77,77,5,8,11,77,5,77], [1,0,1]), ("late", [77,5], [0,0,0]),
        ("slow", [77,77,5,8,11], [1,0,1]),
        ("six", [77,77,5,8,11,77], [1,0,1]),
        ("seven", [77,77,5,8,11,77,5], [1,0,1]),
        ("eight", [77,77,5,8,11,77,5,77], [1,0,1]),
        ("abort", [77,77,5,8,11,77], [1,0,1]),
        ("input", [77], [0,0,0]), ("cancel", [77], [0,0,0]), ("fault", [77], [0,0,0])]:
    setup(integrated=True, bound=True, heap=0x20020000, allocated=set(), reply=b"",
          step=0, key_up=0, wake=0, idle_ms=84, idle_ticks=[], ms=0xfffffff1,
          fade=mode, visited=[], search=[])
    for i,name in enumerate(("send","read","available","size","address","channel","ms")):
        addr=STUB+0x100+i*4
        cpu.hook_add(UC_HOOK_CODE,memory_boundary,name,addr,addr)
    for name in ("malloc","free","ec34_radio_init"):
        addr=sym[name]&~1
        cpu.hook_add(UC_HOOK_CODE,memory_boundary,name,addr,addr)
    run("worker",0,0,0)
    assert t["search"] == list(range(5,78,3))
    assert t["visited"][:len(expected)] == expected, (mode,t["visited"])
    assert not t["allocated"] and not get("attempts") and not t["step"]
    assert [get("uni_same_"+k) for k in ("try","ack","miss")] == stats, mode
    assert get("uni_losses")==int(mode in ("out","slow","fault"))
    assert get("uni_recoveries")==int(mode in ("out","slow"))
    assert get("uni_extra")==max(0,len(expected)-5)
    assert get("uni_saved")==int(mode in ("six","seven","eight"))
    if mode in ("out","slow"): assert t["visited"]==expected
    if mode=="fault":
        assert get("phase")==FAULT and get("uni_loss_cause")==4
    else:
        assert get("parked") and get("reports")==int(mode not in ("abort","cancel"))
    if mode not in ("input","cancel"): assert t.get("polled_retry")
print("PASS idle retry, 8-call/36 ms cap, wrap, 20 ms boundary, input, cancel, radio fault")

# Fail two full sweeps. The third starts two channels behind the anchor
# and must reach it in three probes including across channel wrap.
channels = list(range(5,78,3))
for index,anchor in enumerate(channels):
    setup(integrated=True,bound=True,usb=bool(index%2),heap=0x20020000,allocated=set(),
          reply=b"",step=0,ms=0xfffffff0,sweep=anchor,visited=[],rescan=[],neutral_ok=False)
    for i,name in enumerate(("send","read","available","size","address","channel","ms")):
        addr=STUB+0x100+i*4
        cpu.hook_add(UC_HOOK_CODE,memory_boundary,name,addr,addr)
    for name in ("malloc","free","ec34_radio_init"):
        addr=sym[name]&~1
        cpu.hook_add(UC_HOOK_CODE,memory_boundary,name,addr,addr)
    run("worker",0,0,0)
    rotate = (channels*3)[index:]
    assert t["visited"]==[rotate[i] for i in (0,0,1,2,3,0,1,0)]
    assert t["rescan"]==[(channels[(index-shift+i)%25],delay)
                        for shift,delay,size in ((0,0,25),(1,1,25),(2,5,3)) for i in range(size)]
    assert get("uni_quick")==2 and get("uni_scan")==3 and get("uni_extra")==3
    assert get("parked") and get("uni_losses")==get("uni_recoveries")==1
    assert not t["allocated"] and not t["usb_calls"] and not t["pairs"]
    assert outages()==[0,204,204,204], outages()
print("PASS all 25 warm anchors, channel wrap and two failed full sweeps, 204 ms until neutral ACK")

# Overlap adjacent keypad presses, then press/release Fn+Up. Make actual
# endpoint snapshots before running the worker to avoid nested emulation.
def rapid_frames(wired):
    setup(usb=wired)
    put("phase", ONLINE)
    put("uni_sessions", 1)
    pressed_keys = set()
    for item in (1, 2, -1, 3, -2, 4, -3, 5, -4, 6, -5, -6, 7, -7):
        slot = (25, 26, 27, 21, 22, 23, 34 + 24)[abs(item)-1]
        usage = get(sym["zmk_keymap"] + slot*12 + 4)
        media = abs(item) == 7
        assert usage == (0xc00e9 if media else 0x70058 + abs(item))
        assert run("zmk_hid_press" if item > 0 else "zmk_hid_release", usage) == 0
        assert run("__wrap_zmk_endpoint_send_report", usage >> 16) == 0
        frame = t["queue"][-1]
        assert frame[6:] == struct.pack("<BBI", 0, int(media), 1)
        if media:
            assert frame[:6] == struct.pack("<H4x", 0xe9 if item > 0 else 0)
        else:
            (pressed_keys.add if item > 0 else pressed_keys.remove)(usage & 255)
            assert sorted(k for k in frame[:6] if k) == sorted(pressed_keys)
    assert len(t["queue"]) == 14 and not t["usb_calls"]
    return t["queue"]

def rapid_poll(dst, ticks, session):
    # The synthetic fade happens before or during one specific report.
    i = t["polls"]
    if t["idle_ticks"] and i > t["target"] and session == 1:
        assert not t["allocated"], "obsolete failed keepalive survived a direct input ACK"
    if session != 1 or i == len(t["rapid"]):
        assert session == 1 or t["case"] == "out"
        put("park_requested", 1)
        put("command", 3)
        return -1
    if i == t["target"] and t["idle_left"]:
        if not t["idle_ticks"]:
            t["ms"] += (ticks * 1000 + 16384)//32768
        else:
            assert ticks == 0
        return -1
    if i == t["target"] and t["idle_ticks"]:
        assert ticks == 0
    else:
        t["ms"] += t["before"] if i == t["target"] else 6
    cpu.mem_write(dst, t["rapid"][i])
    t["polls"] += 1
    return 0

def rapid_send(message):
    ch = t["channel"]
    if get("phase") != ONLINE:
        if len(message) == 10:
            # Same fake receiver on 77 after a genuine outage.
            return int(ch != 77)
        assert len(message) == 22
        return 0
    if len(message) == 5:
        assert t["idle_left"] > 0
        t["idle_left"] -= 1
        t["idle_ticks"].append(ch)
        t["ms"] += 3 if t["case"].startswith("handoff") else 2
        return 1
    i = t["polls"] - 1
    assert i == len(t["delivered"])
    frame = t["rapid"][i]
    if frame[7]:
        assert len(message) == 10 and message[1] == 0xc3
        assert message[2:6] == frame[:4]
    else:
        assert len(message) == 22
        assert int.from_bytes(message[10:14], "big") == 12001 + i
    if i == t["target"]:
        # All retries, including ambiguous ACKs, must be byte-identical.
        if t["attempts_seen"]:
            assert message == t["first_packet"]
        else:
            t["first_packet"] = message
        t["attempts_seen"].append(ch)
        if t["case"].startswith("handoff"):
            if t["case"]=="handoff-move": t["listening"]=5
            if t["case"]=="handoff-third": t["listening"]=8
            if ch!=t["listening"]:
                t["ms"]+=3
                return 1
        elif len(t["attempts_seen"]) == 1 and t["case"] != "idle":
            t["ms"] += t["duration"]
            return 1
        if t["case"] == "out":
            return 1
        if t["case"] in ("move", "late"):
            t["listening"] = 5
    if ch != t["listening"]:
        return 1
    t["delivered"].append(message)
    return 0

def rapid_keyboard(uc, addr, size, _):
    # Inspect the worker's copy at the library boundary, before encryption.
    if get("phase") == ONLINE:
        frame = t["rapid"][t["polls"]-1]
        assert not frame[7] and uc.reg_read(UC_ARM_REG_R2) == frame[6]
        assert bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), 6)) == frame[:6]

for wired in (False, True):
    rapid = rapid_frames(wired)
    for case, target, idle_fail, before, duration, expected_ch in (
            ("stay", 3, 0, 6, 2, [77,77]),   # digit 3
            ("release", 11, 0, 6, 2, [77,77]),
            ("media", 12, 0, 6, 2, [77,77]),
            ("media_up", 13, 0, 6, 2, [77,77]),
            ("idle", 5, 1, 0, 0, [77]),        # input beats the idle retry
            ("idle", 5, 2, 0, 0, [77]),        # already hopped twice
            ("handoff-stay", 3, 4, 0, 0, [5,77]),
            ("handoff-move", 11, 4, 0, 0, [5]),
            ("handoff-third", 13, 4, 0, 0, [5,77,8]),
            ("both", 5, 1, 0, 2, [77,77]),    # next report also needs a retry
            ("move", 3, 0, 6, 2, [77,77,5]),
            ("edge", 3, 0, 17, 2, [77,77]),   # 19 ms, across uptime wrap
            ("late", 3, 0, 17, 3, [77,5]),    # exactly 20 ms
            ("out", 3, 0, 6, 2, [77,77,5,8,11])):
        setup(integrated=True, bound=True, usb=wired, heap=0x20020000, allocated=set(),
              reply=b"", step=0, ms=0xffffffe8, rapid=rapid, case=case, target=target,
              before=before, duration=duration, idle_left=idle_fail, idle_ticks=[],
              listening=77, delivered=[], attempts_seen=[])
        for i,name in enumerate(("send","read","available","size","address","channel","ms")):
            addr = STUB + 0x100 + i*4
            cpu.hook_add(UC_HOOK_CODE, memory_boundary, name, addr, addr)
        for name in ("malloc","free","ec34_radio_init"):
            addr = sym[name] & ~1
            cpu.hook_add(UC_HOOK_CODE, memory_boundary, name, addr, addr)
        addr = sym["unifying_encrypted_keystroke"] & ~1
        cpu.hook_add(UC_HOOK_CODE, rapid_keyboard, None, addr, addr)
        run("worker", 0, 0, 0)
        assert t["attempts_seen"] == expected_ch, (case, wired, t["attempts_seen"])
        assert t["idle_ticks"] == [77,77,5,8][:idle_fail]
        assert not t["usb_calls"] and not t["allocated"] and not get("attempts")
        assert get("parked") and get("uni_losses") == get("uni_recoveries") == int(case=="out")
        assert get("reports") == len(t["delivered"]) == (target if case=="out" else 14)
        assert get("counter") == (12000 + target + 4 if case=="out" else 12014)
        assert get("input_handoff") == int(idle_fail > 0)
        assert get("input_retry") == int(case not in ("idle", "late") and not case.startswith("handoff"))
        assert get("input_rescued") == int(case in ("stay","release","media","media_up","both","edge"))
        assert get("input_exhausted") == int(case == "out")
        assert get("input_aux") == 0
print("PASS Unifying 28 rapid 123456 rollover and volume scenarios: fresh RF anchor, idle collisions, tx identity, channel move, 19/20/26 ms, retry cap, USB isolation")

# A real reconnect sends a neutral report first. While 1 and 2 from the
# previous session are held, allow 3 and 4 immediately. Their lifts, then
# fresh presses of 1 and 2 must not resurrect or permanently block a key.
for wired in (False,True):
    d1,d2,d3,d4=range(0x59,0x5d)
    for held,guard in (([0,0,d1,d2],False),([2,0,d1],True),([0,0,d1,0x58],True)):
        seq=[] if guard else [(d1,d2,d3),(d4,d3,d2),(d3,d4,d1),(d4,d1,d2),(d1,d2),(d2,),()]
        setup(usb=wired,bound=True,fail_ticks=5,cross=seq,guard=guard,
              at_reconnect=bytes(held).ljust(8,b"\0"),seen=[])
        t["hid"]=run("zmk_hid_get_keyboard_report")+1
        run("worker",0,0,0)
        assert get("uni_recoveries")==get("uni_losses")==1 and get("parked")
        assert t["seen"]==([] if guard else [(d3,),(d4,d3),(d3,d4,d1),(d4,d1,d2),(d1,d2),(d2,),()])
        assert get("input_masked")== (0 if guard else 2)
        assert not t["usb_calls"] and not t["pairs"]
    setup(usb=wired,bound=True,full_after_ack=True)
    run("worker",0,0,0)
    assert get("input_aux")==get("reports")==1 and get("uni_losses")==0
    assert t["encrypted"]==[12000,12001,12002] and not t["usb_calls"]
    assert run("burst_cmd",BIND,1,0)==0
    assert len(t["shell"])==3 and t["shell"][0][0].startswith("EC34Q/1 rev=224 ")
    assert t["shell"][1][1]==[0,0,0,0,1]
    assert t["shell"][2]==("EC34Q/2 extra=%u saved=%u scan=%u quick=%u neutral_fail=%u\n",[0]*5)
print("PASS Unifying rollover across reconnect, old digit quarantine, modifier/non-digit guards, auxiliary RX-full after ACK, read-only EC34Q")

for interrupt in ("park","overflow"):
    setup(usb=True,bound=True,interrupt_tx=interrupt)
    run("worker",0,0,0)
    assert get("parked") and not get("uni_losses") and not get("overrun")
    assert not t["queue"] and not t["usb_calls"] and not t["pairs"]
    # Initial all-up, one interrupted send, (overflow all-up), final all-up.
    assert t["encrypted"]==list(range(12000,12003+int(interrupt=="overflow")))
print("PASS Unifying interrupted input does not bypass final release or overrun cleanup")

# Run adapter + Nordic ESB initialization against isolated register RAM.
# The peripheral model does not implement any over-air or interrupt activity.
setup(integrated=True,rf=True)
for base, length in ((0x10000000,0x2000),(0x40000000,0x30000),(0xe000e000,0x2000)):
    cpu.mem_map(base,length)
def clock_stub(uc,addr,size,user):
    uc.reg_write(UC_ARM_REG_R0,0)
    uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
for name in ("request_hfclk","onoff_release"):
    addr=sym[name]&~1
    cpu.hook_add(UC_HOOK_CODE,clock_stub,name,addr,addr)
res=run("ec34_radio_init",sym["iface"])
assert res==0,hex(res)
assert run("ec34_radio_ok")==1
base=0x40001000
reg=lambda offset: get(base+offset)
assert run("set_channel",8)==0
cpu.mem_write(BIND,bytes([1,2,3,4,5]))
assert run("set_address",BIND)==0
assert reg(0x510)==1 and reg(0x514)==0x30006    # proprietary 2 Mbps, S1=3, LFLEN=6
assert reg(0x518)==0x1040020                  # big endian, base=4, MAXLEN=32
assert reg(0x51c)==0x20c04080 and (reg(0x524)&255)==0xa0
assert reg(0x534)==2 and reg(0x538)==0x11021
assert run("esb_is_idle")==1
run("ec34_radio_idle")
assert run("ec34_radio_ok")==0
assert run("ec34_radio_wake")==0 and run("ec34_radio_ok")==1
print("PASS Nordic ESB initial setup and idle/wake paths in register RAM, clock requests stubbed")

cpu.mem_write(BIND,bytes([5])+bytes(36))
assert run("esb_write_payload",BIND)==0 and run("esb_start_tx")==0
assert reg(0x508)==8 and run("esb_is_idle")==0
run("ec34_radio_idle")
assert run("ec34_radio_ok")==1
print("PASS in-memory ESB transaction setup: primary pipe, address conversion, channel, DPL, CRC, busy guard")
