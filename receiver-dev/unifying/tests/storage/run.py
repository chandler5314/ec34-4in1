"""Compile and run the production storage code with an in-memory settings backend."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(__file__).resolve().parent
source = base.parents[2] / "four/uni/config" / "tako_drivers" / "receiver"
tools = Path(os.environ.get("EC34_TOOLS", base.parents[2] / "tools")).resolve()
zig = tools / "hostcc" / "ziglang" / "zig.exe"
environment = os.environ.copy()
compiler = sys.argv[1:]
if not compiler:
    if os.name == "nt" and zig.is_file():
        compiler = [str(zig), "cc"]
        environment.setdefault("ZIG_GLOBAL_CACHE_DIR", str(tools / "zig-cache"))
        environment.setdefault("ZIG_LOCAL_CACHE_DIR", str(tools / "zig-local"))
    else:
        compiler = ["cc"]

with tempfile.TemporaryDirectory() as work:
    exe = Path(work) / "ec34-storage-tests.exe"
    subprocess.run([*compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-I", str(base / "include"), "-I", str(source),
                    str(base / "test_storage.c"), "-o", str(exe)],
                   env=environment, check=True)
    subprocess.run([str(exe)], check=True, env=environment, timeout=10)
