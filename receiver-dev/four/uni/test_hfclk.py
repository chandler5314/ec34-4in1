"""Exercise the linked nRF52840 clock driver in RAM. No devices or RF are used."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parents[1]/"bolt/testdeps"), str(ROOT.parents[2]/"ec34-review/build-env/pydeps")]
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
                              UC_ARM_REG_R0, UC_ARM_REG_R1, UC_CPU_ARM_CORTEX_M4)

if not __debug__:
    raise RuntimeError("Run without -O")
with (ROOT/"build/zephyr/zmk.elf").open("rb") as stream:
    elf = ELFFile(stream)
    sym = {s.name: s["st_value"] for s in elf.get_section_by_name(".symtab").iter_symbols()}
    segments = [(s["p_vaddr"],s.data()) for s in elf.iter_segments()
                if s["p_type"] == "PT_LOAD" and s["p_filesz"]]

CLOCK, STOP, SP = 0x40000000, 0xe5000, 0x2003ff00
HF_EVENT, LF_EVENT = CLOCK+0x100, CLOCK+0x104
INTENSET, INTENCLR = CLOCK+0x304, CLOCK+0x308
HF_RUN, HF_STAT = CLOCK+0x408, CLOCK+0x40c

def get(address):
    return int.from_bytes(cpu.mem_read(address,4),"little")

def put(address,value):
    cpu.mem_write(address,value.to_bytes(4,"little"))

def run(name,arg=0):
    # Each emu_start is a new top-level call, never inside a Thumb IT block.
    # Unicorn can retain ITSTATE across calls after a conditional MMIO write.
    # Clear just IT[7:2] (xPSR[15:10]) and IT[1:0] (xPSR[26:25]).
    cpu.reg_write(UC_ARM_REG_XPSR,cpu.reg_read(UC_ARM_REG_XPSR) & ~0x0600fc00)
    cpu.reg_write(UC_ARM_REG_R0,arg)
    cpu.reg_write(UC_ARM_REG_SP,SP)
    cpu.reg_write(UC_ARM_REG_LR,STOP|1)
    cpu.emu_start(sym[name]|1,STOP,count=800000)
    assert cpu.reg_read(UC_ARM_REG_PC)==STOP, (name,hex(cpu.reg_read(UC_ARM_REG_PC)))
    rc=cpu.reg_read(UC_ARM_REG_R0)
    return rc if rc < 0x80000000 else rc-(1<<32)

def register_write(uc,access,addr,size,value,data):
    writes.append((addr,size,value))
    # Model only the nRF register side effects needed for these checks.
    if addr==INTENCLR:
        put(INTENSET,get(INTENSET) & ~value)
    elif addr==CLOCK+4 and value==1:  # TASKS_HFCLKSTOP
        put(HF_RUN,0)
        put(HF_STAT,0)

def started():
    put(HF_RUN,1)
    put(HF_STAT,0x10001)  # Running from the external crystal.
    put(HF_EVENT,1)

def fake_time(uc,pc,size,name):
    global ms
    if name=="z_impl_k_sleep":
        ms+=1
        if ms==ready_at:
            started()
            # Return from the shared IRQ to the caller of the simulated sleep.
            uc.reg_write(UC_ARM_REG_PC,sym["nrfx_power_clock_irq_handler"]|1)
            return
        result=0
    else:
        result=(ms*32768+999)//1000
        uc.reg_write(UC_ARM_REG_R1,0)
    uc.reg_write(UC_ARM_REG_R0,result)
    uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))

def boot(stale,*,skip_preinit=False):
    global cpu,ms,writes,mgr
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    for addr,size in ((0,0x100000),(0x20000000,0x40000),(0x10000000,0x2000),
                      (CLOCK,0x30000),(0xe000e000,0x2000)):
        cpu.mem_map(addr,size)
    for addr,payload in segments:
        cpu.mem_write(addr,payload)
    ms,writes=0,[]
    # Zephyr 4.1 init_entry is two ARM pointers. Fail for review if another
    # early initializer could own the clock before the stale-event cleanup.
    first=sym["__init_PRE_KERNEL_1_start"]
    assert first==sym["__init_EARLY_start"]
    entries=[(get(a),get(a+4)) for a in range(first,sym["__init_PRE_KERNEL_2_start"],8)]
    assert entries[:2]==[(sym["nordicsemi_nrf52_init"],0),(sym["ec34_hf_preinit"],0)]
    assert entries[2][0]==sym["clk_init"] and entries[2][1]
    assert sum(fn==sym["ec34_hf_preinit"] for fn,_ in entries)==1
    cpu.hook_add(UC_HOOK_MEM_WRITE,register_write,None,CLOCK,CLOCK+0xfff)
    for name in ("z_impl_k_sleep","z_impl_k_uptime_ticks"):
        pc=sym[name]&~1
        cpu.hook_add(UC_HOOK_CODE,fake_time,name,pc,pc)
    put(HF_EVENT,int(stale))
    put(LF_EVENT,1)
    put(INTENSET,3)  # HF + LF enable bits
    if not skip_preinit:
        assert run("ec34_hf_preinit")==0
        assert writes==[(INTENCLR,4,1)]+([(HF_EVENT,4,0)] if stale else []),writes
        assert get(HF_EVENT)==0 and get(LF_EVENT)==1 and get(INTENSET)==2
        assert cpu.mem_read(sym["inherited_hf_event"],1)==bytes([int(stale)])
        # Poison r0 so a skipped getter cannot pass on a clean boot.
        assert run("ec34_radio_hf_stale",0x60)==int(stale)
    put(LF_EVENT,0)
    assert run("clk_init",entries[2][1])==0
    mgr=run("z_nrf_clock_control_get_onoff",0)
    assert 0x20000000<=mgr<0x20040000
    # Simulate an unrelated shared POWER/CLOCK interrupt before any request.
    run("nrfx_power_clock_irq_handler")

def request(delay=1):
    global ready_at
    ready_at=ms+delay
    return run("request_hfclk")

boot(True,skip_preinit=True)
assert request()==-116 and ms==150
assert request()==-116 and ms==300
print("PASS negative control: stale IRQ without cleanup reproduces timeout and stalled retry")

for stale in (False,True):
    boot(stale)
    assert request()==0 and ms==1
    # A second completed request shares the clock. Releasing one reference
    # must not stop it. Releasing both must allow a fresh start and IRQ.
    assert request()==0 and ms==1
    assert run("onoff_release",mgr)>=0 and get(HF_RUN)==1
    assert run("onoff_release",mgr)>=0 and get(HF_RUN)==0
    assert request()==0 and ms==2
print("PASS pre-kernel order, HF-only cleanup, fresh and inherited latches, shared refs and wake")

boot(True)
assert request(150)==0 and ms==150
boot(False)
assert request(151)==-116 and ms==150
started()
run("nrfx_power_clock_irq_handler")
assert get(HF_RUN)==0  # Late completion after cancellation has no owner.
assert request()==0 and ms==151
print("PASS deadline completion, timeout cancellation, late IRQ and subsequent clock acquisition")
