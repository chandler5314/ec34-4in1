"""One-command build of the EC34 combined UF2 on Windows x64 with Python 3.13."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import setup_env as setup

ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / "ec34-review/build-env"
DRIVER = ROOT / "ec34-review/gatt-private/build19.py"


def archives():
    folder = TOOLS / "downloads"
    folder.mkdir(exist_ok=True, parents=True)
    for name, digest in setup.ARCHIVES.items():
        dest = folder / name
        if dest.exists():
            setup.check_files(folder, {name: digest})
            continue
        for attempt in range(3):
            try:
                print("Downloading", name, flush=True)
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    part = Path(tmp) / name
                    with urllib.request.urlopen(setup.RELEASE + name, timeout=120) as src, part.open("xb") as out:
                        shutil.copyfileobj(src, out)
                    setup.check_files(part.parent, {name: digest})
                    part.rename(dest)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(3 * (attempt + 1))
    return folder


def run(*args):
    subprocess.run([sys.executable, "-B", *map(str, args)], cwd=ROOT, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--setup", action="store_true", help="Install missing dependencies in this checkout, then build")
    p.add_argument("--setup-only", action="store_true", help="Prepare dependencies without compiling")
    p.add_argument("--require-match", action="store_true", help="Also require the exact reference UF2 digest")
    args = p.parse_args()
    if os.name != "nt" or sys.version_info[:2] != (3, 13) or sys.maxsize <= 2**32:
        p.error("Use Windows x64 and Python 3.13 x64")
    if not __debug__ or any(c.isspace() or c in "$;" for c in str(ROOT)):
        p.error("Use enabled assertions and a short path without spaces, $ or semicolons")
    for key in ("PYTHONPATH", "PYTHONHOME", "ZEPHYR_BASE", "ZEPHYR_SDK_INSTALL_DIR",
                "EC34_BUILD_ENV", "EC34_TESTDEPS", "EC34_TOOLS", "CMAKE_PREFIX_PATH"):
        os.environ.pop(key, None)
    os.environ.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    if args.setup or args.setup_only:
        folder = TOOLS/"downloads" if (TOOLS/setup.SDK).exists() else archives()
        run(ROOT/"setup_env.py", "--install", "--sdk-archives", folder)
    run(ROOT/"setup_env.py", "--check")
    if args.setup_only:
        return
    run(DRIVER, *(["--require-match"] if args.require_match else []))
    src = DRIVER.parent/"generated"
    output = ROOT/"dist"
    output.mkdir(exist_ok=True)
    for path in (src/"EC34-4in1/EC34-4in1.uf2", src/"EC34-4in1.zip", src/"EC34-4in1/checks.json", src/"tests.log"):
        shutil.copyfile(path, output/path.name)
    print("UF2 SHA-256", hashlib.sha256((output/"EC34-4in1.uf2").read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
