"""Run the BLE application's linked status LED event listener and work handler offline."""
from pathlib import Path
import sys

FOUR = Path(__file__).resolve().parents[2] / "receiver-dev/four"
sys.path.insert(0, str(FOUR))
from test_journal import (Journal, SP, STOP, REGS, UC_HOOK_CODE, UC_ARM_REG_LR,
                          UC_ARM_REG_PC, UC_ARM_REG_SP)


class Led(Journal):
    def __init__(self):
        image = FOUR / "ble/build/zephyr/zmk.elf"
        super().__init__(image)
        cfg = set(image.with_name(".config").read_text(encoding="utf8").splitlines())
        assert "CONFIG_SYS_CLOCK_TICKS_PER_SEC=32768" in cfg
        # AAPCS aligns a 64-bit timeout after the work pointer to r2/r3.
        self.tick_reg = REGS[2 if "CONFIG_TIMEOUT_64BIT=y" in cfg else 1]
        for name in ("k_work_schedule", "k_work_cancel_delayable", "ec34_led_raw",
                     "zmk_ble_active_profile_is_connected", "zmk_ble_active_profile_is_open",
                     "zmk_usb_is_hid_ready"):
            addr = self.sym[name] & ~1
            self.cpu.hook_add(UC_HOOK_CODE, self.hook, name, addr, addr)
        self.connected = self.unbound = self.lit = False
        self.pending = None

    def hook(self, cpu, addr, size, name):
        arg, result = cpu.reg_read(REGS[0]), 0
        if name in ("k_work_schedule", "k_work_cancel_delayable"):
            assert arg == self.sym["bt_status_led_work"]
            if name == "k_work_schedule":
                assert self.pending is None
                self.pending = cpu.reg_read(self.tick_reg)
                result = 1
            else:
                self.pending = None
        elif name == "ec34_led_raw":
            self.lit = bool(arg)
        elif name == "zmk_usb_is_hid_ready":
            result = 1  # A cable is present throughout, including forced wireless.
        elif name == "zmk_ble_active_profile_is_connected":
            result = self.connected
        elif name == "zmk_ble_active_profile_is_open":
            result = self.unbound
        else:
            raise AssertionError(name)
        cpu.reg_write(REGS[0], int(result))
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def call(self, name):
        self.cpu.reg_write(UC_ARM_REG_SP, SP)
        self.cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.cpu.reg_write(REGS[0], 0)
        self.cpu.emu_start(self.sym[name] | 1, STOP, count=20000)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == STOP and not self.trace

    def update(self, connected, slot=3, route=2, unbound=False, digits=False):
        self.connected, self.unbound = connected, unbound
        self.cpu.mem_write(self.sym["route"], route.to_bytes(4, "little"))
        self.cpu.mem_write(self.sym["active_profile"], bytes([slot]))
        self.cpu.mem_write(self.sym["waiting"], int(digits).to_bytes(4, "little"))
        self.call("bt_status_led_event_listener")

    def tick(self, lit, next_ms):
        assert self.pending is not None
        self.pending = None
        self.call("bt_status_led_work_handler")
        assert self.lit == lit
        assert self.pending == (None if next_ms is None else (next_ms * 32768 + 999) // 1000)

    def signal(self, ms, slot=3):
        self.update(True, slot)
        assert self.pending == 0
        self.tick(True, ms)
        delay = self.pending
        self.update(True, slot)  # repeated USB/profile event must not restart the light
        assert self.lit and self.pending == delay
        self.tick(False, None)
        self.update(True, slot)
        assert not self.lit and self.pending is None


def test():
    led = Led()
    # Start just after self-test, with a saved Bolt receiver out of range.
    led.cpu.mem_write(led.sym["self_test_done"], bytes([1]))
    led.update(False)
    led.tick(True, 1000)
    led.tick(False, 1000)
    led.signal(5000)
    for _ in range(2):
        led.update(False)
        led.tick(True, 1000)
        led.signal(200)

    led.update(False, slot=0, route=1)
    assert not led.lit and led.pending is None
    led.update(False)
    led.signal(5000)

    # Ordinary Bluetooth and the two pairing patterns retain their timing.
    for slot in range(3):
        led.update(False, slot)
        led.signal(5000, slot)
        led.update(False, slot)
        led.signal(5000, slot)
    led.update(False, unbound=True)
    led.tick(True, 500)
    led.update(False, unbound=True, digits=True)
    led.tick(False, 125)
    led.signal(5000)
    led.update(False)
    led.signal(200)
    print("PASS linked LED: first Bolt link vs rejoin, repeated events, USB, BT1-3 and pairing")


if __name__ == "__main__":
    test()
