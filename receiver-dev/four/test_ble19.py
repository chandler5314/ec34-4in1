"""Unicorn test for the linked ordinary-profile removal routine.

python -B test_ble19.py [receiver-dev/four]. Uses synthetic records only.
Executes the real eligibility, event latch, settings/bond callbacks, target
checks, identity mapping and journal reader. No device or OS Bluetooth APIs.
"""
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
ROOT = (Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else
        HERE if (HERE / "test_journal.py").is_file() else HERE.parent / "v19/receiver-dev/four")
sys.path[:0] = [str(ROOT), str(HERE.parent / "build-env/pydeps"),
                str(HERE.parents[1] / "receiver-dev/bolt/testdeps")]
from test_journal import (Journal, RAM, SP, STOP, REGS, MASK, record, USB,
                          UC_HOOK_CODE, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP)

if not __debug__:
    raise RuntimeError("Assertions must be enabled")

CONN, ADDR, NAME, READER = RAM+0x31000, RAM+0x31200, RAM+0x31400, STOP+0x100
ARM, COMMIT = "ec34_ble_can_forget", "ec34_ble_forget_selected"
PEERS = [bytes((i != 1, i+1, 2, 3, 4, 5, 0xc1)) for i in range(5)]
ROWS = [(b"EC34 PRV1" if i == 3 else b"").ljust(15, b"\0") + p for i, p in enumerate(PEERS)]


def key(peer):
    return b"bt/keys/" + peer[1:][::-1].hex().encode() + str(peer[0]).encode()


class Check(Journal):
    def __init__(self):
        super().__init__(ROOT / "ble/build/zephyr/zmk.elf")
        for name in ("bt_foreach_bond", "settings_load_subtree_direct", "settings_save_one",
                     "bt_le_adv_stop", "bt_conn_lookup_addr_le", "bt_conn_disconnect",
                     "bt_conn_get_info", "bt_conn_unref", "bt_unpair", "z_impl_k_sleep",
                     "reader", "bt_le_adv_start"):
            addr = READER if name == "reader" else self.sym[name] & ~1
            self.cpu.hook_add(UC_HOOK_CODE, self.hook, name, addr, addr)

    def put(self, name, value):
        self.cpu.mem_write(self.sym[name], struct.pack("<I", value))

    def setup(self, mode=2, link=0, fail="", saved=USB):
        self.reboot(record(1, saved))
        self.mode, self.link, self.fail = mode, link, fail
        self.peer = PEERS[mode-1]
        self.row = ROWS[mode-1]
        self.profile = b"ble/profiles/" + str(mode-1).encode()
        self.bonds = [PEERS[i] for i in (0, 1, 2, 4)]
        self.stored = True
        self.cpu.mem_write(self.sym["active_profile"], bytes([mode-1]))
        self.cpu.mem_write(self.sym["profiles"], b"".join(ROWS))
        self.cpu.mem_write(self.sym["p18_owner"], b"\x18")
        self.put("p18_ready", 1)
        self.put("route", 2)
        self.steps = []
        self.refs = 0

    def run(self, addr, *args, child=False):
        cpu = self.cpu
        ctx = cpu.context_save()
        sp = SP - (0x3000 if child else 0)
        for reg, val in zip(REGS, args):
            cpu.reg_write(reg, val)
        if len(args) == 5:
            cpu.mem_write(sp, struct.pack("<I", args[4]))
        cpu.reg_write(UC_ARM_REG_SP, sp)
        cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
        cpu.reg_write(UC_ARM_REG_PC, (self.sym[addr] if isinstance(addr, str) else addr) | 1)
        while True:
            self.pending = None
            cpu.emu_start(cpu.reg_read(UC_ARM_REG_PC) | 1, STOP, count=400000)
            if self.pending is None:
                assert cpu.reg_read(UC_ARM_REG_PC) == STOP
                break
            kind, cb, arg = self.pending
            assert not child
            if kind == "bonds":
                for peer in self.bonds:
                    cpu.mem_write(ADDR, peer)
                    self.run(cb, ADDR, arg, child=True)
            elif self.fail != "empty":
                names = [self.profile, key(PEERS[3])+b"/1", b"bt/irk", b"bt/id"]
                if self.stored:
                    names.append(key(self.peer))
                if self.fail == "alias":
                    names.append(key(self.peer)+b"/1")
                for name in names:
                    self.name = name
                    cpu.mem_write(NAME, name + b"\0")
                    self.run(cb, NAME, 22 if name == self.profile else 32, READER|1, 0, arg, child=True)
        result = cpu.reg_read(REGS[0])
        cpu.context_restore(ctx)
        return result

    def hook(self, cpu, addr, size, name):
        a, b, c, _ = [cpu.reg_read(reg) for reg in REGS]
        result = 0
        if name in ("bt_foreach_bond", "settings_load_subtree_direct"):
            assert a == 0  # ID0 only, or a metadata pass with no prefix
            if name == "bt_foreach_bond":
                self.pending = ("bonds", b, c)
            else:
                self.steps.append("scan")
                self.pending = ("rows", b, c)
            cpu.emu_stop()
        elif name == "reader":
            assert self.name == self.profile and c == 22
            cpu.mem_write(b, self.row)
            result = 22
        elif name == "bt_le_adv_stop":
            self.steps.append("stop")
            result = -5 if self.fail == "stop" else 0
        elif name == "bt_conn_lookup_addr_le":
            assert a == 0 and cpu.mem_read(b, 7) == self.peer
            if self.link:
                result = CONN
                self.refs += 1
        elif name == "bt_conn_get_info":
            assert a == CONN and self.refs == 1
            cpu.mem_write(ADDR, PEERS[3] if self.fail == "peer" else self.peer)
            cpu.mem_write(b, struct.pack("<BBBx4xI16xB", 1, 1, self.fail == "id", ADDR, self.link))
        elif name == "bt_conn_unref":
            assert a == CONN
            self.refs -= 1
        elif name == "bt_conn_disconnect":
            assert a == CONN and self.link == 2 and b == 0x13
            self.steps.append("disconnect")
            result = -5 if self.fail == "disconnect" else 0
            self.link = 3
        elif name == "z_impl_k_sleep":
            assert self.refs == 0
            if self.fail != "timeout":
                self.link = 0
            if self.fail == "race":
                cpu.mem_write(self.sym["active_profile"], b"\x03")
            if self.fail == "mutate":
                cpu.mem_write(self.sym["profiles"]+22, ROWS[4])
        elif name == "bt_unpair":
            assert not self.refs and not self.link and "stop" in self.steps
            assert a == 0 and cpu.mem_read(b, 7) == self.peer and self.peer in PEERS[:3]
            self.steps.append("unpair")
            if self.fail == "unpair":
                result = -5
            elif self.fail != "ram":
                self.bonds.remove(self.peer)
                self.stored = self.fail == "nvs"
        elif name == "settings_save_one":
            assert cpu.mem_read(a, len(self.profile)+1) == self.profile + b"\0"
            assert c == 22 and cpu.mem_read(b, c) == bytes(22) and not self.stored
            self.steps.append("blank")
            if self.fail == "save":
                result = -5
            elif self.fail != "drop":
                self.row = bytes(22)
        else:
            raise AssertionError(name)
        cpu.reg_write(REGS[0], result & MASK)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def arm(self):
        assert self.run(ARM, self.mode) == 1 and not self.steps

    def commit(self, mode=None):
        self.put("route", 3)
        snapshot = bytes(self.cpu.mem_read(self.sym["profiles"], 110))
        result = self.run(COMMIT, self.mode if mode is None else mode)
        assert not self.trace and not self.refs
        assert self.cpu.mem_read(self.sym["p18_owner"], 1) == b"\x18"
        assert self.cpu.mem_read(self.sym["p18_ready"], 4) == bytes([1, 0, 0, 0])
        if not result:
            start = 22*(self.mode-1)
            snapshot = snapshot[:start] + bytes(22) + snapshot[start+22:]
        if self.fail != "mutate":
            assert self.cpu.mem_read(self.sym["profiles"], 110) == snapshot
        assert self.run(COMMIT, self.mode) != 0  # One-shot even on failure
        return result


if __name__ == "__main__":
    b = Check()
    for mode in (1, 2, 3):
        for state in (0, 2, 3):
            b.setup(mode, state)
            b.arm()
            assert not b.commit()
            assert b.steps.count("unpair") == b.steps.count("blank") == 1
            assert b.steps.count("disconnect") == int(state == 2)
            assert b.run("update_advertising") == 0
    print("PASS ordinary 1-3 offline, online, disconnecting, other profiles and identity intact")
    for mode in (0, 4, 5, 6, 8, 257):
        b.setup()
        assert not b.run(ARM, mode) and not b.steps and b.commit()
    for field in ("normal_peer", "confirming", "waiting", "submitted", "pilot_limited", "route"):
        b.setup()
        b.put(field, 1)
        assert not b.run(ARM, 2) and not b.steps
    for peer in (bytes(7), bytes([255])*7, b"\1"+bytes(6), b"\1"+bytes([7])*6, PEERS[3], PEERS[4]):
        b.setup()
        b.cpu.mem_write(b.sym["profiles"]+22+15, peer)
        assert not b.run(ARM, 2)
    b.setup()
    b.arm()
    assert b.run(COMMIT, 2) and not b.steps
    b.setup(saved=2)
    b.arm()
    assert b.commit() and not b.steps
    b.setup()
    b.arm()
    assert b.commit(4) and not b.steps
    b.setup()
    b.arm()
    b.put("normal_peer", 1)
    assert b.commit() and not b.steps
    print("PASS wrong route, missing USB journal, pairing, duplicate, wildcard and non-ordinary guards")
    for fault in ("empty", "alias", "stop", "peer", "id", "timeout", "disconnect", "race",
                  "mutate", "unpair", "ram", "nvs", "save", "drop"):
        b.setup(link=2, fail=fault)
        b.arm()
        assert b.commit() != 0, fault
        assert ("unpair" in b.steps) == (fault in ("unpair", "ram", "nvs", "save", "drop"))
        assert ("blank" in b.steps) == (fault in ("save", "drop"))
    print("PASS stale target, disconnect timeout, NVS errors, write verification and one-shot handling")
