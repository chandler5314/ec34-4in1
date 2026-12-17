"""Compile the local EC34 client with an offline clock and inert transport."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(__file__).resolve().parent
src = base.parents[1] / "deps" / "unifying" / "src"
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

sources = ["aes.c", "unifying.c", "unifying_buffer.c", "unifying_const.c",
           "unifying_data.c", "unifying_error.c", "unifying_state.c", "unifying_utils.c"]
with tempfile.TemporaryDirectory() as work:
    exe = Path(work) / "ec34-client-tests.exe"
    subprocess.run([*compiler, "-std=c11", "-Wall", "-Wextra", "-Werror=array-bounds", "-DEC34_PORT",
                    "-I", str(src), str(base / "test_client.c"),
                    *(str(src / name) for name in sources), "-o", str(exe)],
                   env=environment, check=True)
    subprocess.run([str(exe)], check=True, timeout=10, env=environment)
