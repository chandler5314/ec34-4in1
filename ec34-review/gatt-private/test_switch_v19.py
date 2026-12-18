"""Offline Cortex-M4 integration test of the linked EC34 mode-switch paths.

Run python -B test_switch_v19.py after building both images. The linked Fn bindings,
release handler, mode worker and journal routines run in Unicorn. No physical
devices, HID traffic, Bluetooth, system reset or actual flash are involved.
"""
import struct
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "receiver-dev/four"))

from test_journal import (Journal, ROOT, SP, RAM, STOP, REGS, ERASED, MASK,
                          USB, BOLT, UNI, AUTO, EIO, EINVAL, record,
                          UC_HOOK_CODE, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP)

CLIENT_SP = SP - 0x3000
KEYS, MEDIA, INVALID = RAM + 0x31000, RAM + 0x31100, RAM + 0x31200
SHOW, BATTERY = 19, 20
FN = {BATTERY: 17, AUTO: 18, 1: 21, 2: 22, 3: 23, UNI: 25, BOLT: 26, USB: 27, SHOW: 32}
EBUSY, TIMEOUT = -16, -116
TICKS = 32768
FOREVER = (1 << 64) - 1


class Switch(Journal):
    def __init__(self, engine):
        self.ble = engine == "ble"
        super().__init__(ROOT / engine / "build/zephyr/zmk.elf")
        mocks = ["ec34_show_mode", "ec34_show_battery", "z_impl_k_sleep", "z_impl_k_msgq_put", "z_impl_k_msgq_get",
                 "sys_reboot", "zmk_usb_is_hid_ready", "shell_fprintf_normal"]
        if self.ble:
            mocks += ["sys_clock_tick_get", "bt_le_adv_start", "bt_le_adv_stop", "ec34_health22_poll",
                      "zmk_hid_get_keyboard_report", "zmk_hid_get_consumer_report",
                      "zmk_ble_prof_select", "zmk_ble_active_profile_index",
                      "ec34_refresh_endpoint", "ec34_pairing_busy", "zmk_endpoint_get_selected"]
        else:
            mocks += ["ec34_uni_keys_up", "ec34_uni_pause", "ec34_uni_resume", "ec34_uni_online"]
        for name in mocks:
            addr = self.sym[name] & ~1
            self.cpu.hook_add(UC_HOOK_CODE, self.mock, name, addr, addr)
        self.bindings = {}
        for position in range(34):
            binding = self.sym["zmk_keymap"] + 12 * (34 + position)
            label, mode, _ = struct.unpack("<III", self.cpu.mem_read(binding, 12))
            if bytes(self.cpu.mem_read(label, 10)) == b"ec34_mode\x00":
                assert mode not in self.bindings and position == FN[mode]
                self.bindings[mode] = binding
        assert self.bindings.keys() == FN.keys()

        # Inspect both layers in the ELF, not just the keymap source.
        # Keypad Enter and keypad decimal must be normal keys without Fn.
        def read_key(layer, position):
            addr = self.sym["zmk_keymap"] + 12 * (34 * layer + position)
            ptr, p1, p2 = struct.unpack("<III", self.cpu.mem_read(addr, 12))
            name = bytes(self.cpu.mem_read(ptr, 32)).split(b"\0", 1)[0]
            assert not p2, (engine, layer, position, p2)
            return name, p1

        assert read_key(0, 1) == (b"momentary_layer", 1)
        for pos, code in {14:0x4c, 17:0x5f, 18:0x60, 19:0x61,
                          21:0x5c, 22:0x5d, 23:0x5e, 24:0x52,
                          25:0x59, 26:0x5a, 27:0x5b, 28:0x58,
                          29:0x50, 30:0x51, 31:0x4f, 32:0x62, 33:0x63}.items():
            assert read_key(0, pos) == (b"key_press", 0x70000 + code), (engine, pos)
        fn = [(b"transparent", 0)] * 34
        for mode, pos in FN.items():
            fn[pos] = (b"ec34_mode", mode)
        fn[19] = (b"none", 0) if self.ble else (b"receiver", 1)
        fn[28] = fn[33] = (b"none", 0)
        fn[24] = (b"key_press", 0xc00e9)  # Fn+Up, while plain Up stays 0x70052
        fn[29:32] = [(b"key_press", u) for u in (0xc00e2, 0xc00ea, 0xc00e9)]
        for pos, expected in enumerate(fn):
            actual = read_key(1, pos)
            assert actual == expected, (engine, pos, actual, expected)
        assert not {"recovery_hold", "usb_hold_start", "ec34_repair_local_four"}.intersection(self.sym)


    def read(self, name):
        return int.from_bytes(self.cpu.mem_read(self.sym[name], 4), "little", signed=True)

    def start(self, contents=b"", slot=0, delayed=False):
        self.reboot(contents)
        self.slot = slot
        # Begin close to a low-word wrap to exercise the actual 64-bit
        # sys_timepoint_calc/timeout routines in the linked Zephyr kernel.
        self.now = (1 << 32) - 4 * TICKS
        self.sleeping, self.wake_at = False, None
        self.radio = []
        self.start_error = self.stop_error = 0
        self.queued = self.target = None
        self.queue_error = self.busy = self.busy_during_drain = False
        self.usb = self.held = self.parked = self.reset = False
        self.select_error = self.park_error = 0
        self.shown = []
        self.health_checks = 0
        self.status_count = 0
        self.events = []
        self.delayed = delayed
        self.fallback_waits = 0
        if self.ble and not delayed:
            self.client("ec34_ble_settings_loaded")
            assert self.read("ble_loaded") == 1
        assert not self.read("ready")
        self.client("mode_released", self.bindings[USB])
        assert self.queued is None and not self.read("switching")
        self.cpu.reg_write(UC_ARM_REG_SP, SP)
        self.cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.cpu.reg_write(UC_ARM_REG_PC, self.sym["mode_worker"] | 1)
        self.resume()
        assert self.read("ready") == 1 and not self.trace and not self.reset

    def resume(self):
        """Run until the worker blocks on its queue, or requests a warm reset."""
        assert not self.reset
        self.blocked = False
        self.cpu.emu_start(self.cpu.reg_read(UC_ARM_REG_PC) | 1, STOP, count=400000)
        assert self.blocked != self.reset, (self.events, self.trace, hex(self.cpu.reg_read(UC_ARM_REG_PC)))
        assert not self.opened and self.queued is None
        if self.blocked:
            assert self.read("switching") == 0

    def advance(self, ticks):
        """Advance a blocked worker, expiring only the pending relative wait."""
        assert ticks >= 0 and self.sleeping and self.queued is None
        before = bytes(self.flash), list(self.trace)
        self.now += ticks
        if self.wake_at is not None and self.now >= self.wake_at:
            self.resume()
        assert (bytes(self.flash), self.trace) == before

    def client(self, name, arg=0):
        """Run the input handler on another stack without losing the sleeping worker."""
        context = self.cpu.context_save()
        try:
            for reg, value in zip(REGS, (arg, 0, 0, 0)):
                self.cpu.reg_write(reg, value)
            self.cpu.reg_write(UC_ARM_REG_SP, CLIENT_SP)
            self.cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
            self.cpu.emu_start(self.sym[name] | 1, STOP, count=150000)
            assert self.cpu.reg_read(UC_ARM_REG_PC) == STOP, name
            return self.cpu.reg_read(REGS[0])
        finally:
            self.cpu.context_restore(context)

    def select(self, mode, expected=0, fault=None, reset=False):
        self.events, self.trace = [], []
        self.fault = fault
        self.target = mode
        before = bytes(self.flash)
        self.client("mode_pressed", self.bindings[mode])
        assert self.queued is None and not self.read("switching")
        self.client("mode_released", self.bindings[mode])
        assert self.queued == mode and self.read("switching") == 1
        # A second release while a change is pending cannot replace the request.
        self.client("mode_released", self.bindings[USB if mode != USB else BOLT])
        assert self.queued == mode and not self.trace and self.flash == before
        self.resume()
        assert self.reset == reset, (mode, self.events, self.trace, self.read("last_rc"))
        if reset:
            assert self.events[-1] == "reset" and self.trace[-1] == "close"
            assert self.events.index("commit") < self.events.index("reset")
        else:
            assert self.read("last_rc") == expected, (mode, self.read("last_rc"), self.events)
        if expected:
            assert self.flash == before
        else:
            assert self.client("ec34_selected") == mode
            if not reset:
                assert self.read("current_mode") == mode

    def flash_call(self, cpu, addr, size, name):
        assert self.target is not None and self.read("switching") == 1
        if self.ble and self.target == UNI:
            assert self.read("route") == 3 and "drain" in self.events
        if not self.ble:
            assert self.parked and self.events[0] == "park"
        super().flash_call(cpu, addr, size, name)
        if name == "flash_area_write" and self.fault is None:
            self.events.append("commit")

    def mock(self, cpu, addr, size, name):
        a, b, c, d = (cpu.reg_read(reg) for reg in REGS)
        result = 0
        if name == "ec34_show_mode":
            self.shown.append(self.read("current_mode"))
        elif name == "ec34_show_battery":
            self.shown.append(BATTERY)
        elif name == "ec34_health22_poll":
            assert self.read("current_mode")==BOLT and self.read("route")==2 and self.slot==3
            assert not self.read("switching") and not self.read("pilot_limited")
            self.health_checks += 1
        elif name == "sys_clock_tick_get":
            result = self.now
            cpu.reg_write(REGS[1], self.now >> 32)
        elif name == "bt_le_adv_stop":
            self.radio.append("stop")
            result = self.stop_error
        elif name == "bt_le_adv_start":
            assert self.slot == 3 and not self.read("pilot_limited")
            # The real expiry path must restart an open fourth slot on ID 1
            # without BT_LE_ADV_OPT_USE_IDENTITY, even after a failed start.
            local, options = struct.unpack("<B3xI", cpu.mem_read(a, 8))
            assert local == 1 and not (options & 4) and self.read("p18_ready") == 1
            self.radio.append("start")
            result = self.start_error
        elif name == "z_impl_k_sleep":
            if self.delayed and self.read("last_rc") == TIMEOUT:
                assert self.read("route") == 1 and self.read("current_mode") == USB
                assert not self.read("ready") and not self.trace
                self.fallback_waits += 1
                if self.fallback_waits == 1:
                    # Delayed BLE initialization finishes while a key is still down.
                    cpu.mem_write(self.sym["ble_loaded"], struct.pack("<I", 1))
                    cpu.mem_write(KEYS + 1, b"\x01")
                else:
                    assert self.fallback_waits == 2
                    cpu.mem_write(KEYS + 1, b"\x00")
            if self.ble and self.target == UNI and a >= TICKS:
                assert a >= (TICKS * 1200 + 999) // 1000
                assert self.read("route") == 3 and not self.trace
                self.events.append("drain")
                self.busy |= self.busy_during_drain
        elif name == "z_impl_k_msgq_put":
            assert a == self.sym["change_queue"] and not c and not d
            assert self.queued is None and self.read("switching") == 1
            if self.queue_error:
                result = EBUSY
            else:
                self.queued, = struct.unpack("<I", cpu.mem_read(b, 4))
        elif name == "z_impl_k_msgq_get":
            assert a == self.sym["change_queue"]
            wait = c | (d << 32)
            assert self.ble or wait == FOREVER
            if not self.sleeping:
                self.wake_at = None if wait == FOREVER else self.now + wait
            self.sleeping = False
            if self.queued is not None:
                cpu.mem_write(b, struct.pack("<I", self.queued))
                self.queued = None
            elif self.wake_at is not None and self.now >= self.wake_at:
                result = -11  # -EAGAIN, queue wait timed out
            else:
                self.sleeping = True
                self.blocked = True
                cpu.emu_stop()
                return
        elif name == "sys_reboot":
            assert a == 0 and not self.opened and (self.target == UNI) == self.ble
            self.events.append("reset")
            self.reset = True
            cpu.emu_stop()
            return
        elif name == "zmk_hid_get_keyboard_report":
            result = KEYS
        elif name == "zmk_hid_get_consumer_report":
            result = MEDIA
        elif name == "zmk_ble_active_profile_index":
            result = self.slot
        elif name == "zmk_ble_prof_select":
            assert self.read("route") == 3 and 0 <= a <= 3
            assert self.read("ble_loaded") == 1
            result = self.select_error
            if not result:
                self.slot = a
                # A successful profile selection also prepares an already
                # provisioned ID 1 for an open or private fourth slot. The
                # actual creation and ownership guards run in ble/test_arm.py.
                if a == 3:
                    row = bytes(cpu.mem_read(self.sym["profiles"] + 3 * 22, 22))
                    if row[15:] == bytes(7) or row.startswith(b"EC34 PRV1\0"):
                        cpu.mem_write(self.sym["p18_owner"], b"\x18")
                        cpu.mem_write(self.sym["p18_ready"], struct.pack("<I", 1))
                # Preserve the profile and open-advertiser state for the
                # real ec34_bolt_expire() and update_advertising() routines.
                cpu.mem_write(self.sym["active_profile"], bytes([a]))
                cpu.mem_write(self.sym["advertising_status"], bytes([2 if a == 3 else 0]))
        elif name == "ec34_refresh_endpoint":
            self.events.append(("route", self.read("route")))
        elif name == "ec34_pairing_busy":
            result = int(self.busy)
        elif name == "ec34_uni_keys_up":
            result = int(not self.held)
        elif name == "ec34_uni_pause":
            self.events.append("park")
            self.parked = True
            result = self.park_error
        elif name == "ec34_uni_resume":
            assert self.parked
            self.events.append("resume")
            self.parked = False
        elif name == "ec34_uni_online":
            result = int(not self.parked)
        elif name == "zmk_usb_is_hid_ready":
            result = int(self.usb)
        elif name == "zmk_endpoint_get_selected":
            assert RAM <= a <= RAM + 0x40000 - 8
            cpu.mem_write(a, struct.pack("<II", 1 if self.usb else 2, self.slot))
        elif name == "shell_fprintf_normal":
            self.status_count += 1
        else:
            raise AssertionError(name)
        cpu.reg_write(REGS[0], result & MASK)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))



def test_fn0(j):
    # Exercise real handlers with the real linked binding. Only intercept
    # the call to the LED implementation; no GPIO or radio access here.
    def state():
        return (bytes(j.flash), list(j.trace), j.queued, j.parked, j.reset,
                j.slot, j.read("current_mode"), j.read("last_rc"),
                j.read("route") if j.ble else None, j.read("ready"), j.read("switching"),
                list(j.events), list(j.radio), j.wake_at, j.sleeping,
                j.read("pilot_limited") if j.ble else None)

    def query(mode, ticks):
        before, old_calls = state(), list(j.shown)
        j.client("mode_pressed", j.bindings[SHOW])
        assert j.shown == old_calls and state() == before
        j.advance(ticks)
        assert j.shown == old_calls and state() == before
        j.client("mode_released", j.bindings[SHOW])
        assert j.shown == old_calls + [mode]
        assert state() == before and j.client("ec34_selected") == mode
        j.client("mode_pressed", j.bindings[BATTERY])
        assert j.shown == old_calls + [mode] and state() == before
        j.client("mode_released", j.bindings[BATTERY])
        assert j.shown == old_calls + [mode, BATTERY]
        assert state() == before and j.client("ec34_selected") == mode
        assert j.client("ec34_mode_pulses", mode) == {UNI:1, BOLT:2, USB:3, 1:4, 2:5, 3:6, AUTO:8}[mode]

    for mode in ((USB, 1, 2, 3, BOLT, AUTO) if j.ble else (UNI,)):
        j.start(record(1, mode))
        assert j.read("current_mode") == mode and not j.shown
        j.usb = False
        query(mode, 1)
        j.usb = True
        query(mode, 8 * TICKS)  # Former maintenance hold is read-only too.

    if j.ble:
        j.start(record(1, USB))
        j.select(BOLT)
        assert j.read("pilot_limited") == 1 and j.wake_at is not None
        query(BOLT, 4 * TICKS)  # Do not renew or disarm the discovery window.


def test_idle_and_rejections(j):
    mode = AUTO if j.ble else UNI
    j.start(b"" if j.ble else record(1, UNI))
    before = bytes(j.flash)
    assert j.read("current_mode") == mode
    for usb in (True, False):
        j.usb = usb
        j.busy = usb
        assert j.client("mode_status", RAM + 0x32000) == 0
        j.resume()
    assert j.status_count == 2 and not j.trace and j.flash == before
    j.cpu.mem_write(INVALID, struct.pack("<III", 0, 5, 0))
    j.client("mode_released", INVALID)
    assert j.queued is None and not j.read("switching")
    j.queue_error = True
    j.client("mode_released", j.bindings[BOLT])
    assert j.queued is None and not j.read("switching")
    j.queue_error = False
    j.select(mode)
    assert not j.trace and not j.parked and j.flash == before
    if j.ble:
        # Mark just one field as nonempty. No HID report is ever emitted.
        for address in (KEYS + 1, KEYS + 3, MEDIA + 1):
            j.cpu.mem_write(address, b"\x01")
            j.select(UNI, EINVAL)
            assert not j.trace
            j.cpu.mem_write(address, b"\x00")
        j.busy = True
        j.select(UNI, EBUSY)
        assert not j.trace
        j.busy, j.busy_during_drain = False, True
        j.select(UNI, EBUSY)
        assert not j.trace and j.read("route") == 0 and "drain" in j.events
    else:
        j.held = True
        j.select(BOLT, EINVAL)
        assert not j.trace and not j.events
    assert j.flash == before


def test_local_and_rollback(ble):
    ble.start(record(1, BOLT), slot=1, delayed=True)
    assert ble.fallback_waits == 2 and ble.slot == 3 and ble.read("last_rc") == 0
    assert ble.events == [("route", 1), ("route", 3), ("route", 2)]
    assert ble.read("current_mode") == BOLT and not ble.trace
    ble.start(slot=1)
    for mode, route, slot in ((USB, 1, 1), (3, 2, 2), (BOLT, 2, 3), (AUTO, 0, 2)):
        ble.select(mode)
        assert ble.read("route") == route and ble.slot == slot
        ble.select(mode)
        assert not ble.trace
    ble.select_error = EBUSY
    ble.select(BOLT, EBUSY)
    assert not ble.trace and ble.slot == 2 and ble.read("route") == 0
    for mode, route in ((AUTO, 0), (USB, 1), (2, 2)):
        ble.start(record(1, mode), slot=1)
        ble.select(3, EIO, fault="write")
        assert ble.slot == 1 and ble.read("current_mode") == mode and ble.read("route") == route
        ble.select(UNI, EIO, fault="drop")
        assert ble.read("route") == route and ble.read("current_mode") == mode
        ble.select(BOLT)
        assert ble.slot == 3


def test_limited_window(ble):
    window = 120 * TICKS
    ble.start(record(1, USB))
    ble.select_error = -1  # -EPERM, simulated preflight refusal
    ble.select(BOLT, -1)
    assert not ble.read("p18_ready") and not ble.read("pilot_limited")
    assert ble.wake_at is None and ble.read("current_mode") == USB
    assert not ble.radio and not ble.trace

    ble.start(record(1, BOLT))
    assert ble.slot == 3 and not ble.read("pilot_limited") and ble.wake_at is None
    assert ble.read("p18_ready") == 1 and ble.client("ec34_local_id", 3) == 1
    ble.advance(window + 1)
    assert not ble.radio
    ble.select(BOLT)
    assert ble.read("pilot_limited") and ble.wake_at == ble.now + window
    ble.advance(90 * TICKS)
    ble.select(BOLT)
    refreshed = ble.now + window
    assert ble.wake_at == refreshed and not ble.trace
    ble.advance(60 * TICKS)  # The original deadline has passed.
    assert not ble.radio and ble.read("pilot_limited")
    ble.busy = True
    ble.select(BOLT, EBUSY)
    ble.busy = False
    assert ble.wake_at == refreshed and ble.read("pilot_limited")
    ble.advance(60 * TICKS - 1)
    assert not ble.radio and ble.read("pilot_limited")
    ble.advance(1)
    assert ble.radio == ["stop", "start"] and ble.wake_at is None
    assert not ble.read("pilot_limited") and not ble.read("adv_err")
    assert ble.slot == 3 and ble.read("current_mode") == BOLT and ble.read("route") == 2

    ble.start()
    ble.select(BOLT, EIO, fault="write")
    assert not ble.read("pilot_limited") and ble.wake_at is None
    ble.select(BOLT)
    deadline = ble.wake_at
    ble.advance(7 * TICKS)
    ble.select(2, EIO, fault="write")
    assert ble.slot == 3 and ble.wake_at == deadline and ble.read("pilot_limited")
    ble.select(2)
    assert ble.slot == 1 and ble.wake_at is None and not ble.read("pilot_limited")
    ble.advance(2 * window)
    assert not ble.radio
    # An occupied profile never requests the limited window. Selection
    # policy itself is covered by ble/test_arm.py, not this profile stub.
    ble.cpu.mem_write(ble.sym["profiles"] + 3 * 22, b"EC34 FD72".ljust(15, b"\0")
                      + bytes([1, 1, 2, 3, 4, 5, 0xc4]))
    ble.select(BOLT)
    assert ble.wake_at == ble.now + TICKS and not ble.read("pilot_limited")
    assert ble.client("ec34_local_id", 3) == 0  # Legacy bond still uses ID 0.
    ble.advance(TICKS-1)
    assert not ble.health_checks
    ble.advance(1)
    assert ble.health_checks==1
    ble.advance(window)
    assert not ble.radio and ble.health_checks==2
    ble.select(USB)
    assert ble.wake_at is None
    ble.advance(3*TICKS)
    assert ble.health_checks==2
    ble.cpu.mem_write(ble.sym["profiles"] + 3 * 22, b"EC34 PRV1".ljust(15, b"\0"))
    ble.select(BOLT)
    assert ble.client("ec34_local_id", 3) == 1 and ble.read("p18_ready") == 1
    # Same saved address, now on the private identity. Observe only this mode.
    assert ble.wake_at == ble.now + TICKS and not ble.read("pilot_limited") and not ble.radio
    ble.advance(TICKS)
    assert ble.health_checks==3 and not ble.radio
    ble.select(USB)
    assert ble.wake_at is None
    ble.advance(5*TICKS)
    assert ble.health_checks==3 and not ble.radio

    ble.start()
    ble.select(BOLT)
    ble.stop_error = EIO
    ble.advance(window)
    assert ble.radio == ["stop"] and ble.read("adv_err") == EIO
    assert ble.read("pilot_limited") and ble.wake_at == ble.now + TICKS
    ble.stop_error, ble.start_error = 0, -12
    ble.advance(TICKS - 1)
    assert ble.radio == ["stop"]
    ble.advance(1)
    assert ble.radio == ["stop", "stop", "start"] and ble.read("adv_err") == -12
    assert not ble.read("pilot_limited") and ble.wake_at == ble.now + TICKS
    ble.start_error = 0
    ble.advance(TICKS)
    assert ble.radio == ["stop", "stop", "start", "start"]
    assert ble.wake_at is None and not ble.read("adv_err") and ble.slot == 3
    ble.radio.clear()
    ble.select(BOLT)
    ble.stop_error = EIO
    ble.advance(window)
    ble.select(USB)
    assert ble.wake_at is None and not ble.read("pilot_limited")
    ble.advance(2 * TICKS)
    assert ble.radio == ["stop"] and ble.read("current_mode") == USB


def test_uni_recovery(uni):
    uni.start(record(1, UNI))
    uni.park_error = TIMEOUT
    uni.select(USB, TIMEOUT)
    assert not uni.trace and uni.events == ["park", "resume"] and not uni.parked
    uni.park_error = 0
    for fault in ("open", "write", "drop"):
        uni.select(BOLT, EIO, fault=fault)
        assert not uni.parked and uni.events == ["park", "resume"]
        assert uni.read("current_mode") == UNI
    uni.select(USB, reset=True)
    assert uni.events == ["park", "commit", "reset"]


def test_round_trips(ble, uni):
    # Transfer only the journal between two fresh virtual CPUs. No RAM survives.
    ble.start(ERASED)
    for n, target in enumerate((USB, 1, 2, 3, BOLT, AUTO)):
        ble.select(UNI, reset=True)
        assert "drain" in ble.events and ble.read("route") == 3
        uni.start(bytes(ble.flash))
        assert uni.read("current_mode") == UNI and uni.read("last_rc") == 0
        uni.select(UNI)
        assert not uni.trace and not uni.events
        uni.select(target, reset=True)
        assert uni.events == ["park", "commit", "reset"]
        offset = n * 32
        assert uni.flash[offset:offset+32] == record(2*n+1, UNI) + record(2*n+2, target)
        ble.start(bytes(uni.flash))
        assert ble.read("current_mode") == target and ble.read("last_rc") == 0
        assert ble.read("route") == (0 if target == AUTO else 1 if target == USB else 2)
        if 1 <= target <= BOLT:
            assert ble.slot == target - 1


if __name__ == "__main__":
    ble, uni = Switch("ble"), Switch("uni")
    for firmware in (ble, uni):
        test_idle_and_rejections(firmware)
        test_fn0(firmware)
    print("PASS: physical Fn+0/7 release only, no route/flash/pairing changes, retained media keys")
    print("PASS: linked Fn bindings, read-only status, idle, held keys and queue guards")
    test_local_and_rollback(ble)
    print("PASS: delayed BLE / USB fallback, profile changes, slot conflicts and flash rollback")
    test_limited_window(ble)
    print("PASS: 120 s discovery, refresh, expiry, slot guards, failed requests and 1 s retries")
    test_uni_recovery(uni)
    print("PASS: Unifying park, failed save, resume and successful retry")
    test_round_trips(ble, uni)
    print("PASS: 6 round trips via simulated warm reset, no hardware or radio")
