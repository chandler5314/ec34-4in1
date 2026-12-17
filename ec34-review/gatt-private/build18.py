"""Offline Windows V18 build for the pinned EC34 V5 repository and local SDK."""
from pathlib import Path
import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys

HERE = Path(__file__).resolve().parent
TOP = HERE.parents[1]
FOUR = TOP / "receiver-dev/four"
ENV = TOP / "ec34-review/build-env"
BLE = FOUR / "ble"
GEN = HERE / "generated"
REFERENCE = "fe97e072f23b8cfb46298542bae94e2ff2810ea6780604cce2869c1bfe3de8a0"
OVERLAY = HERE / "privacy.conf"


def run(script, *args):
    print("Running", script.relative_to(TOP), *args, flush=True)
    subprocess.run([sys.executable, "-B", "-u", str(script), *args], cwd=TOP, check=True)


def configure_args(cmd):
    """Append only the V18 fragment. Preserve the V5 board, overlay and modules."""
    prior = "-DEXTRA_CONF_FILE=" + (BLE / "config/bolt.conf").as_posix()
    if [s for s in cmd if s.startswith("-DEXTRA_CONF_FILE=")] != [prior]:
        raise RuntimeError("Unexpected V5 BLE configuration arguments")
    return [s + ";" + OVERLAY.as_posix() if s == prior else s for s in cmd]


def baseline():
    sys.path.insert(0, str(FOUR))
    spec = importlib.util.spec_from_file_location("ec34_base_build", FOUR / "build.py")
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    if base.ROOT != FOUR or base.ENV != ENV:
        raise RuntimeError("Wrong base source or dependency tree")
    original = base.stage

    def stage(home, env, cmd, label):
        if home == BLE and label == "configure":
            cmd = configure_args(cmd)
        original(home, env, cmd, label)
        if home == BLE and label == "configure":
            config = (BLE / "build/zephyr/.config").read_text(encoding="utf8").splitlines()
            for setting in ("CONFIG_BT_PRIVACY=y", "CONFIG_BT_ID_MAX=2",
                            "CONFIG_BT_SETTINGS=y", "CONFIG_BT_RPA_TIMEOUT=900",
                            "CONFIG_BT_SMP_SC_PAIR_ONLY=y", "CONFIG_BT_SMP_ENFORCE_MITM=y",
                            "CONFIG_BT_SMP_MIN_ENC_KEY_SIZE=16"):
                if setting not in config:
                    raise RuntimeError("Missing BLE setting " + setting)

    base.stage = stage
    try:
        for kind in ("ble", "uni"):
            base.build(kind, configure=True, only_config=False)
    finally:
        base.stage = original


def summary(strict):
    output = GEN / "EC34-4in1"
    report = json.loads((output / "checks.json").read_text(encoding="utf8"))
    payload = (output / "EC34-4in1.uf2").read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    assert digest == report["sha256"] and len(payload) == report["bytes"]
    for key, folder in (("ble", "ble"), ("unifying", "uni")):
        app = (FOUR / folder / "build/zephyr/zmk.bin").read_bytes()
        assert hashlib.sha256(app).hexdigest() == report[key]["sha256"]
    assert b"EC34I/1 private=" in (BLE / "build/zephyr/zmk.bin").read_bytes()
    print("Combined UF2", output / "EC34-4in1.uf2", digest)
    print("Offline tests", GEN / "tests.log")
    print("Archive", GEN / "EC34-4in1.zip")
    if digest == REFERENCE:
        print("PASS: combined UF2 matches the V18 reference")
    else:
        message = "Combined UF2 differs from the reference SHA-256 " + REFERENCE
        if strict:
            raise SystemExit(message)
        print("WARNING:", message, flush=True)


def main():
    if not __debug__ or sys.flags.optimize or os.environ.get("PYTHONOPTIMIZE"):
        raise RuntimeError("Enable Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify installed dependencies only")
    parser.add_argument("--require-match", action="store_true", help="Fail on a different combined UF2")
    args = parser.parse_args()
    if any(c.isspace() or c in "$;" for c in str(TOP)):
        raise RuntimeError("Use a short checkout path without spaces, $ or semicolons")
    if OVERLAY.read_text(encoding="utf8").splitlines() != ["CONFIG_BT_PRIVACY=y", "CONFIG_BT_ID_MAX=2"]:
        raise RuntimeError("Unexpected privacy.conf")
    os.environ.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1",
                      EC34_BUILD_ENV=str(ENV), ZEPHYR_SDK_INSTALL_DIR=str(ENV / "zephyr-sdk-0.17.0"),
                      ZEPHYR_BASE=(ENV / "zephyr").as_posix(),
                      PYTHONPATH=os.pathsep.join([str(ENV / "pydeps"), str(TOP / "receiver-dev/bolt/testdeps")]))
    os.environ.pop("EC34_TOOLS", None)
    run(TOP / "setup_env.py", "--check")
    if args.check:
        return
    tmp = GEN / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    run(HERE / "test_probe.py")
    baseline()
    for name in ("build_probe.py", "build_uni.py", "check.py", "release_trial.py"):
        run(HERE / name)
    summary(args.require_match)


if __name__ == "__main__":
    main()
