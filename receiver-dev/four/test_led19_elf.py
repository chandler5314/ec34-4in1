"""Exercise both linked V19 ELF indicators. Only the scheduler and GPIO are stubbed."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
TOP = HERE.parents[1]
sys.path[:0] = [str(HERE.parent / "build-env/pydeps"), str(TOP / "receiver-dev/bolt/testdeps")]
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1,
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
    def callback(uc,addr,size,name):
        if name=="ec34_led_raw":
            events.append(uc.reg_read(UC_ARM_REG_R0))
            result=0
        elif name in ("k_work_reschedule","k_work_reschedule_for_queue"):
            arg=UC_ARM_REG_R0 if name=="k_work_reschedule" else UC_ARM_REG_R1
            assert uc.reg_read(arg)==symbols["hint19_timer"][0] and not pending
            if not fail:
                pending.append(True)
            result=-1 if fail else 1
        else:
            raise AssertionError("Unexpected side effect "+name)
        uc.reg_write(UC_ARM_REG_R0,result & 0xffffffff)
        uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))

    for name in ("ec34_led_raw","k_work_reschedule","k_work_reschedule_for_queue",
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
        assert not pending and events[-1]==1
        setv(name,0)
    call("ec34_show_mode")
    tick()
    setv("current_mode",8)
    tick()
    assert not pending and events[-1]==1
    fail=True
    call("ec34_show_mode")
    assert not pending and events[-1]==1
    print("PASS",mode,"linked Fn+0 indicator, all counts, normal state, priorities, mode change, queue failure")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    four=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else TOP / "receiver-dev/four"
    for mode in ("ble","uni"):
        exercise(four,mode)
