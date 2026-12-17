"""Exercise the linked EC34 Fn + keypad decimal gesture on Cortex-M4.

    python -B test_gesture19.py [path/to/receiver-dev/four]

Feed local position events into the real listener. Inspect the selector
queue and its rejection guards without accessing a bond store, HID device
or actual radio.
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
from test_journal import (Journal, RAM, SP, STOP, REGS, MASK, record, USB,
                          BOLT, UNI, AUTO, UC_HOOK_CODE, UC_ARM_REG_PC,
                          UC_ARM_REG_SP, UC_ARM_REG_LR)

if not __debug__:
    raise RuntimeError("Run without -O")

FN, ENTER, DOT, DELETE, THREE = 1, 28, 33, 14, 27
EVENT = RAM + 0x31000
FORGET = 0x34190000
TICKS = 32768


class Gesture(Journal):
    def __init__(self, app):
        self.ble = app == "ble"
        image = ROOT / app / "build/zephyr/zmk.elf"
        super().__init__(image)
        cfg = image.with_name(".config").read_text("utf8").splitlines()
        assert f"CONFIG_SYS_CLOCK_TICKS_PER_SEC={TICKS}" in cfg
        for name in ("forget19_event", "ec34_ble_can_forget"):
            assert (name in self.sym) == self.ble, (app, name)
        assert not {"ec34_repair_local_four", "recovery_hold", "usb_hold_start"}.intersection(self.sym)
        sub = self.sym["zmk_event_sub_ec34_boot19zmk_position_state_changed"]
        assert struct.unpack("<II", self.cpu.mem_read(sub, 8)) == (
            self.sym["zmk_event_zmk_position_state_changed"], self.sym["zmk_listener_ec34_boot19"])
        assert self.binding(0, FN) == (b"momentary_layer", 1)
        for pos, usage in ((ENTER, 0x70058), (DOT, 0x70063)):
            assert self.binding(0, pos) == (b"key_press", usage)
            assert self.binding(1, pos) == (b"none", 0)
        assert self.binding(1, DELETE) == (b"transparent", 0)
        assert self.binding(1, THREE) == (b"ec34_mode", USB)
        for pos, mode in ((25, UNI), (26, BOLT), (21, 1), (22, 2), (23, 3)):
            assert self.binding(1, pos) == (b"ec34_mode", mode)
        for name in ("sys_clock_tick_get", "sys_clock_tick_get_32", "k_work_reschedule",
                     "k_work_cancel_delayable", "zmk_usb_is_hid_ready", "zmk_keymap_layer_active",
                     "ec34_ble_can_forget", "forget19_event", "z_impl_k_msgq_put",
                     "bootmode_set", "sys_reboot", "bt_unpair", "settings_save_one",
                     "settings_delete", "ec34_choice_save", "ec34_ble_forget_selected",
                     "z_impl_k_sleep", "ec34_refresh_endpoint",
                     "zmk_hid_get_keyboard_report", "zmk_hid_get_consumer_report"):
            if name in self.sym:
                addr = self.sym[name] & ~1
                self.cpu.hook_add(UC_HOOK_CODE, self.hook, name, addr, addr)

    def binding(self, layer, pos):
        addr, arg = struct.unpack("<II", self.cpu.mem_read(
            self.sym["zmk_keymap"] + 12 * (34 * layer + pos), 8))
        return bytes(self.cpu.mem_read(addr, 32)).split(b"\0", 1)[0], arg

    def put(self, name, value):
        self.cpu.mem_write(self.sym[name], struct.pack("<I", value & MASK))

    def read(self, name):
        return struct.unpack("<I", self.cpu.mem_read(self.sym[name], 4))[0]

    def fresh(self, mode=1, usb=True, now=110):
        self.reboot(record(1, mode))
        self.before_flash = bytes(self.flash)
        self.put("current_mode", mode)
        self.put("ready", 1)
        if self.ble:
            self.put("route", 1 if mode == USB else 0 if mode == AUTO else 2)
        self.now, self.usb, self.allowed = now, usb, True
        self.down = self.error = self.observed = 0
        self.messages, self.calls = [], []
        self.drain, self.slept = None, False
        self.expected_event = None

    def hook(self, cpu, addr, size, name):
        a, b, c, d = (cpu.reg_read(r) for r in REGS)
        result = 0
        if name == "forget19_event":
            # Observe the real call including the high bit for position 33.
            assert self.expected_event == (a | (b << 32), c, bool(d))
            self.observed += 1
            return  # execute the original ARM function
        if name.startswith("sys_clock_tick_get"):
            result = (self.now * TICKS + 999) // 1000
            cpu.reg_write(REGS[1], result >> 32)
        elif name == "zmk_usb_is_hid_ready":
            result = int(self.usb)
        elif name == "zmk_keymap_layer_active":
            assert a == 1
            result = int(bool(self.down & (1 << FN)))
        elif name in ("k_work_reschedule", "k_work_cancel_delayable"):
            assert a == self.sym["boot19_work"]
            result = int(name == "k_work_reschedule")
        elif name == "ec34_ble_can_forget":
            self.calls.append(a)
            result = int(self.allowed and a in (1, 2, 3))
        elif name in ("zmk_hid_get_keyboard_report", "zmk_hid_get_consumer_report"):
            assert self.drain
            result = EVENT + (256 if name == "zmk_hid_get_keyboard_report" else 512)
        elif name == "ec34_refresh_endpoint":
            assert self.drain
        elif name == "z_impl_k_sleep":
            assert self.drain and not self.slept and self.read("route") == 3
            self.slept = True
            self.drain()
        elif name == "z_impl_k_msgq_put":
            assert a == self.sym["change_queue"] and c == d == 0
            assert self.read("switching") == 1
            msg, = struct.unpack("<I", cpu.mem_read(b, 4))
            self.messages.append(msg)
            result = self.error
        else:
            raise AssertionError("Unexpected side effect " + name)
        cpu.reg_write(REGS[0], result & MASK)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def invoke(self, name, arg, expected=0):
        for reg, val in zip(REGS, (arg, 0, 0, 0)):
            self.cpu.reg_write(reg, val)
        self.cpu.reg_write(UC_ARM_REG_SP, SP)
        self.cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.cpu.emu_start(self.sym[name] | 1, STOP, count=30000)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == STOP, name
        assert not self.trace and not self.opened and bytes(self.flash) == self.before_flash
        assert self.cpu.reg_read(REGS[0]) == expected & MASK, name

    def key(self, pos, pressed=True, source=255):
        bit = 1 << pos
        changed = source == 255 and pos < 34 and bool(self.down & bit) != pressed
        self.expected_event = (self.down, pos, pressed) if changed else None
        if changed:
            self.down = self.down | bit if pressed else self.down & ~bit
        ev = self.sym["zmk_event_zmk_position_state_changed"]
        self.cpu.mem_write(EVENT, struct.pack("<I4xB3xIB7xQ", ev, source, pos, pressed, self.now))
        seen = self.observed
        self.invoke("boot19_listener", EVENT)
        assert self.observed == seen + int(changed and self.ble)
        self.expected_event = None

    def start(self):
        self.key(FN)
        self.now += 501  # time before the decimal key cannot count
        self.key(DOT)
        assert not self.messages

    def release(self, wait=3000, first=DOT):
        self.now += wait
        assert not self.messages
        self.key(first, False)
        calls = list(self.messages)
        self.now += 130
        self.key(FN if first == DOT else DOT, False)
        assert self.messages == calls  # no retry or delayed second request

    def silent(self, switching=0):
        assert not self.messages, self.messages
        assert self.read("switching") == switching


def protected(j):
    # Long Fn+3 must still select USB, with no second action on release.
    j.fresh(USB if j.ble else UNI)
    button = j.sym["zmk_keymap"] + 12 * (34 + THREE)
    j.key(FN)
    j.key(THREE)
    j.invoke("mode_pressed", button)
    j.now += 8000
    j.key(THREE, False)
    j.silent()
    j.invoke("mode_released", button)
    j.key(FN, False)
    assert j.messages == [USB]

    for mode in ((USB, BOLT, AUTO, UNI, 5, 7) if j.ble else (UNI,)):
        for usb in (False, True):
            j.fresh(mode, usb=usb)
            j.start()
            j.release(3400)
            j.silent()
    for other in (DELETE, THREE, 19, 32, ENTER):
        j.fresh(2 if j.ble else UNI)
        j.key(FN)
        j.key(other)
        j.now += 3050
        j.key(other, False)
        j.key(FN, False)
        j.silent()


def exercise(j):
    for mode in (1, 2, 3):
        for first in (FN, DOT):
            for usb in (False, True):
                for hold in (2999, 3000):
                    j.fresh(mode, usb=usb)
                    j.start()
                    j.release(hold, first)
                    if hold < 3000:
                        j.silent()
                    else:
                        assert j.messages == [FORGET | mode], (mode, first, usb, j.messages)
                        assert j.calls == [mode]  # only the original snapshot is eligible
                        assert j.read("switching") == 1

    for hold in (2999, 3000):
        j.fresh(3, now=(1 << 32) - 950)
        j.start()
        j.now += 1400
        j.key(DOT)  # duplicate down does not reset the timer
        j.key(FN)
        j.release(hold - 1400)
        assert j.messages == ([FORGET | 3] if hold == 3000 else [])

    # Neither a key held before Fn nor an intervening key in this Fn
    # session can turn into a two-key erase when the third key goes up.
    for other in (ENTER, DELETE, 17, 25, 32):
        for order in ((other, FN, DOT), (FN, other, DOT), (FN, DOT, other)):
            j.fresh()
            for pos in order:
                j.key(pos)
                j.now += 120
            j.key(other, False)
            j.release(4200)
            j.silent()
            j.start()
            j.release()
            assert j.messages == [FORGET | 1]
        j.fresh()
        j.key(FN)
        j.key(other)
        j.key(other, False)
        j.key(DOT)
        j.release(3250)
        j.silent()

    # Passing the threshold alone must not commit anything. Even a late
    # Enter turns this into a boot attempt and invalidates erase until
    # a fresh Fn, whether or not a USB cable is present.
    for usb in (True, False):
        for first in (FN, DOT, ENTER):
            j.fresh(usb=usb)
            j.start()
            j.now += 3500
            j.key(ENTER)
            j.now += 100
            j.key(first, False)
            j.now += 4000
            for pos in (FN, DOT, ENTER):
                if pos != first:
                    j.key(pos, False)
            j.silent()
            j.start()
            j.release()
            assert j.messages == [FORGET | 1]

    for first in (FN, DOT):
        j.fresh()
        j.start()
        j.now += 2980
        j.key(first, False)
        j.now += 100
        j.key(first)
        j.release(500)
        j.silent()
    j.fresh()
    j.key(DOT)
    j.key(FN)
    j.release(4100)
    j.silent()
    j.fresh()
    j.key(FN)
    j.key(DOT, source=0)
    j.now += 4000
    j.key(DOT, False, source=0)
    j.key(FN, False)
    j.silent()

    # An ineligible target cannot become armed midway through a hold.
    # ec34_ble_can_forget captures the original target once on press.
    # Re-running it on release would allow another target to replace it.
    j.fresh()
    j.allowed = False
    j.start()
    j.allowed = True
    j.release()
    j.silent()
    assert j.calls == [1]

    for field, value in (("ready", 0), ("switching", 1), ("route", 0), ("route", 1),
                         ("route", 3)):
        for stage in ("press", "release"):
            j.fresh()
            if stage == "release":
                j.start()
            j.put(field, value)
            if stage == "press":
                j.start()
                j.put(field, {"ready":1, "route":2, "switching":0}[field])
            j.release()
            j.silent(int(stage == "release" and field == "switching"))

    for next_mode in (USB, BOLT, UNI, AUTO, 1, 3):
        j.fresh(2)
        j.start()
        j.put("current_mode", next_mode)
        j.release()
        j.silent()

    j.fresh()
    j.error = -16
    j.start()
    j.release()
    assert j.messages == [FORGET | 1] and not j.read("switching")
    j.error = 0
    j.messages.clear()
    j.start()
    j.release()
    assert j.messages == [FORGET | 1] and j.read("switching") == 1


def worker_refusals(j):
    # Force a change after release, either before selection or during the
    # selector's drain. Only the selector may revalidate the latched target.
    # An attempted journal write, unpair, reboot or settings write fails
    # this test immediately in hook().
    def interrupt(reason):
        if reason == "profile":
            j.cpu.mem_write(j.sym["active_profile"], bytes([3]))
        elif reason == "held":
            j.cpu.mem_write(EVENT + 257, bytes([1]))
        elif reason == "mode":
            j.put("current_mode", BOLT)
        else:
            j.put(reason, 1)

    for reason in ("normal_peer", "confirming", "profile", "held", "mode"):
        for when in ("before", "drain"):
            j.fresh(1)
            j.cpu.mem_write(j.sym["active_profile"], bytes([0]))
            j.start()
            j.release()
            assert j.messages == [FORGET | 1] and j.calls == [1]
            j.drain = lambda: interrupt(reason)
            if when == "before":
                interrupt(reason)
            j.invoke("forget19_run", 1, expected=-16)
            assert j.slept == (when == "drain") and j.read("route") == 2


if __name__ == "__main__":
    for engine in ("uni", "ble"):
        g = Gesture(engine)
        protected(g)
        print("PASS", engine, "linked Fn+3 USB only, protected routes, no direct storage")
        if g.ble:
            exercise(g)
            worker_refusals(g)
            print("PASS BLE slots 1-3, 2999/3000 ms, either release, wrap, duplicates,")
            print("     third-key cancellation, new sessions, route and busy guards, failed enqueue")
            print("PASS selector rejects mode, profile, pending key and pairing changes before and after drain")
