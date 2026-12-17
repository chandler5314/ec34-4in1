"""Recreate the Windows x64 EC34 build inputs under the project root. Default: offline check."""
from __future__ import annotations
import argparse
import hashlib
from importlib.metadata import distributions
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

SDK = "zephyr-sdk-0.17.0"
RELEASE = "https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v0.17.0/"
ARCHIVES = {
    "zephyr-sdk-0.17.0_windows-x86_64_minimal.7z": "a2a308dc98c1c688a8e1eee44418ff67a55f920d5f61b6f8348a37feec330a9a",
    "toolchain_windows-x86_64_arm-zephyr-eabi.7z": "828e7361164cbc2f1711c891d88aa0d7d0073b294287422543b0711b4a513174",
}
# Local destination, repository, immutable commit, fingerprinted file, SHA-256.
SOURCES = [
    ("zmk", "zmkfirmware/zmk", "ed56d81db79cf3a6e5dc02697277c0fad880ad34",
     "app/west.yml", "eb04cafab7bff11a0b6cfd31c5a74348bbebe0f477d74ad60f74626e3faea8c1"),
    ("zephyr", "zmkfirmware/zephyr", "10ba6d0cb38bc3d258775d27982f707599320085",
     "west.yml", "67221ddc02b3c92049179fdac9881aa7ea2a90a16dc96415cce7a85759cd6920"),
    ("modules/hal/cmsis", "zephyrproject-rtos/cmsis", "d1b8b20b6278615b00e136374540eb1c00dcabe7",
     "zephyr/module.yml", "eecc37fdb87b8de2511a68be233fa0df62b4b1285d5a0dd22ebabd625ba096e6"),
    ("modules/hal/nordic", "zephyrproject-rtos/hal_nordic", "37ca068d7b013fb65a2acc9306bffa48a3e72839",
     "zephyr/module.yml", "3b0ac8396462d26b69891e7ece426fd244bd0939011b4dfa3c6801af39398e1f"),
    ("modules/crypto/mbedtls", "zephyrproject-rtos/mbedtls", "4952e1328529ee549d412b498ea71c54f30aa3b1",
     "zephyr/module.yml", "2af899991374522cffb7803cfb11c2e9c16ee3f5146004a43f4ad0386aa0e1d9"),
    ("modules/crypto/tinycrypt", "zephyrproject-rtos/tinycrypt", "1012a3ebee18c15ede5efc8332ee2fc37817670f",
     "zephyr/module.yml", "bc5e17c3698ca690af871a617411cdfa3adde0a278dd7b1e6cf5105ccf41e62e"),
    ("modules/debug/segger", "zephyrproject-rtos/segger", "cf56b1d9c80f81a26e2ac5727c9cf177116a4692",
     "zephyr/module.yml", "c1815dd09379e67504f28d3dcddb97f22a4fcca97ce9bc46696d01bfc5fe16f8"),
    ("modules/lib/gui/lvgl", "zmkfirmware/lvgl", "f1db87ee98f1810328a8419572fa42a3b5f352ae",
     "src/themes/mono/lv_theme_mono.c", "e0bcda70120baeb7e897e3e7373dae155185c34f95b1463b7be1825252a22aef"),
]
PROJECT = {
    "ec34-review/v2-source/config/boards/shields/tako/tako.dtsi": "aca31eca257148f34e8ac2f394809af9b4f44f46354e085658161e92b378c367",
    "ec34-review/v2-source/config/boards/shields/tako/tako.keymap": "93e15e3b40c1e0b597e00ddca519b459d5975d72e19a66d41e7a5bca4649279e",
    "ec34-review/v2-source/config/tako_drivers/kscan/kscan_gpio_ec.c": "8894d881c25b0eaa10028283f1aae33587bebe1d1e2b860947b984a2be0f6ee5",
}
SDK_FILES = {
    "arm-zephyr-eabi/bin/arm-zephyr-eabi-gcc.exe": "0feed5743ef2775d2d1c795708459f834f9035d4c6cbc40af7a591236d8b8b17",
    "arm-zephyr-eabi/bin/arm-zephyr-eabi-objcopy.exe": "0f17429fc1fb587a62921260dbc243d1db4524e5a7558f2af1de4b138c114bd4",
    "cmake/Zephyr-sdkConfig.cmake": "ea303ebf96df7c71a3f8e8294b2a1205049d81176910c33630befa71a96db234",
}
PYTHON = {
    "ec34-review/build-env/pydeps": (
        """cmake==3.31.6 ninja==1.11.1.4 west==1.4.0 anytree==2.13.0 cbor2==5.7.1
        colorama==0.4.6 docopt==0.6.2 intelhex==2.3.0 packaging==26.4 psutil==7.2.2
        pyelftools==0.32 pykwalify==1.8.0 python-dateutil==4.0.0 PyYAML==6.0.5
        ruamel.yaml==0.19.1 tzdata==2026.6""",
        {"cmake/data/bin/cmake.exe": "3fe22eb02e1c6184ec207366ed21a6f2f9c3828c1e9f3324546befadfb362be3",
         "bin/ninja.exe": "9ee2fc6bc8c0acd1de6e6dcadf009c0598e6336646b87cfb5ed2918604b81597"}),
    "receiver-dev/bolt/testdeps": ("unicorn==2.1.4",
        {"unicorn/lib/unicorn.dll": "010d85dce84b8f6ffaec3d5420f1b5f7768f859eb831be574c7da23e656ee8f1"}),
    "receiver-dev/tools/hostcc": ("ziglang==0.13.0",
        {"ziglang/zig.exe": "2e44af5bbf7a72ef8cbdae370284687c95d65a19affa469d2ad0364d905b8e84"}),
}


def check_files(base, files):
    for rel, expected in files.items():
        with (base / rel).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(f"SHA-256 mismatch: {base / rel} ({actual})")


def check_packages(target, pins, hashes):
    def norm(name):
        return re.sub(r"[-_.]+", "-", name.lower())
    versions = {norm(d.metadata["Name"]): d.version for d in distributions(path=[str(target)])}
    for item in pins.split():
        name, version = item.split("==")
        if versions.get(norm(name)) != version:
            raise ValueError(f"{target}: required {item}")
    check_files(target, hashes)


def install_checked(stage, target):
    # Windows scanners may briefly hold new executables open after extraction.
    for wait in (0, 1, 2, 4, 8):
        if wait:
            time.sleep(wait)
        if target.exists():
            raise FileExistsError(target)
        try:
            stage.rename(target)
            return
        except PermissionError:
            continue
    shutil.copytree(stage, target)


def packages(target, pins, hashes, install):
    if install and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as t:
            stage = Path(t) / "deps"
            subprocess.run([sys.executable, "-B", "-m", "pip", "--isolated", "install",
                            "--index-url", "https://pypi.org/simple", "--disable-pip-version-check",
                            "--no-cache-dir", "--no-compile", "--no-deps", "--only-binary=:all:",
                            "--no-binary=docopt", "--target", str(stage), *pins.split()], check=True)
            check_packages(stage, pins, hashes)
            install_checked(stage, target)
    check_packages(target, pins, hashes)
    print("OK", target)


def sdk(target, folder, sevenzip, install):
    if install and not target.exists():
        if not folder:
            raise ValueError("Supply --sdk-archives DIR containing:\n" +
                             "\n".join(RELEASE + f for f in ARCHIVES))
        check_files(folder, ARCHIVES)
        tool = sevenzip or shutil.which("7z") or str(Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "7-Zip/7z.exe")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as t:
            stage = Path(t) / SDK
            for file, dest in zip(ARCHIVES, (Path(t), stage)):
                subprocess.run([tool, "x", str((folder / file).resolve()), "-o" + str(dest), "-y"], check=True)
            check_files(stage, SDK_FILES)
            install_checked(stage, target)
    check_files(target, SDK_FILES)
    if (target / "sdk_version").read_text(encoding="ascii").strip() != "0.17.0":
        raise ValueError("Unexpected SDK version")
    print("OK", target)


def unpack(archive, stage, commit):
    with zipfile.ZipFile(archive) as z:
        if not z.filelist:
            raise ValueError("Empty source archive")
        prefix = z.filelist[0].filename.split("/")[0] + "/"
        if not prefix.endswith("-" + commit + "/"):
            raise ValueError("Unexpected source archive root")
        for item in z.infolist():
            name = item.filename
            if not name.startswith(prefix) or "\\" in name or ":" in name:
                raise ValueError("Invalid archive path")
            rel = name[len(prefix):].rstrip("/")
            if not rel:
                continue
            if any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in rel.split("/")):
                raise ValueError("Invalid archive path")
            dest = stage / rel
            if not dest.resolve().is_relative_to(stage.resolve()):
                raise ValueError("Path outside source tree")
            if item.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)


def source(env, entry, install):
    rel, repo, commit, probe, digest = entry
    target = env / rel
    if install and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=env) as t:
            tmp = Path(t)
            stage = tmp / "tree"
            archive = tmp / "source.zip"
            url = f"https://codeload.github.com/{repo}/zip/{commit}"
            print("Fetching", url, flush=True)
            with urllib.request.urlopen(url, timeout=120) as src, archive.open("xb") as out:
                shutil.copyfileobj(src, out)
            unpack(archive, stage, commit)
            check_files(stage, {probe: digest})
            install_checked(stage, target)
    check_files(target, {probe: digest})
    print("OK", repo, commit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--sdk-archives", type=Path)
    parser.add_argument("--sevenzip", help="Path to 7z.exe")
    op = parser.add_mutually_exclusive_group()
    op.add_argument("--install", action="store_true", help="Fetch missing sources and install local tools")
    op.add_argument("--check", action="store_true", help="Offline verification only (default)")
    args = parser.parse_args()
    root = args.root.resolve()
    env = root / "ec34-review/build-env"
    if os.name != "nt" or sys.version_info[:2] != (3, 13) or sys.maxsize <= 2**32:
        raise RuntimeError("Use Windows x64 and Python 3.13 x64 (reference 3.13.9)")
    check_files(root, PROJECT)
    for path in ("four/build.py", "four/package.py", "four/ble/prepare.py",
                 "four/uni/config/tako_drivers/receiver/storage.c", "nordic-esb/zephyr/module.yml",
                 "unifying/deps/unifying/src/unifying.c", "unifying/tests/storage/run.py"):
        if not (root / "receiver-dev" / path).is_file():
            raise FileNotFoundError(path)
    sdk(env / SDK, args.sdk_archives, args.sevenzip, args.install)
    for item in SOURCES:
        source(env, item, args.install)
    expected_modules = {d for d, *_ in SOURCES if d.startswith("modules/")}
    actual_modules = {p.parent.parent.relative_to(env).as_posix()
                      for p in (env / "modules").glob("**/zephyr/module.yml")}
    if actual_modules != expected_modules:
        raise ValueError(f"Unexpected module set: {sorted(actual_modules ^ expected_modules)}")
    for path, (pins, hashes) in PYTHON.items():
        packages(root / path, pins, hashes, args.install)
    print("Build inputs checked. From the project root run: python -B build.py")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        raise SystemExit(f"Setup failed: {exc}") from exc
