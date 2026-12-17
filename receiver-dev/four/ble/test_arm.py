"""Run the actual linked Thumb routines in isolated CPU/RAM with a stubbed controller.
No USB, RF, flash or hardware access. No paired-device data or logs are consumed.
"""
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parents[1] / "bolt/testdeps"), str(ROOT / "testdeps"),
                str(ROOT.parents[2] / "ec34-review/build-env/pydeps")]
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_R0,
                              UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_CPU_ARM_CORTEX_M4)

if not __debug__:
    raise RuntimeError("Assertions must be enabled")
regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
STOP = 0xff000
SP = 0x2003ff00
CONN = 0x20030000
OTHER = CONN + 0x100
DST = CONN + 0x200
FEAT = CONN + 0x300
KEY = CONN + 0x400
BYTE = CONN + 0x500
cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
cpu.mem_map(0, 0x100000)
cpu.mem_map(0x20000000, 0x40000)
with (ROOT / "build/zephyr/zmk.elf").open("rb") as stream:
    elf = ELFFile(stream)
    symbols = {s.name: s["st_value"] for s in elf.get_section_by_name(".symtab").iter_symbols()}
    assert min(seg["p_vaddr"] for seg in elf.iter_segments() if seg["p_type"] == "PT_LOAD"
               and seg["p_filesz"] and seg["p_vaddr"] < 0x100000) == 0x28000
    for seg in elf.iter_segments():
        if seg["p_type"] == "PT_LOAD" and seg["p_filesz"]:
            cpu.mem_write(seg["p_vaddr"], seg.data())

data = {"refs": 0, "submissions": 0, "cancel": 0, "notices": [], "level": 4, "saved": [],
        "drop": 0, "override": 0, "wired": 1, "overlay": 0, "notify": [], "requests": [],
        "pending": None}


def bt_call(uc, addr, size, name):
    a, b = (uc.reg_read(r) for r in regs[:2])
    result = 0
    if name == "bt_conn_index":
        result = int(a == OTHER)
    elif name == "bt_conn_get_info":
        # Zephyr uses -fshort-enums here. LE type 1, peripheral role 1.
        uc.mem_write(b, b"\x01\x01\x00\x00")
    elif name == "bt_conn_auth_cb_overlay":
        assert b == symbols["bolt_auth"]
        data["overlay"] += 1
    elif name == "z_impl_k_msgq_put":
        if data.get("integration"):
            length = 8 if a == symbols["zmk_hog_keyboard_msgq"] else 12
            packet = bytes(uc.mem_read(b, length + 1))
            assert not any(packet[:-1]) and packet[-1] == data["previous_slot"]
        else:
            assert data["pending"] is None
            data["pending"] = bytes(uc.mem_read(b, data["body_size"] + 1))
    elif name == "z_impl_k_msgq_get":
        if data["pending"] is None:
            result = 1
        else:
            uc.mem_write(b, data["pending"])
            data["pending"] = None
    elif name == "bt_conn_lookup_addr_le":
        assert b == symbols["profiles"] + data["wanted_slot"] * 22 + 15
        data["refs"] += 1
        result = CONN
    elif name == "bt_conn_set_security":
        data["requests"].append(b)
    elif name == "bt_gatt_notify_cb":
        ptr, length = struct.unpack("<IH", uc.mem_read(b + 8, 6))
        data["notify"].append(bytes(uc.mem_read(ptr, length)))
    elif name == "bt_conn_get_dst":
        result = DST
    elif name == "bt_conn_ref":
        data["refs"] += 1
        result = a
    elif name == "bt_conn_unref":
        data["refs"] -= 1
        assert data["refs"] >= 0
    elif name == "bt_conn_auth_cancel":
        data["cancel"] += 1
    elif name == "bt_conn_auth_keypress_notify":
        data["notices"].append(b)
    elif name == "bt_conn_auth_passkey_entry":
        assert a == CONN and b == 1234, "synthetic input, including leading zeroes, failed"
        data["submissions"] += 1
    elif name == "bt_conn_get_security":
        result = data["level"]
    elif name == "bt_conn_disconnect":
        data["drop"] += 1
    elif name == "set_profile_address":
        assert b == DST
        data["saved"].append(a)
    elif name == "zmk_ble_active_profile_is_connected":
        result = data["connected"]
    elif name == "zmk_usb_is_hid_ready":
        result = data["wired"]
    elif name == "zmk_usb_hid_send_report":
        data["usb"] = bytes(uc.mem_read(a, b))
        if data.get("integration"):
            assert data["usb"][0] in (1, 2) and not any(data["usb"][1:])
    elif name not in ("update_advertising", "k_work_submit_to_queue", "k_work_reschedule",
                      "raise_zmk_endpoint_changed", "raise_zmk_ble_active_profile_changed", "bt_le_adv_stop"):
        raise AssertionError(name)
    uc.reg_write(UC_ARM_REG_R0, result)
    uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))


for function in ("bt_conn_index", "bt_conn_get_dst", "bt_conn_ref", "bt_conn_unref",
                 "bt_conn_auth_cancel", "bt_conn_auth_keypress_notify", "bt_conn_auth_passkey_entry",
                 "bt_conn_get_security", "bt_conn_disconnect", "set_profile_address", "update_advertising",
                 "zmk_ble_active_profile_is_connected", "zmk_usb_is_hid_ready", "zmk_usb_hid_send_report",
                 "k_work_reschedule", "bt_conn_get_info", "bt_conn_auth_cb_overlay",
                 "raise_zmk_endpoint_changed", "raise_zmk_ble_active_profile_changed", "bt_le_adv_stop",
                 "z_impl_k_msgq_put", "z_impl_k_msgq_get", "k_work_submit_to_queue",
                 "bt_conn_lookup_addr_le", "bt_conn_set_security", "bt_gatt_notify_cb"):
    addr = symbols[function] & ~1
    cpu.hook_add(UC_HOOK_CODE, bt_call, function, addr, addr)


def call(name, *args):
    if data["override"] is not None:
        cpu.mem_write(symbols["route"], struct.pack("<I", data["override"]))
    for r, value in zip(regs, args):
        cpu.reg_write(r, value)
    cpu.reg_write(UC_ARM_REG_SP, SP)
    cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
    if len(args) > 4:
        cpu.mem_write(SP, struct.pack("<" + "I" * (len(args) - 4), *args[4:]))
    cpu.emu_start(symbols[name] | 1, STOP, count=20000)
    assert cpu.reg_read(UC_ARM_REG_PC) == STOP, name
    return cpu.reg_read(UC_ARM_REG_R0)


def read(name):
    return int.from_bytes(cpu.mem_read(symbols[name], 4), "little")


def hint(conn=CONN, byte=2, offset=0, length=1):
    cpu.mem_write(BYTE, bytes([byte]))
    return call("mode_write", conn, 0, BYTE, length, offset, 0)


def pair(conn=CONN, io=0, auth=0x1d, keysize=16):
    cpu.mem_write(FEAT, bytes([io, 0, auth, keysize, 3, 3]))
    return call("auth_pairing_accept", conn, FEAT)


def key(code, consume=True):
    for pressed in (1, 0):
        cpu.mem_write(KEY, struct.pack("<H2xIBBB5xq", 7, code, 0, 0, pressed, 0))
        assert call("ec34_consume_pairing_key", KEY) == int(consume)


def select(slot, endpoint):
    cpu.mem_write(symbols["active_profile"], bytes([slot]))
    cpu.mem_write(symbols["current_instance"], struct.pack("<B3xi", endpoint, slot))


def register_link(slot):
    before = data["overlay"]
    call("connected", CONN, 0)
    call("connected", OTHER, 0)
    assert bytes(cpu.mem_read(symbols["connection_slot"], 8)) == struct.pack("<II", slot + 1, slot + 1)
    assert data["overlay"] == before + (2 if slot == 3 else 0)


cpu.mem_write(DST, bytes([1, 1, 2, 3, 4, 5, 0xc6]))
cfg = set((ROOT / "build/zephyr/.config").read_text(encoding="utf-8").splitlines())
for item in ("CONFIG_BT_SMP_SC_PAIR_ONLY=y", "# CONFIG_BT_SMP_SC_ONLY is not set",
             "CONFIG_BT_SMP_ENFORCE_MITM=y", "# CONFIG_BT_GATT_AUTO_SEC_REQ is not set",
             "CONFIG_BT_MAX_PAIRED=5", "# CONFIG_BT_KEYS_OVERWRITE_OLDEST is not set"):
    assert item in cfg, item
# Pinned Zephyr auth callback layout includes keypress progress at offset 8.
normal = struct.unpack("<4I", cpu.mem_read(symbols["zmk_ble_auth_cb_display"], 16))
bolt = struct.unpack("<4I", cpu.mem_read(symbols["bolt_auth"], 16))
assert normal == (symbols["normal_pairing_accept"], 0, 0, 0)
assert bolt == (symbols["auth_pairing_accept"], 0, 0, symbols["auth_passkey_entry"])
print("PASS: image at 0x28000, normal BLE uses no-input callbacks, Bolt uses private keyboard callbacks")
data["connected"] = 0
cpu.mem_write(symbols["preferred_transport"], b"\x01")
assert call("get_selected_transport") == 1
key(0x59, consume=False)
assert hint() != 1
data["override"] = 2
assert call("get_selected_transport") == 0
data["connected"] = 1
assert call("get_selected_transport") == 2
data["override"] = 1
assert call("get_selected_transport") == 1
data["wired"] = 0
assert call("get_selected_transport") == 0
data["override"] = 0
assert call("get_selected_transport") == 2
data["override"] = 3
assert call("get_selected_transport") == 0
select(3, 2)
assert call("get_selected_transport") == 0
data.update(override=0, connected=0, wired=1)
select(3, 0)
assert call("get_selected_transport") == 0
data["connected"] = 1
assert call("get_selected_transport") == 2
select(0, 1)
assert call("get_selected_transport") == 1
for slot in (0, 1, 2):
    select(slot, 2)
    register_link(slot)
    data["override"] = 1
    assert call("normal_pairing_accept", CONN, FEAT) != 0
    data["override"] = 2
    assert hint() != 1 and pair() != 0 and call("normal_pairing_accept", CONN, FEAT) == 0
    assert call("ec34_pairing_busy") == 1
    assert call("normal_pairing_accept", OTHER, FEAT) != 0
    assert call("zmk_ble_prof_select", 3) != 0
    assert not read("waiting")
    data["level"] = 2
    call("auth_pairing_complete", CONN, 1)
    assert call("ec34_pairing_busy") == 0 and data["saved"][-1] == slot
    addr = symbols["profiles"] + slot * 22 + 15
    cpu.mem_write(addr, bytes(cpu.mem_read(DST, 7)))
    assert call("normal_pairing_accept", CONN, FEAT) != 0
    assert call("read_hids_input_report", CONN, 0, BYTE, 8, 0) == 8
    data["override"] = 3
    assert call("read_hids_input_report", CONN, 0, BYTE, 8, 0) != 8
    data["override"] = 2
    select(slot, 1)
    assert call("read_hids_input_report", CONN, 0, BYTE, 8, 0) != 8
    cpu.mem_write(addr, bytes(7))
assert data["saved"] == [0, 1, 2]
data["saved"].clear()
data.update(override=2, level=4)
print("PASS: ordinary slots 1-3 accept bonded L2, suppress PIN, reject overwrites and block switch during pairing")
select(3, 2)
assert hint() != 1
register_link(3)
assert call("normal_pairing_accept", CONN, FEAT) != 0
# Pinned Zephyr: 20-byte GATT attrs, value follows service and declaration.
assert call("bt_gatt_check_perm", CONN, symbols["attr_zz_ec34_mode"] + 40, 0x12a) == 0
print("PASS: USB preference preserved, slot 4 has no USB fallback, FD72 accepts pre-pair write permission")
for kind, rid, size in (("keyboard", 1, 9), ("consumer", 2, 13)):
    live = call(f"zmk_hid_get_{kind}_report")
    sample = bytes([rid]) + bytes([0x5a]) * (size - 1)
    blank = bytes([rid]) + bytes(size - 1)
    cpu.mem_write(live, sample)
    setup = CONN + 0x600
    cpu.mem_write(setup, struct.pack("<BBHHH", 0xa1, 0x01, 0x100 | rid, 0, size))
    for slot, route, override, expected in ((0, 1, 1, sample), (0, 1, 0, sample),
                                           (0, 1, 3, blank), (0, 2, 2, blank),
                                           (3, 1, 1, blank), (3, 2, 2, blank)):
        select(slot, route)
        data["override"] = override
        assert call("get_report_cb", 0, setup, setup + 8, setup + 12) == 0
        length, ptr = struct.unpack("<II", cpu.mem_read(setup + 8, 8))
        assert length == size and bytes(cpu.mem_read(ptr, length)) == expected
        data["usb"] = None
        assert call(f"zmk_usb_hid_send_{kind}_report") == 0
        assert data["usb"] == expected
        assert bytes(cpu.mem_read(live, length)) == sample
    cpu.mem_write(live, blank)
for getter in ("read_hids_input_report", "read_hids_consumer_input_report"):
    addr = symbols["profiles"] + 3 * 22 + 15
    cpu.mem_write(addr, bytes(cpu.mem_read(DST, 7)))
    data["level"] = 3
    assert call(getter, CONN, 0, BYTE, 8, 0) != 8
    data["level"] = 4
    assert call(getter, CONN, 0, BYTE, 8, 0) == 8
    cpu.mem_write(addr, bytes(7))
    assert call(getter, CONN, 0, BYTE, 8, 0) != 8
print("PASS: slot 4 blanks USB keyboard and consumer GET_REPORT + interrupt IN, inactive GATT readers refused")
assert call("pilot_available") == 1
cpu.mem_write(symbols["profiles"] + 3 * 22 + 15, bytes([1, 7, 8, 9, 10, 11, 0xc4]))
assert call("pilot_available") == 0 and hint() != 1
cpu.mem_write(symbols["profiles"] + 3 * 22 + 15, b"\0" * 7)
assert hint(byte=1) != 1 and hint(offset=1) != 1 and hint(length=2) != 1
assert pair() != 0 and read("hint_peer") == 0
key(0x5a)
assert hint() == 1 and hint(OTHER) != 1 and pair(OTHER) != 0
assert pair(auth=0x05) != 0 and pair(auth=0x0c) != 0 and pair(io=3) != 0 and pair(keysize=12) != 0
print("PASS: physical slot selection, occupied slot, mode shape, peer isolation and pairing policy")

for attempt in ("escape", "low", "success"):
    assert hint() == 1 and pair() == 0
    assert call("ec34_pairing_busy") == 1 and call("zmk_ble_prof_select", 0) != 0
    call("auth_passkey_entry", CONN)
    assert read("waiting") and data["refs"] == 1
    key(0x59)
    key(0x58)
    assert read("waiting")
    if attempt == "escape":
        key(0x29)
        assert data["cancel"] == 1 and data["refs"] == 0 and not read("hint_peer")
        assert not read("waiting") and not read("submitted")
        continue
    key(0x2a)
    assert read("input_len") == 0
    # Every physical EC34 KP_N* usage must be a digit without relying on Num Lock.
    for value in range(10):
        key(0x62 if value == 0 else 0x58 + value)
        assert read("input_len") == 1 and read("input_value") == value
        assert call("ec34_waiting_digits") == 1
        key(0x4c)
        assert read("input_len") == 0 and read("input_value") == 0
    for digit in (0x62, 0x62, 0x59, 0x5a, 0x5b, 0x5c, 0x5d):
        key(digit)
    assert read("input_len") == 6
    key(0x58)
    assert call("ec34_waiting_digits") == 0
    assert not read("waiting") and read("submitted") and data["refs"] == 0
    assert data["notices"][-7:] == [1] * 6 + [4]
    data["level"] = 3 if attempt == "low" else 4
    call("auth_pairing_complete", CONN, 1)
    assert data["saved"] == ([3] if attempt == "success" else []) and data["drop"] == 1
assert call("ec34_pairing_busy") == 0
assert data["submissions"] == 2 and data["refs"] == 0 and read("completions") == 1
print("PASS: keypad digits 0-9, waiting indicator, leading zeros, early Enter, Delete/Backspace, extra digit, Escape, keypress notices and reference release")
print("PASS: L3 refused, only L4 requested slot 4 storage (stubbed callbacks)")
for kind, size in (("keyboard", 8), ("consumer", 12)):
    data["body_size"] = size
    for slot, later, level, zero, deliver in ((0, 0, 2, False, True), (1, 1, 1, False, False),
                                             (2, 3, 2, False, False), (2, 3, 2, True, True),
                                             (3, 1, 4, False, False), (3, 1, 4, True, True),
                                             (3, 3, 3, False, False), (3, 3, 4, False, True)):
        data.update(wanted_slot=slot, level=level, override=2, notify=[], requests=[])
        select(slot, 2)
        addr = symbols["profiles"] + slot * 22 + 15
        cpu.mem_write(addr, bytes(cpu.mem_read(DST, 7)))
        sample = bytes(size) if zero else bytes([0x33]) * size
        cpu.mem_write(BYTE, sample)
        assert call(f"zmk_hog_send_{kind}_report", BYTE) == 0
        assert data["pending"] == sample + bytes([slot])
        select(later, 2)
        call(f"send_{kind}_report_callback", 0)
        assert data["pending"] is None and data["refs"] == 0
        assert data["notify"] == ([sample] if deliver else [])
        if slot == later and not deliver:
            assert data["requests"] == [4 if slot == 3 else 2]
        cpu.mem_write(addr, bytes(7))
print("PASS: keyboard and consumer queues enforce per-slot levels, preserve original targets and drop stale input")

# Run the actual four-mode manager and ZMK endpoint refresh routines. The radio,
# work queues, readiness inputs and downstream endpoint events remain stubbed.
select(0, 0)
data.update(integration=True, override=None, connected=1, wired=1)
cpu.mem_write(symbols["route"], struct.pack("<I", 3))
cpu.mem_write(symbols["ordinary_slot"], b"\0")
for mode, wired, connected, expected_slot, expected_route, endpoint in (
    (8, 1, 1, 0, 0, 1), (1, 1, 1, 0, 2, 2), (2, 1, 1, 1, 2, 2), (3, 1, 1, 2, 2, 2),
    (4, 1, 1, 3, 2, 2), (0, 1, 1, 2, 1, 1), (0, 0, 1, 2, 1, 0), (8, 0, 1, 2, 0, 2),
    (4, 1, 0, 3, 2, 0), (1, 1, 0, 0, 2, 0), (8, 1, 0, 0, 0, 1)):
    data.update(wired=wired, connected=connected, previous_slot=call("zmk_ble_active_profile_index"))
    assert call("apply_ble", mode) == 0, mode
    assert call("ec34_output_override") == expected_route and read("current_mode") == mode
    assert call("zmk_ble_active_profile_index") == expected_slot
    actual, slot = struct.unpack("<B3xi", cpu.mem_read(symbols["current_instance"], 8))
    assert actual == endpoint and (endpoint != 2 or slot == expected_slot)
# Simulate an unrelated pre-existing bond, replacing the earlier synthetic Bolt marker too.
cpu.mem_write(symbols["profiles"] + 3 * 22, bytes(15) + bytes([1, 7, 8, 9, 10, 11, 0xc4]))
assert call("apply_ble", 4) != 0 and call("ec34_output_override") == 0
assert call("zmk_ble_active_profile_index") == 0
assert bytes(cpu.mem_read(symbols["current_instance"], 1)) == b"\x01"
print("PASS: real mode selector, auto fallback, temporary inhibit, USB restoration and occupied-slot rollback")
print("No device or RF test performed")
