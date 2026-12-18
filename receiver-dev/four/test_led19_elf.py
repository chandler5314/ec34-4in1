"""Run both linked LED engines, the ZMK divider and the Fn+7 read path on Cortex-M4."""
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
TOP = HERE.parents[1]
sys.path[:0] = [str(TOP / "ec34-review/build-env/pydeps"), str(TOP / "receiver-dev/bolt/testdeps")]
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_PC, UC_CPU_ARM_CORTEX_M4)


def exercise(four, mode):
    cpu=Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    cpu.mem_map(0,0x100000)
    cpu.mem_map(0x20000000,0x40000)
    with (four / mode / "build/zephyr/zmk.elf").open("rb") as f:
        elf=ELFFile(f)
        symbols={x.name:(x["st_value"],x["st_size"]) for x in elf.get_section_by_name(".symtab").iter_symbols()}
        for seg in elf.iter_segments():
            if seg["p_type"]=="PT_LOAD" and seg["p_filesz"]:
                cpu.mem_write(seg["p_vaddr"],seg.data())

    def setv(name,value):
        addr,size=symbols[name]
        cpu.mem_write(addr,value.to_bytes(size,"little"))

    def get(name):
        return bytes(cpu.mem_read(*symbols[name]))

    events=[]
    pending=[]
    fail=False
    config=(four/mode/"build/zephyr/.config").read_text("utf8")
    assert "CONFIG_SYS_CLOCK_TICKS_PER_SEC=32768" in config
    samples=[]
    raw=None
    ready=True
    cancel=False
    setups=[]
    durations=[]
    publications=[]
    submitted=[]
    def callback(uc,addr,size,name):
        if name=="ec34_led_raw":
            events.append(uc.reg_read(UC_ARM_REG_R0))
            result=0
        elif name in ("k_work_reschedule","k_work_reschedule_for_queue"):
            arg=UC_ARM_REG_R0 if name=="k_work_reschedule" else UC_ARM_REG_R1
            assert uc.reg_read(arg)==symbols["hint19_timer"][0] and not pending
            if not fail:
                pending.append(True)
                tickreg=UC_ARM_REG_R2 if name.endswith("_queue") or "CONFIG_TIMEOUT_64BIT=y" in config else UC_ARM_REG_R1
                durations.append(uc.reg_read(tickreg))
            result=-1 if fail else 1
        elif name=="z_impl_device_is_ready":
            result=int(ready)
        elif name=="adc_nrfx_channel_setup":
            cfg=bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1),8))
            # Nordic input selector 6 is AIN5. Channel slot 0 is distinct
            # from the matrix slot 1. Verify the compiled driver setup.
            assert cfg[4]&31==0 and cfg[5]==6, cfg.hex()
            setups.append(cfg)
            result=0
        elif name=="adc_nrfx_read":
            assert raw is not None and setups
            opts,mask,buf,n,bits,oversample=struct.unpack("<IIIIBB",uc.mem_read(uc.reg_read(UC_ARM_REG_R1),18))
            assert (opts,mask,n,bits,oversample)==(0,1,2,12,4)
            samples.append(raw)
            if cancel: setv("switching",1)
            if raw>=0: uc.mem_write(buf,struct.pack("<H",raw))
            result=-5 if raw<0 else 0
        elif name=="k_work_submit":
            assert uc.reg_read(UC_ARM_REG_R0)==symbols["ec34_sample_work"][0]
            submitted.append("sample")
            result=1
        elif name=="k_work_submit_to_queue":
            assert uc.reg_read(UC_ARM_REG_R0)==symbols["lowprio_work_q"][0]
            assert uc.reg_read(UC_ARM_REG_R1)==symbols["battery_work"][0]
            submitted.append("publish")
            result=1
        elif name=="raise_zmk_battery_state_changed":
            result=0
        elif name=="bt_bas_set_battery_level":
            publications.append(uc.reg_read(UC_ARM_REG_R0))
            setv("battery_level",publications[-1])
            result=0
        else:
            raise AssertionError("Unexpected side effect "+name)
        uc.reg_write(UC_ARM_REG_R0,result & 0xffffffff)
        uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))

    for name in ("ec34_led_raw","k_work_reschedule","k_work_reschedule_for_queue",
                 "adc_nrfx_channel_setup","adc_nrfx_read","z_impl_device_is_ready",
                 "k_work_submit","k_work_submit_to_queue","raise_zmk_battery_state_changed",
                 "bt_bas_set_battery_level",
                 "ec34_choice_save","ec34_bolt_arm","ec34_refresh_endpoint","ec34_uni_pause",
                 "ec34_uni_resume","z_impl_k_msgq_put","sys_reboot"):
        if name not in symbols:
            continue
        addr=symbols[name][0]&~1
        cpu.hook_add(UC_HOOK_CODE,callback,name,addr,addr)

    def call(name,value=0):
        cpu.reg_write(UC_ARM_REG_SP,0x2003ff00)
        cpu.reg_write(UC_ARM_REG_LR,0xff001)
        cpu.reg_write(UC_ARM_REG_R0,value)
        cpu.emu_start(symbols[name][0] | 1,0xff000,count=5000)
        assert cpu.reg_read(UC_ARM_REG_PC)==0xff000
        return cpu.reg_read(UC_ARM_REG_R0)

    def tick():
        assert pending.pop()
        call("hint19_tick")

    setv("ready",1)
    if mode=="ble":
        setv("route",1)
    for value,count in enumerate((3,4,5,6,2,0,1,0,8,0)):
        assert call("ec34_mode_pulses",value)==count
        setv("current_mode",value)
        call("ec34_led_normal",1)
        events.clear()
        state=[s for s in ("ready","current_mode","switching","last_rc","route","phase",
                           "active_profile","profiles","holding","command","change_queue") if s in symbols]
        saved=[get(s) for s in state]
        call("ec34_show_mode")
        if count:
            for step in range(2*count+1):
                tick()
                call("ec34_led_normal",1-(step%2))
                call("ec34_show_mode")
                assert len(events)==step+1 and events[-1]==step%2
            call("ec34_led_normal",0)
            tick()
            assert events==[0]+[1,0]*count+[0]
        else:
            assert not events
        assert not pending and saved==[get(s) for s in state]
    setv("current_mode",0 if mode=="ble" else 6)
    call("ec34_led_normal",0)
    # Invoke the actual divider init and both gauge reads, stubbing only
    # the nRF ADC boundary. ADC codes traverse the 820k/2M divider and ZMK
    # curve before the LED count is selected. No precomputed % is injected.
    dev,=[addr for name,(addr,size) in symbols.items() if name.startswith("__device_dts_ord_")
          and size>=20 and int.from_bytes(cpu.mem_read(addr+4,4),"little")==symbols["bvd_cfg"][0]]
    assert call("bvd_init",dev)==0 and len(setups)==1
    inputs={}
    for code in range(4096):
        mv=((code*3600)>>12)*282//200
        if 3250<=mv<=4250:
            pct=0 if mv<=3450 else min(100,mv*2//15-459)
            inputs[pct]=(code,mv)
    assert set(inputs)==set(range(101))
    def ms(value): return (value*32768+999)//1000
    for pct,(raw,mv) in inputs.items():
        before=len(samples)
        saved=[get(s) for s in state]
        events.clear()
        durations.clear()
        call("ec34_show_battery")
        assert not events and len(samples)==before
        count=max(1,(pct+19)//20)
        for _ in range(2*count+1):
            tick()
            call("ec34_show_battery")
            call("ec34_show_mode")
        tick()
        assert not pending and len(samples)==before+1
        assert int.from_bytes(get("battery22_last"),"little")==((mv<<8)|pct)
        assert events==[0]+[1,0]*count+[0], (pct,events)
        assert durations==[0,ms(240)]+[ms(160),ms(180)]*(count-1)+[ms(160),ms(480)],durations
        assert saved==[get(s) for s in state]
    assert int.from_bytes(get("battery22_queries"),"little")==101
    # Failed conversion, open battery switch, implausible high voltage and
    # missing hardware must never replay the preceding high charge reading.
    for raw,ready in ((-1,True),(0,True),(4095,True),(3210,False)):
        events.clear()
        durations.clear()
        call("ec34_show_battery")
        for _ in range(4): tick()
        assert not pending and events==[0,1,0,0]
        assert durations==[0,ms(240),ms(1500),ms(480)]
        assert int.from_bytes(get("battery22_last"),"little",signed=True)<0
    ready=True
    cancel=True
    call("ec34_show_battery")
    tick()
    assert not pending and not events[-1] and get("switching")[0]
    cancel=False
    before=len(samples)
    call("ec34_show_battery")
    assert not pending and len(samples)==before
    print("PASS",mode,"Fn+7 real AIN5 divider, 0..100%, timings, 4 invalid states, cancellation")
    setv("switching",1)
    call("ec34_show_mode")
    assert not pending
    setv("switching",0)
    if mode=="ble":
        setv("active_profile",3)
        priorities=[("waiting",1),("confirming",1),("normal_peer",1)]
        setv("current_pattern",3)
        assert not call("ec34_led_priority")   # forced USB, even with a stale pattern
        setv("route",2)
        assert call("ec34_led_priority")
        setv("current_pattern",0)
    else:
        priorities=[("holding",1),("command",1),("phase",3),("phase",7)]
    for name,value in priorities:
        call("ec34_show_mode")
        tick()
        setv(name,value)
        call("ec34_led_normal",1)
        assert events[-1]==1
        tick()
        call("ec34_show_mode")
        call("ec34_show_battery")
        assert not pending and events[-1]==1
        setv(name,0)
    call("ec34_show_mode")
    tick()
    setv("current_mode",8)
    tick()
    assert not pending and events[-1]==1
    fail=True
    call("ec34_show_mode")
    call("ec34_show_battery")
    assert not pending and events[-1]==1
    print("PASS",mode,"linked Fn+0 indicator, all counts, normal state, priorities, mode change, queue failure")
    assert not publications and not submitted
    if mode=="ble":
        # Run the linked ZMK timer, serialized read and low-priority BAS handoff.
        # Reject a failed read, suppress repeated levels, and report a real 0%.
        for raw in (inputs[64][0],-1,inputs[64][0],inputs[0][0],inputs[100][0]):
            before=len(samples)
            call("zmk_battery_timer")
            assert submitted==["sample"] and len(samples)==before
            call("ec34_periodic_sample")
            assert submitted==["sample","publish"] and len(samples)==before+1
            call("zmk_battery_work")
            submitted.clear()
        assert publications==[64,0,100], publications
        print("PASS BLE battery timer -> system queue -> low-priority BAS, errors and repeats")
    else:
        assert "zmk_battery_timer" not in symbols


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    four=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else HERE
    for mode in ("ble","uni"):
        exercise(four,mode)
