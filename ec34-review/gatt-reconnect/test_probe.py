"""Run the synthetic ARM harness. No device I/O or project build."""
from pathlib import Path
import sys,os,subprocess
base=Path(__file__).resolve().parent
env=base.parent/'build-env'
sys.path[:0]=[str(env/'pydeps'),str(base.parents[1]/'receiver-dev/bolt/testdeps')]
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_CPU_ARM_CORTEX_M4

if not __debug__: raise RuntimeError("Assertions required")
gcc=env/'zephyr-sdk-0.17.0/arm-zephyr-eabi/bin/arm-zephyr-eabi-gcc.exe'
subprocess.run([str(gcc),'-mcpu=cortex-m4','-mthumb','-std=c11','-O1','-fno-builtin',
                '-ffreestanding','-nostdlib','-Wl,--entry=run_audit,-Ttext=0x10000,-Tbss=0x20000000',
                '-o','mock.elf','test_probe.c'],cwd=base,env=dict(os.environ,
                TMP=str(base),TEMP=str(base),TMPDIR=str(base)),check=True)
cpu=Uc(UC_ARCH_ARM,UC_MODE_MCLASS|UC_MODE_THUMB)
cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
cpu.mem_map(0,0x100000)
cpu.mem_map(0x20000000,0x40000)
with (base/'mock.elf').open('rb') as f:
    elf=ELFFile(f)
    entry=elf['e_entry']
    for seg in elf.iter_segments():
        if seg['p_type']=='PT_LOAD' and seg['p_filesz']:
            cpu.mem_write(seg['p_vaddr'],seg.data())
cpu.reg_write(UC_ARM_REG_SP,0x2003ff00)
cpu.reg_write(UC_ARM_REG_LR,0xff001)
cpu.emu_start(entry|1,0xff000,count=200000)
from unicorn.arm_const import UC_ARM_REG_PC
assert cpu.reg_read(UC_ARM_REG_PC)==0xff000
assert cpu.reg_read(UC_ARM_REG_R0)==0,cpu.reg_read(UC_ARM_REG_R0)
print('PASS ARM unit harness: eligible connection, ordinary/old/post-auth exclusions, 13 opcodes, 55 local handles, ATT errors')
