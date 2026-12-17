"""Audit the linked Zephyr GATT inventory. No device access or firmware execution.

Run with a path to ble/build/zephyr/zmk.elf or place alongside ble/test_arm.py.
The offsets below are for the pinned 32-bit Zephyr ABI, not a portable GATT parser.
"""
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parents[2] / "ec34-review/build-env/pydeps"),
                str(ROOT.parent / "build-env/pydeps")]
from elftools.elf.elffile import ELFFile


def audit(path):
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    config = path.with_name(".config").read_text(encoding="utf-8").splitlines()
    assert "# CONFIG_BT_GATT_DYNAMIC_DB is not set" in config
    assert "CONFIG_BT_BAS=y" in config and "CONFIG_BT_DIS=y" in config
    with path.open("rb") as f:
        elf = ELFFile(f)
        assert elf.elfclass == 32 and elf.little_endian and elf["e_machine"] == "EM_ARM"
        sym = {s.name: (s["st_value"], s["st_size"])
               for s in elf.get_section_by_name(".symtab").iter_symbols() if s.name}
        image = [(s["p_vaddr"], s.data()) for s in elf.iter_segments()
                 if s["p_type"] == "PT_LOAD" and s["p_filesz"]]

    def read(ptr, n):
        for start, data in image:
            if start <= ptr and ptr + n <= start + len(data):
                return data[ptr - start:ptr - start + n]
        raise ValueError(f"Unmapped ELF data at {ptr:#x}")

    def uuid16(ptr):
        kind, value = struct.unpack("<BxH", read(ptr, 4))
        return value if kind == 0 else None

    begin = sym["_bt_gatt_service_static_list_start"][0]
    end = sym["_bt_gatt_service_static_list_end"][0]
    assert begin < end and not (end - begin) % 8
    assert "bt_gatt_service_register" not in sym
    services = []
    for entry in range(begin, end, 8):
        attrs, count = struct.unpack("<II", read(entry, 8))
        assert 0 < count < 65536
        # A primary service is declared by attribute type 0x2800. The declared
        # service UUID belongs to user_data, not the characteristic UUIDs.
        for i in range(count):
            typ, callback, _, value, _, _ = struct.unpack("<IIIIHH", read(attrs + 20 * i, 20))
            if uuid16(typ) != 0x2800:
                continue
            assert callback == sym["bt_gatt_attr_read_service"][0]
            uuid = uuid16(value)
            assert uuid is not None, "Review newly linked non-16-bit primary service"
            services.append(uuid)
            print(f"Primary 0x{uuid:04X}, {count} attributes")
    assert sorted(services) == [0x1800, 0x1801, 0x180A, 0x180F, 0x1812, 0xFD72]
    complete = set(services) - {0x1800, 0x1801}
    print("Complete 16-bit list excluding GAP and GATT:", *[f"{s:04X}" for s in sorted(complete)])
    # Check both legacy names against the 31-byte budget. Flags, appearance,
    # UUID list and name each have separate length/type bytes.
    for name in (b"EC34", b"SSY34"):
        n = 3 + 4 + (2 + 2 * len(complete)) + (2 + len(name))
        assert n <= 31
        print(f"Full-list advertising cost with {name.decode()}: {n}/31 bytes")
    if "pilot_data" in sym:
        address, length = sym["pilot_data"]
        lists = []
        for kind, n, ptr in struct.iter_unpack("<BB2xI", read(address, length)):
            if kind in (2, 3):
                ids = struct.unpack(f"<{n // 2}H", read(ptr, n))
                assert len(ids) == len(set(ids))
                assert set(ids) <= complete and 0x1812 in ids
                assert (kind == 3) == (set(ids) == complete)
                lists.append((kind, ids))
        assert len(lists) == 1
        kind, ids = lists[0]
        print(f"Base pilot_data AD type 0x{kind:02X}:", *[f"{s:04X}" for s in ids])
    print("PASS: static GATT inventory and full-list size, no RF test")


if __name__ == "__main__":
    audit(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build/zephyr/zmk.elf")
