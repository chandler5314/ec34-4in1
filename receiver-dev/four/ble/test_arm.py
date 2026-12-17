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
        "pending": None, "saved_slots": [], "save_error": 0, "bond": None,
        "real_advertising": False, "starts": [], "stops": 0, "start_error": 0, "stop_error": 0}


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
    elif name == "bt_foreach_bond":
        assert a == 0 and b == symbols["pilot_check_bond"]
        if data["bond"] is not None:
            # Run the compiled callback with one synthetic address, no bond keys.
            uc.mem_write(BYTE + 0x80, data["bond"])
            uc.reg_write(UC_ARM_REG_R0, BYTE + 0x80)
            uc.reg_write(UC_ARM_REG_R1, uc.reg_read(UC_ARM_REG_R2))
            uc.reg_write(UC_ARM_REG_PC, b)
            return
    elif name == "settings_save_one":
        path = bytes(uc.mem_read(a, 30)).split(b"\0")[0]
        value = bytes(uc.mem_read(b, uc.reg_read(UC_ARM_REG_R2)))
        result = data["save_error"]
        if path == b"ble/profiles/3":
            assert value == b"EC34 FD72".ljust(15, b"\0") + bytes(uc.mem_read(DST, 7))
            if not result:
                data["saved"].append(3)
        else:
            assert path == b"ble/active_profile" and len(value) == 1 and value[0] < 3
            if not result:
                data["saved_slots"].append(value[0])
    elif name == "update_advertising":
        if data["real_advertising"]:
            return
    elif name == "bt_get_name":
        result = CONN + 0x900
        uc.mem_write(result, data.get("device_name", b"SSY34") + b"\0")
    elif name == "bt_le_adv_start":
        slot = bytes(uc.mem_read(symbols["active_profile"], 1))[0]
        data["starts"].append(slot)
        # Inspect the actual data passed to Zephyr, including slot changes.
        # The physical discovery window lists all 16-bit primary services
        # except GAP/GATT. General advertisements use the original subset.
        opts = int.from_bytes(uc.mem_read(a + 4, 4), "little")
        limited = data.get("expect_limited", False) and slot == 3
        assert opts & 0x4000b == (3 if limited else 0x4000b), hex(opts)
        fields = {}
        for i in range(uc.reg_read(UC_ARM_REG_R2)):
            kind, n, ptr = struct.unpack("<BB2xI", uc.mem_read(b + 8*i, 8))
            assert kind not in fields
            fields[kind] = bytes(uc.mem_read(ptr, n))
        rsp = uc.reg_read(UC_ARM_REG_R3)
        count = int.from_bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 4), "little")
        if limited:
            local = data.get("device_name", b"SSY34") or b"EC34"
            assert rsp and count == (3 if len(local) <= 14 else 2)
            blocks = []
            for i in range(count):
                kind, size, ptr = struct.unpack("<BB2xI", uc.mem_read(rsp + 8*i, 8))
                blocks.append((kind, bytes(uc.mem_read(ptr, size))))
            assert blocks[:2] == [(9, local), (0x16, bytes.fromhex("72 fd 10 01 01 5e 61 01 01 00"))], (blocks, local)
            if count == 3:
                assert blocks[2] == (0x0a, b"\0")
            assert sum(2 + len(payload) for _, payload in blocks) <= 31
            assert sum(2 + len(v) for v in fields.values()) <= 31
            if len(local) <= 12:
                assert list(fields)[-1] == 9 and fields.pop(9) == local
        else:
            assert rsp == 0 and count == 0
        list_type = 3 if limited else 2
        # The original ZMK order is appearance then flags. Slot four always
        # puts flags first. Guard both AD field and little-endian UUID order.
        assert list(fields) == ([1, 0x19, list_type] if slot == 3 else [0x19, 1, list_type])
        assert fields[1] == bytes([5 if limited else 6])
        assert fields[0x19] == struct.pack("<H", 961)
        ids = tuple(v for v, in struct.iter_unpack("<H", fields[list_type]))
        expected = (0x1812, 0x180F, 0xFD72) if slot == 3 else (0x1812, 0x180F)
        if limited:
            expected = (0x1812, 0xFD72, 0x180F, 0x180A)
        assert ids == expected, (slot, limited, ids)
        # test_gatt_services.py verifies these four against the actual ELF's
        # primary services excluding GAP and GATT. Only AD type 3 is complete.
        complete = {0x180A, 0x180F, 0x1812, 0xFD72}
        assert set(ids) <= complete and (set(ids) == complete) == (list_type == 3)
        intervals = struct.unpack("<II", uc.mem_read(a + 8, 8))
        assert intervals == ((48, 80) if limited else (160, 240)), (slot, intervals)
        assert sum(2 + len(v) for v in fields.values()) + 2 + len(b"SSY34") <= 31
        result = data["start_error"]
        data["start_error"] = 0
    elif name == "bt_le_adv_stop":
        data["stops"] += 1
        result = data["stop_error"]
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
    elif name not in ("k_work_submit_to_queue", "k_work_submit", "k_work_reschedule",
                      "raise_zmk_endpoint_changed", "raise_zmk_ble_active_profile_changed"):
        raise AssertionError(name)
    uc.reg_write(UC_ARM_REG_R0, result & 0xffffffff)
    uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))


for function in ("bt_conn_index", "bt_conn_get_dst", "bt_conn_ref", "bt_conn_unref",
                 "bt_conn_auth_cancel", "bt_conn_auth_keypress_notify", "bt_conn_auth_passkey_entry",
                 "bt_conn_get_security", "bt_conn_disconnect", "set_profile_address", "update_advertising",
                 "zmk_ble_active_profile_is_connected", "zmk_usb_is_hid_ready", "zmk_usb_hid_send_report",
                 "k_work_reschedule", "bt_conn_get_info", "bt_conn_auth_cb_overlay", "k_work_submit",
                 "bt_foreach_bond", "settings_save_one", "bt_le_adv_start", "bt_get_name",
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
assert hint(byte=1) != 1 and read("mode_err") == 0x13
assert hint(offset=1) != 1 and read("mode_err") == 7
assert hint(length=2) != 1 and read("mode_err") == 13
assert pair() != 0 and read("hint_peer") == 0 and read("reject_cause") == 2
assert call("read_pnp_id", CONN, 0, BYTE, 7, 0) == 7
assert bytes(cpu.mem_read(BYTE, 7)) == struct.pack("<BHHH", 2, 0x1d50, 0x615e, 1)
assert call("mode_read", CONN, 0, BYTE, 1, 0) == 1 and read("mode_reads") == 1
assert bytes(cpu.mem_read(BYTE, 1)) == bytes([0])
key(0x5a)
assert hint() == 1 and not read("mode_err")
assert call("mode_read", CONN, 0, BYTE, 1, 0) == 1 and bytes(cpu.mem_read(BYTE, 1)) == bytes([2])
assert hint(OTHER) != 1 and pair(OTHER) != 0 and read("reject_cause") == 2
assert pair(auth=0x05) != 0 and pair(auth=0x0c) != 0 and read("reject_cause") == 3
assert pair(io=3) != 0 and read("reject_cause") == 5
assert pair(keysize=12) != 0 and read("reject_cause") == 4
print("PASS: PnP ID uses USB-IF source, mode read/write and specific rejection diagnostics")
print("PASS: physical slot selection, occupied slot, mode shape, peer isolation and pairing policy")

# Simulate loss of the peer before Enter at each input length. A failure on a
# different connection must not clear this entry. The retry starts from zero.
for digits in range(7):
    assert hint() == 1 and pair() == 0
    call("auth_passkey_entry", CONN)
    for _ in range(digits):
        key(0x59)
    call("pilot_failed", OTHER, 1)
    assert read("waiting") and read("input_len") == digits and data["refs"] == 1
    call("pilot_failed", CONN, 1)
    call("auth_cancel", CONN)  # repeated cleanup is safe
    assert not any(read(n) for n in ("waiting", "submitted", "confirming", "hint_peer",
                                     "input_len", "input_value", "auth_passkey_entry_conn"))
    key(0x58)
    assert data["refs"] == 0 and not data["submissions"] and not data["saved"]
    assert call("zmk_ble_active_profile_is_open") and not call("ec34_pairing_busy")
print("PASS: peer failure with 0-6 digits clears input, ignores stale Enter and permits fresh pairing")

for attempt in ("escape", "low", "save_failed", "success"):
    assert hint() == 1 and pair() == 0 and not read("reject_cause")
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
    data["save_error"] = -28 if attempt == "save_failed" else 0
    call("auth_pairing_complete", CONN, 1)
    assert data["saved"] == ([3] if attempt == "success" else [])
    assert data["drop"] == (1 if attempt == "low" else 2)
    if attempt == "save_failed":
        assert read("profile_err") == (1 << 32) - 28 and not read("completions")
        assert call("zmk_ble_active_profile_is_open") and not call("ec34_pairing_busy")
assert call("ec34_pairing_busy") == 0
assert data["submissions"] == 3 and data["refs"] == 0 and read("completions") == 1
assert not read("profile_err") and not call("zmk_ble_active_profile_is_open")
print("PASS: keypad digits 0-9, waiting indicator, leading zeros, early Enter, Delete/Backspace, extra digit, Escape, keypress notices and reference release")
print("PASS: L3 refused, slot storage failure remains unbound, retry commits L4 slot metadata")
peer = bytes(cpu.mem_read(DST, 7))
for bond, level, expected in ((None, 1, []), (bytes(7), 1, []), (peer, 1, [4]), (peer, 4, [])):
    data.update(bond=bond, level=level, requests=[])
    assert call("pilot_has_bond") == int(bond == peer)
    call("connected", CONN, 0)
    assert data["requests"] == expected and data["saved"] == [3]
data.update(bond=peer, level=1, requests=[])
cpu.mem_write(DST, bytes([1, 8, 7, 6, 5, 4, 0xc9]))
call("connected", OTHER, 0)
assert data["requests"] == [] and not read("waiting")
cpu.mem_write(DST, peer)
print("PASS: matching stored Bolt peer requests L4 on reconnect, other addresses and absent bonds do not")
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
cpu.mem_write(symbols["profiles"] + 3 * 22, bytes(22))
cpu.mem_write(symbols["advertising_status"], b"\x00")
data.update(real_advertising=True, connected=0, wired=1, starts=[], stops=0, saved_slots=[])
assert call("apply_ble", 2) == 0 and data["saved_slots"] == [1]
assert call("apply_ble", 2) == 0 and data["saved_slots"] == [1]
assert call("apply_ble", 4) == 0 and data["starts"][-1] == 3
assert data["saved_slots"] == [1] and data["stops"] == 1
assert call("apply_ble", 4) == 0 and data["starts"][-2:] == [3, 3] and data["stops"] == 2
data["start_error"] = -5
assert call("apply_ble", 4) == (1 << 32) - 5 and read("adv_err") == (1 << 32) - 5
assert call("apply_ble", 4) == 0 and not read("adv_err")
data["save_error"] = -28
assert call("apply_ble", 3) == (1 << 32) - 28 and data["starts"][-2:] == [2, 3]
assert call("zmk_ble_active_profile_index") == 3 and read("current_mode") == 4
data["save_error"] = 0
assert call("apply_ble", 2) == 0 and data["saved_slots"] == [1]
data["stop_error"] = -5
assert call("apply_ble", 4) == (1 << 32) - 5 and read("current_mode") == 2
data.update(stop_error=0, start_error=-12)
assert call("apply_ble", 4) == (1 << 32) - 12 and read("adv_err") == (1 << 32) - 12
assert data["starts"][-2:] == [3, 1] and call("zmk_ble_active_profile_index") == 1
assert read("current_mode") == 2 and data["saved_slots"] == [1]
assert call("apply_ble", 4) == 0 and data["starts"][-1] == 3
assert not read("adv_err") and data["saved_slots"] == [1]
print("PASS: Fn+4 retries advertising, failed switches roll back, ordinary slots persist before reset")
print("PASS: linked advertising fields, 31-byte budget, keyboard appearance, FD72 only on slot four")
# This directly exercises the selector's arm and expiry calls. The emulated
# controller does not advance the Zephyr scheduler or measure RF timing.
assert call("ec34_bolt_arm", 1) == 0
data["expect_limited"] = True
assert call("apply_ble", 4) == 0
assert call("ec34_bolt_arm", 1) == 1
assert call("apply_ble", 4) == 0
for name in [b"EC34",b"",b"A"*12,b"B"*13,b"C"*14,b"D"*15,b"E"*16]:
    data["device_name"] = name
    assert call("apply_ble", 4) == 0
data.pop("device_name")
print("PASS: own DIS product and dynamic local name in FD72 scan response, two legacy budgets and power field")
data.update(expect_limited=False, stop_error=-5)
assert call("ec34_bolt_expire") == (1 << 32) - 5
assert read("pilot_limited") and read("adv_err")
data.update(stop_error=0, start_error=-12)
assert call("ec34_bolt_expire") == (1 << 32) - 12
assert not read("pilot_limited")
before = data["stops"]
assert call("ec34_bolt_expire") == 0 and not read("adv_err")
assert data["stops"] == before and data["starts"][-1] == 3
assert call("ec34_bolt_arm", 1) == 0
assert call("apply_ble", 2) == 0
before = (data["stops"], len(data["starts"]))
assert call("ec34_bolt_expire") == 0
assert before == (data["stops"], len(data["starts"]))
cpu.mem_write(symbols["profiles"] + 3 * 22, b"EC34 FD72".ljust(15, b"\0") + peer)
assert call("ec34_bolt_arm", 1) == 0 and not read("pilot_limited")
print("PASS: limited UUID order HID/FD72/BAS/DIS, unchanged general and ordinary advertisements")
print("PASS: explicit limited discovery, expiry, retry, ordinary and bonded profile guards")
print("No device or RF test performed")
