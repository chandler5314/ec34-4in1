"""Run the four-mode journal from a linked Cortex-M4 ELF in Unicorn.

Run python -B test_journal.py after building ble. Optionally pass a second
build's zmk.elf path instead. No peripherals, device dumps or flash access.
"""
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parent / "bolt/testdeps"),
                str(ROOT.parents[1] / "ec34-review/build-env/pydeps")]
from elftools.elf.elffile import ELFFile
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, UC_HOOK_CODE,
                     UC_PROT_EXEC, UC_PROT_READ)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                              UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                              UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4)

if not __debug__:
    raise RuntimeError("Run without -O, assertions are required")

START, PAGE, SIZE = 0xE8000, 4096, 8192
RAM, SP, AREA, STOP = 0x20000000, 0x2003FF00, 0x20030000, 0xFF000
REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
AUTO, USB, BOLT, UNI = 8, 0, 4, 6
MAGIC, MASK = 0xEC34A701, 0xFFFFFFFF
EIO, EINVAL = -5, -22
ERASED = b"\xff" * SIZE


def record(seq, mode):
    """Independent reference for the persisted little-endian record format."""
    check = ~(MAGIC ^ (seq * 0x9E3779B1) ^ (mode * 0x65A3BC27)) & MASK
    return struct.pack("<IIII", MAGIC, seq, mode, check)


class Journal:
    def __init__(self, path):
        cpu = self.cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        cpu.mem_map(0, 0x100000)
        cpu.mem_map(RAM, 0x40000)
        with path.open("rb") as stream:
            elf = ELFFile(stream)
            symbols = {s.name: (s["st_value"], s["st_size"])
                       for s in elf.get_section_by_name(".symtab").iter_symbols() if s.name}
            for seg in elf.iter_segments():
                if seg["p_type"] == "PT_LOAD" and seg["p_filesz"]:
                    addr = seg["p_vaddr"]
                    assert addr >= RAM or addr + seg["p_filesz"] <= START
                    cpu.mem_write(addr, seg.data())
        self.sym = {name: addr for name, (addr, _) in symbols.items()}
        # Use the ID from this ELF's actual Zephyr flash map, never an ID
        # inferred from which argument the routine under test happens to use.
        base, length = symbols["default_flash_map"]
        entries, = struct.unpack("<I", cpu.mem_read(self.sym["flash_map_entries"], 4))
        stride, rem = divmod(length, entries)
        assert not rem and stride in (16, 20)
        areas = [struct.unpack("<B3xII", cpu.mem_read(base + i * stride, 12))
                 for i in range(entries)]
        self.area_id, = [i for i, off, size in areas if (off, size) == (START, SIZE)]
        for i, off, size in areas:
            assert i == self.area_id or off + size <= START or off >= START + SIZE, areas
        # Guest code cannot write any flash directly. Only the hooks below
        # synchronize the separate two-page model into read-only guest memory.
        cpu.mem_protect(0, 0x100000, UC_PROT_READ | UC_PROT_EXEC)
        for name in ("flash_area_open", "flash_area_write", "flash_area_erase", "flash_area_close"):
            addr = self.sym[name] & ~1
            cpu.hook_add(UC_HOOK_CODE, self.flash_call, name, addr, addr)
        self.flash = bytearray(ERASED)
        self.initial_ram = bytes(cpu.mem_read(RAM, 0x40000))
        self.initial_cpu = cpu.context_save()
        self.reboot()

    def reboot(self, prefix=None):
        if prefix is not None:
            assert len(prefix) <= SIZE
            self.flash[:] = prefix.ljust(SIZE, b"\xff")
        self.cpu.context_restore(self.initial_cpu)
        self.cpu.mem_write(RAM, self.initial_ram)
        self.cpu.mem_write(START, bytes(self.flash))
        self.opened = False
        self.trace = []
        self.fault = None
        self.cut = False

    def update(self, off, data):
        assert 0 <= off <= off + len(data) <= SIZE
        self.flash[off:off + len(data)] = data
        self.cpu.mem_write(START + off, data)

    def flash_call(self, cpu, addr, size, name):
        a, b, c, d = (cpu.reg_read(reg) for reg in REGS)
        fault = self.fault
        rc = 0
        if name == "flash_area_open":
            assert not self.opened and a == self.area_id
            assert RAM <= b <= RAM + 0x40000 - 4
            self.trace.append("open")
            if fault == "open":
                rc = EIO
            else:
                self.opened = True
                base = 0xEC000 if fault == "wrong_base" else START
                length = PAGE if fault == "wrong_size" else SIZE
                cpu.mem_write(AREA, struct.pack("<B3xIII", a, base, length, 0))
                cpu.mem_write(b, struct.pack("<I", AREA))
        else:
            assert self.opened and a == AREA
            if name == "flash_area_close":
                self.trace.append("close")
                self.opened = False
            elif name == "flash_area_erase":
                assert b in (0, PAGE) and c == PAGE
                self.trace.append(("erase", b))
                if fault == "erase":
                    rc = EIO
                elif fault == "erase_cut":
                    self.update(b, ERASED[:PAGE // 2])
                    self.cut = True
                else:
                    self.update(b, ERASED[:PAGE])
            elif name == "flash_area_write":
                assert d == 16 and b % 16 == 0 and b <= SIZE - d
                assert self.flash[b:b+d] == ERASED[:d], "Reused an occupied flash slot"
                assert RAM <= c <= RAM + 0x40000 - d
                self.trace.append(("write", b))
                data = bytes(cpu.mem_read(c, d))
                if isinstance(fault, int):
                    # Stop before the simulated flash call returns. RAM and
                    # execution state are discarded at the next reboot.
                    assert 0 <= fault <= d
                    self.update(b, data[:fault])
                    self.cut = True
                elif fault == "write":
                    rc = EIO
                elif fault == "drop":
                    pass  # False success, caller must verify by readback.
                else:
                    self.update(b, data)
                    if fault == "committed_error":
                        rc = EIO
            else:
                raise AssertionError(name)
        if self.cut:
            cpu.emu_stop()
            return
        cpu.reg_write(UC_ARM_REG_R0, rc & MASK)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def call(self, name, arg=0, fault=None):
        assert not self.cut and not self.opened
        self.fault = fault
        self.trace = []
        self.cpu.reg_write(UC_ARM_REG_R0, arg)
        self.cpu.reg_write(UC_ARM_REG_SP, SP)
        self.cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.cpu.emu_start(self.sym[name] | 1, STOP, count=150000)
        assert self.cpu.mem_read(START, SIZE) == self.flash
        if self.cut:
            return None
        assert self.cpu.reg_read(UC_ARM_REG_PC) == STOP and not self.opened, (name, self.trace)
        return self.cpu.reg_read(UC_ARM_REG_R0)

    def selected(self, expected):
        actual = self.call("ec34_selected")
        assert actual == expected and not self.trace, (actual, expected, self.trace)

    def save(self, mode, expected=0, fault=None):
        actual = self.call("ec34_choice_save", mode, fault)
        assert actual == (None if expected is None else expected & MASK), (mode, fault, actual, self.trace)
        return self.trace


def test_modes(j):
    j.reboot(b"")
    j.selected(AUTO)
    assert j.save(AUTO) == []
    for invalid in (5, 7, 9, MASK):
        assert j.save(invalid, EINVAL) == []
    assert j.flash == ERASED
    for i, mode in enumerate((USB, 1, 2, 3, BOLT, UNI, AUTO)):
        assert j.save(mode) == ["open", ("write", i * 16), "close"]
        assert j.flash[i*16:i*16+16] == record(i + 1, mode)
        j.reboot()
        j.selected(mode)
        assert j.save(mode) == [], "Repeated selection must not wear flash"


def test_integrity(j):
    old = record(1, USB)
    for bit in range(128):
        broken = bytearray(record(2, UNI))
        broken[bit // 8] ^= 1 << (bit % 8)
        j.reboot(old + broken)
        j.selected(USB)
    j.reboot(old + record(2, 5) + record(3, 7))
    j.selected(USB)
    assert j.save(BOLT) == ["open", ("write", 48), "close"]
    j.reboot()
    j.selected(BOLT)
    j.reboot(record(MASK - 1, USB))
    for seq, mode in ((MASK, BOLT), (0, UNI), (1, AUTO)):
        j.save(mode)
        assert record(seq, mode) in j.flash
        j.reboot()
        j.selected(mode)


def test_failures(j):
    old = record(1, BOLT)
    for fault in ("open", "wrong_base", "wrong_size", "write", "drop", "committed_error"):
        j.reboot(old)
        bad_map = fault in ("wrong_base", "wrong_size")
        trace = j.save(UNI, EINVAL if bad_map else EIO, fault)
        if bad_map:
            assert trace == ["open", "close"]
        elif fault == "open":
            assert trace == ["open"]
        else:
            assert trace == ["open", ("write", 16), "close"]
        committed = fault == "committed_error"
        assert j.flash == (old + (record(2, UNI) if committed else b"")).ljust(SIZE, b"\xff")
        j.reboot()
        j.selected(UNI if committed else BOLT)
        assert bool(j.save(UNI)) != committed
        j.selected(UNI)
    for n in range(17):
        j.reboot(old)
        j.save(UNI, None, n)
        assert j.cut and j.flash == (old + record(2, UNI)[:n]).ljust(SIZE, b"\xff")
        j.reboot()
        j.selected(UNI if n == 16 else BOLT)
        # Retry must skip any slot left partially programmed.
        if n < 16:
            assert j.save(UNI) == ["open", ("write", 32 if n else 16), "close"]
        else:
            assert j.save(UNI) == []
        j.selected(UNI)


def test_rollover(j):
    j.reboot(b"")
    for index in range(769):
        mode = UNI if index % 2 else BOLT
        off = (index * 16) % SIZE
        erase = [("erase", off)] if index and not off % PAGE else []
        assert j.save(mode) == ["open", *erase, ("write", off), "close"]
        assert j.flash[off:off + 16] == record(index + 1, mode)
        if index in (255, 256, 511, 512, 767, 768):
            j.reboot()
            j.selected(mode)
            assert j.save(mode) == []
        if index == 511:
            full = bytes(j.flash)
    for fault in ("erase", "erase_cut", "write", 0, 4, 8, 12, 16):
        j.reboot(full)
        j.selected(UNI)
        trace = j.save(USB, EIO if fault in ("write", "erase") else None, fault)
        assert trace[:2] == ["open", ("erase", 0)]
        assert j.flash[PAGE:] == full[PAGE:], "Erased page containing the newest valid choice"
        j.reboot()
        j.selected(USB if fault == 16 else UNI)
        j.save(USB)
        j.reboot()
        j.selected(USB)


if __name__ == "__main__":
    image = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "ble/build/zephyr/zmk.elf"
    journal = Journal(image)
    for test in (test_modes, test_integrity, test_failures, test_rollover):
        test(journal)
        print("PASS", test.__name__)
    print("PASS ARM journal: 0xe8000..0xea000 only, 769 changes, 3 page switches")
