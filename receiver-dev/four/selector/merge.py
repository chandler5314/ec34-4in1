"""Build the EC34 first application and join two independently linked ZMK .bin files."""
from pathlib import Path
import os
import struct
import subprocess
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
BASE, BLE, UNI, END = 0x26000, 0x28000, 0x90000, 0xe8000
META = 0x100  # Relative to BASE. Two little-endian pairs of length and CRC-32.


def _compile() -> bytes:
    default = Path(os.environ.get("EC34_BUILD_ENV", HERE.parents[2]/"ec34-review/build-env")) / "zephyr-sdk-0.17.0"
    sdk = Path(os.environ.get("ZEPHYR_SDK_INSTALL_DIR") or default).resolve()
    tools = sdk / "arm-zephyr-eabi/bin"
    suffix = ".exe" if os.name == "nt" else ""
    cc = tools / ("arm-zephyr-eabi-gcc" + suffix)
    objcopy = tools / ("arm-zephyr-eabi-objcopy" + suffix)
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        env = dict(os.environ, TMP=tmp, TEMP=tmp, TMPDIR=tmp)
        subprocess.run([
            str(cc), "-mcpu=cortex-m4", "-mthumb", "-mfloat-abi=soft",
            "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror", "-ffreestanding",
            "-fno-builtin", "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
            "-ffunction-sections", "-fdata-sections", "-nostdlib", "-nostartfiles",
            "-Wl,--gc-sections,--build-id=none", "-T", str(HERE / "selector.ld"),
            str(HERE / "selector.c"), "-o", "selector.elf"
        ], check=True, cwd=tmp, env=env)
        subprocess.run([str(objcopy), "-O", "binary", "--gap-fill=0xff",
                        "selector.elf", "selector.bin"], check=True, cwd=tmp, env=env)
        return (Path(tmp) / "selector.bin").read_bytes()


def _validate(data, base, limit):
    if not 0x102 <= len(data) <= limit - base:
        raise ValueError(f"Wrong image length at 0x{base:x}")
    sp, reset = struct.unpack_from("<II", data)
    if not (0x20000000 < sp <= 0x20040000 and sp % 8 == 0):
        raise ValueError(f"Invalid initial MSP at 0x{base:x}")
    if not (base + 0x101 <= reset < base + len(data) and reset & 1):
        raise ValueError(f"Reset vector is outside image at 0x{base:x}")


def merge(ble: bytes, uni: bytes) -> bytes:
    """Return bytes for 0x26000 up to the exact end of the Unifying application."""
    _validate(ble, BLE, UNI)
    _validate(uni, UNI, END)
    selector = _compile()
    _validate(selector, BASE, BLE)
    if selector[META:0x204] != b"\xff" * (0x204 - META):
        raise ValueError("Unexpected data in selector header or Adafruit marker")
    data = bytearray(b"\xff") * (UNI - BASE + len(uni))
    data[:len(selector)] = selector
    struct.pack_into("<4I", data, META, len(ble), zlib.crc32(ble), len(uni), zlib.crc32(uni))
    data[BLE - BASE:BLE - BASE + len(ble)] = ble
    data[UNI - BASE:] = uni
    return bytes(data)
