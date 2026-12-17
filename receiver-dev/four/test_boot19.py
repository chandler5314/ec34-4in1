"""Exercise both linked EC34 boot chords in a Cortex-M4 emulator.

Run python -B test_boot19.py [receiver-dev/four]. No host device is opened.
Only the workqueue clock, layer state, USB ready, boot-mode write and reset
are simulated. Both pairing guards and the actual event decoders run on ARM.
"""
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
ROOT = (Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else
        HERE if (HERE / "test_journal.py").is_file() else
        HERE.parent / "v19/receiver-dev/four")
sys.path[:0] = [str(ROOT), str(HERE.parent / "build-env/pydeps"),
                str(HERE.parents[1] / "receiver-dev/bolt/testdeps")]
from test_journal import (Journal, RAM, SP, STOP, REGS, MASK, UC_HOOK_CODE,
                          UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR)

if not __debug__:
    raise RuntimeError("Assertions must be enabled")

FN, ENTER, DOT = 1, 28, 33
EVENT = RAM + 0x31000
TICKS = 32768


class Boot(Journal):
    def __init__(self, app):
        self.ble = app == "ble"
        image = ROOT / app / "build/zephyr/zmk.elf"
        super().__init__(image)
        cfg = set(image.with_name(".config").read_text(encoding="utf-8").splitlines())
        assert {"CONFIG_RETENTION_BOOT_MODE=y", "CONFIG_ZMK_BOOTMODE_BOOTLOADER_MAGIC_VALUE=0x57",
                f"CONFIG_SYS_CLOCK_TICKS_PER_SEC={TICKS}"} <= cfg
        for name in ("sys_clock_tick_get", "sys_clock_tick_get_32", "k_work_reschedule",
                     "k_work_cancel_delayable", "zmk_usb_is_hid_ready",
                     "zmk_keymap_layer_active", "bootmode_set", "sys_reboot"):
            if name == "sys_clock_tick_get_32" and name not in self.sym:
                continue
            where = self.sym[name] & ~1
            self.cpu.hook_add(UC_HOOK_CODE, self.hook, name, where, where)
        for event in ("zmk_position_state_changed", "zmk_usb_conn_state_changed"):
            sub = self.sym["zmk_event_sub_ec34_boot19" + event]
            assert struct.unpack("<II", self.cpu.mem_read(sub, 8)) == (
                self.sym["zmk_event_" + event], self.sym["zmk_listener_ec34_boot19"])
        assert self.binding(0, FN) == (b"momentary_layer", 1)
        assert self.binding(0, ENTER) == (b"key_press", 0x70058)
        assert self.binding(0, DOT) == (b"key_press", 0x70063)
        for i in (ENTER, DOT):
            assert self.binding(1, i) == (b"none", 0)
        assert all(self.binding(1, i)[0] != b"bootload" for i in range(34))

    def binding(self, layer, index):
        ptr = self.sym["zmk_keymap"] + 12 * (34 * layer + index)
        addr, value = struct.unpack("<II", self.cpu.mem_read(ptr, 8))
        return bytes(self.cpu.mem_read(addr, 32)).split(b"\0")[0], value

    def put(self, name, value):
        self.cpu.mem_write(self.sym[name], struct.pack("<I", value & MASK))

    def read(self, name):
        return struct.unpack("<i", self.cpu.mem_read(self.sym[name], 4))[0]

    def fresh(self):
        self.reboot(b"")
        self.now = 0
        self.usb, self.layer = True, False
        self.resets = self.writes = self.fail = self.schedule_error = 0
        self.scheduled = False
        assert self.read("ready") == 0  # Radio has never initialized.

    def hook(self, cpu, addr, size, name):
        a = cpu.reg_read(REGS[0])
        value = 0
        if name.startswith("sys_clock_tick_get"):
            value = (self.now * TICKS + 999) // 1000
            cpu.reg_write(REGS[1], value >> 32)
        elif name == "k_work_reschedule":
            assert a == self.sym["boot19_work"]
            self.scheduled = not self.schedule_error
            value = self.schedule_error or 1
        elif name == "k_work_cancel_delayable":
            assert a == self.sym["boot19_work"]
            self.scheduled = False
        elif name == "zmk_usb_is_hid_ready":
            value = int(self.usb)
        elif name == "zmk_keymap_layer_active":
            assert a == 1
            value = int(self.layer)
        elif name == "bootmode_set":
            assert a == 1 and self.usb and self.layer and self.read("switching") == 1
            self.writes += 1
            value = self.fail
        elif name == "sys_reboot":
            assert a == 0 and self.writes == 1 and not self.fail
            self.resets += 1
            cpu.reg_write(UC_ARM_REG_PC, STOP)
            return
        else:
            raise AssertionError(name)
        cpu.reg_write(REGS[0], value & MASK)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def invoke(self, name, arg):
        for reg, val in zip(REGS, (arg, 0, 0, 0)):
            self.cpu.reg_write(reg, val)
        self.cpu.reg_write(UC_ARM_REG_SP, SP)
        self.cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.cpu.emu_start(self.sym[name] | 1, STOP, count=20000)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == STOP
        assert not self.trace and not self.opened
        return self.cpu.reg_read(REGS[0])

    def key(self, pos, pressed=True, source=255):
        if pos == FN and source == 255:
            self.layer = pressed
        ev = self.sym["zmk_event_zmk_position_state_changed"]
        self.cpu.mem_write(EVENT, struct.pack("<I4xB3xIB7xQ", ev, source, pos, pressed, self.now))
        assert self.invoke("boot19_listener", EVENT) == 0

    def disconnect(self):
        self.usb = False
        ev = self.sym["zmk_event_zmk_usb_conn_state_changed"]
        self.cpu.mem_write(EVENT, struct.pack("<I4xI", ev, 0))
        assert self.invoke("boot19_listener", EVENT) == 0

    def start(self, *seq):
        for key in seq or (FN, DOT, ENTER):
            self.key(key)

    def tick(self, elapsed):
        # Also exercise a late callback after cancellation or replacement.
        self.now += elapsed
        self.scheduled = False
        self.invoke("boot19_tick", self.sym["boot19_work"])

    def silent(self, ms=3000):
        self.tick(ms)
        assert not (self.writes or self.resets)


def exercise(b):
    for order in ((FN, DOT, ENTER), (FN, ENTER, DOT)):
        b.fresh()
        b.now = (1 << 32) - 4024  # 3 s before final key, then wrap at hold +1024 ms
        b.start(*order[:2])
        b.silent()
        b.key(order[2])
        assert b.scheduled
        b.silent(1999)
        b.start(*order)  # repeated downs cannot extend or restart the hold
        b.silent(1)
        assert b.scheduled
        b.tick(25)
        assert b.writes == b.resets == 1
        b.tick(2000)
        assert b.writes == b.resets == 1

    b.fresh()
    b.put("ready", 1)
    b.start()
    for _ in range(40):
        assert b.scheduled
        b.silent(50)
    b.silent(24)
    b.tick(1)
    assert b.writes == b.resets == 1

    for order in ((FN,), (FN, ENTER), (FN, DOT), (ENTER, DOT),
                  (ENTER, FN, DOT), (DOT, FN, ENTER), (FN, 22), (FN, 14, ENTER),
                  (FN, DOT, 0, ENTER), (FN, DOT, ENTER, 19)):
        b.fresh()
        b.start(*order)
        b.silent()
    for pos in (FN, ENTER, DOT):
        b.fresh()
        b.start()
        b.silent(2000)
        b.key(pos, False)
        assert not b.scheduled
        b.silent()
        b.key(pos)
        b.silent(1500)
        if pos == FN:
            b.silent()
        else:
            b.tick(525)
            assert b.writes == b.resets == 1

    b.fresh()
    b.start(FN, DOT)
    b.key(ENTER, True, 0)
    b.silent()
    b.fresh()
    b.usb = False
    b.start()
    b.usb = True
    b.silent()
    b.fresh()
    b.start()
    b.disconnect()
    b.usb = True
    b.silent()
    for field in ("usb", "layer"):
        b.fresh()
        b.start()
        setattr(b, field, False)
        b.silent()
        setattr(b, field, True)
        b.silent()

    guards = [("switching", 1)]
    guards += ([("normal_peer", 1), ("confirming", 1)] if b.ble else
               [("phase", 3), ("command", 1), ("holding", 1)])
    for field, value in guards:
        for during in (True, False):
            b.fresh()
            if during:
                b.start()
            b.put(field, value)
            if not during:
                b.start()
            b.silent()
            b.put(field, 0)
            b.silent()
    if not b.ble:
        for phase in (2, 6, 7):  # no bond, retry, fault
            b.fresh()
            b.put("phase", phase)
            b.start()
            b.tick(2025)
            assert b.resets == 1
    b.fresh()
    b.schedule_error = -12
    b.start()
    b.silent()
    b.fresh()
    b.fail = -5
    b.start()
    b.tick(2025)
    assert b.writes == 1 and not b.resets and b.read("last_rc") == -5
    assert not b.read("switching")
    b.tick(2025)
    assert b.writes == 1 and not b.resets


if __name__ == "__main__":
    for engine in ("ble", "uni"):
        exercise(Boot(engine))
        print("PASS", engine, "linked boot chord, release, pairing, USB, faults, recovery, no flash")
