"""Execute the compiled selector in simulated Cortex-M4 flash and RAM.

Run with no arguments for synthetic cases. Optionally append the paths to the
two independently linked BLE and Unifying .bin files, in that order. No device
access. The emulator stops before executing either selected application.
"""
from pathlib import Path
import struct
import sys
import zlib

from merge import BASE, BLE, UNI, END, META, merge, _validate

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bolt/testdeps"))
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_READ,
                     UC_HOOK_MEM_WRITE, UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M4, UC_ARM_REG_PC, UC_ARM_REG_MSP,
                               UC_ARM_REG_CONTROL, UC_ARM_REG_PRIMASK, UC_ARM_REG_BASEPRI,
                               UC_ARM_REG_FAULTMASK, UC_ARM_REG_XPSR)

if not __debug__:
    raise RuntimeError("Run tests without -O")
MAGIC, MASK = 0xec34a701, 0xffffffff


def record(seq, mode):
    check = ~(MAGIC ^ (seq * 0x9e3779b1) ^ (mode * 0x65a3bc27)) & MASK
    return struct.pack("<4I", MAGIC, seq, mode, check)


def synthetic(base, size, sp):
    payload = bytearray(bytes(range(256)) * ((size + 255) // 256))[:size]
    struct.pack_into("<II", payload, 0, sp, base + 0x245)
    return bytes(payload)


def exercise(data, expected, entries=()):
    """entries contains (journal byte offset, raw record) pairs."""
    msp, reset, park = struct.unpack_from("<III", data)
    assert msp == 0x20040000 and reset & 1 and BASE + 0x204 < reset < BLE
    assert park & 1 and BASE + 0x204 < park < BLE
    assert struct.unpack_from("<62I", data, 8) == (park,) * 62
    assert data[0x200:0x204] == b"\xff" * 4
    flash = bytearray(b"\xff") * 0x100000
    flash[BASE:BASE + len(data)] = data
    for offset, entry in entries:
        assert 0 <= offset and offset + len(entry) <= 8192
        flash[END + offset:END + offset + len(entry)] = entry

    arm = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    arm.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    arm.mem_map(0, 0x100000, UC_PROT_READ | UC_PROT_EXEC)
    arm.mem_write(0, bytes(flash))
    arm.mem_map(0x20000000, 0x40000, UC_PROT_READ | UC_PROT_WRITE)
    arm.mem_map(0xe000e000, 0x1000, UC_PROT_READ | UC_PROT_WRITE)
    arm.reg_write(UC_ARM_REG_MSP, msp)
    arm.reg_write(UC_ARM_REG_BASEPRI, 0x60)
    arm.reg_write(UC_ARM_REG_PRIMASK, 1)
    journal_reads, descriptors, writes = set(), set(), {}

    def note_read(cpu, access, addr, size, value, user_data):
        user_data.update(range(addr, addr + size))

    def note_write(cpu, access, addr, size, value, user_data):
        assert size == 4
        writes[addr] = value & MASK

    arm.hook_add(UC_HOOK_MEM_READ, note_read, journal_reads, END, END + 8191)
    arm.hook_add(UC_HOOK_MEM_READ, note_read, descriptors, BASE + META, BASE + META + 15)
    arm.hook_add(UC_HOOK_MEM_WRITE, note_write, None, 0xe000e000, 0xe000efff)
    if expected is None:
        stop = (park & ~1) + 2  # interrupt mask set, next instruction is WFI
    else:
        target_sp, target_reset = struct.unpack_from("<II", flash, expected)
        stop = target_reset & ~1
    arm.emu_start(reset, stop, timeout=15000000, count=25000000)
    assert arm.reg_read(UC_ARM_REG_PC) == stop
    assert set(range(END, END + 8192, 16)) <= journal_reads
    assert BASE + META in descriptors or BASE + META + 8 in descriptors
    assert writes == {
        0xe000e010: 0, 0xe000e180: MASK, 0xe000e184: MASK,
        0xe000e280: MASK, 0xe000e284: MASK, 0xe000ed04: 0x0a000000,
        0xe000ed08: BASE if expected is None else expected,
    }, writes
    if expected is None:
        assert arm.reg_read(UC_ARM_REG_PRIMASK) == 1
        assert arm.mem_read(stop, 2) == b"\x30\xbf"
    else:
        assert arm.reg_read(UC_ARM_REG_MSP) == target_sp
        assert arm.reg_read(UC_ARM_REG_XPSR) & (1 << 24)
        for reg in (UC_ARM_REG_CONTROL, UC_ARM_REG_BASEPRI, UC_ARM_REG_FAULTMASK, UC_ARM_REG_PRIMASK):
            assert arm.reg_read(reg) == 0, reg
    return descriptors


def check_pair(ble, uni):
    data = merge(ble, uni)
    assert len(data) == UNI - BASE + len(uni)
    assert data[BLE - BASE:BLE - BASE + len(ble)] == ble
    assert data[UNI - BASE:] == uni
    assert data[BLE - BASE + len(ble):UNI - BASE] == b"\xff" * (UNI - BLE - len(ble))
    assert struct.unpack_from("<4I", data, META) == (len(ble), zlib.crc32(ble),
                                                   len(uni), zlib.crc32(uni))
    assert BASE + META in exercise(data, BLE)
    assert BASE + META + 8 in exercise(data, UNI, [(8192 - 16, record(1, 6))])
    return data


def test():
    ble = synthetic(BLE, 4129, 0x2000c120)
    uni = synthetic(UNI, 3081, 0x20006bf0)
    data = check_pair(ble, uni)
    selected = [(0, record(9, 6))]
    for mode in (0, 1, 2, 3, 4, 8):
        exercise(data, BLE, [(0, record(1, mode))])
    exercise(data, UNI, selected + [(16, record(10, 4)[:11])])
    exercise(data, UNI, selected + [(16, record(10, 7))])
    exercise(data, BLE, selected + [(4096, record(10, 4))])
    exercise(data, UNI, [(0, record(MASK, 4)), (4096, record(0, 6))])

    broken = bytearray(data)
    broken[BLE - BASE + len(ble) - 1] ^= 1
    exercise(broken, UNI)
    broken[-1] ^= 1
    exercise(broken, None, selected)
    exercise(data[:-1], BLE, selected)
    exercise(data[:BLE - BASE + 200], None)

    for offset, value in ((META, MASK), (META, 0), (META + 4, 0)):
        broken = bytearray(data)
        struct.pack_into("<I", broken, offset, value)
        exercise(broken, UNI)
    for offset, value in ((0, 0x20000000), (0, 0x20040004), (0, 0x20000001),
                          (4, UNI + 0x101), (4, BLE + 0x204), (4, BLE + 1)):
        broken = bytearray(data)
        struct.pack_into("<I", broken, BLE - BASE + offset, value)
        img = broken[BLE - BASE:BLE - BASE + len(ble)]
        struct.pack_into("<I", broken, META + 4, zlib.crc32(img))
        try:
            _validate(img, BLE, UNI)
        except ValueError:
            pass
        else:
            raise AssertionError("host accepted invalid vector")
        exercise(broken, UNI)
    print("PASS synthetic selector: journal, CRC, bounds, fallback, WFI, VTOR, MSP and masks")


if __name__ == "__main__":
    if len(sys.argv) not in (1, 3):
        raise SystemExit("usage: test_selector.py [ble.bin unifying.bin]")
    test()
    if len(sys.argv) == 3:
        image = check_pair(*(Path(arg).read_bytes() for arg in sys.argv[1:]))
        print(f"PASS linked pair: [{BASE:#x}, {BASE + len(image):#x})")
