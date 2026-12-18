"""Build the EC34 V22.4 release in a prepared Windows checkout."""
from pathlib import Path
import argparse,hashlib,json,os,subprocess,sys
d=Path(__file__).resolve().parent
root=d.parents[1]
four=root/"receiver-dev/four"
env=Path(os.environ.get("EC34_BUILD_ENV",root/"ec34-review/build-env")).resolve()
reference="5d85475e96248696aec552580a03692c24dad0a1ff809908a48591edd1ac05a0"

def run(script,*a):
    subprocess.run([sys.executable,"-B","-u",str(script),*map(str,a)],cwd=root,check=True)

def main():
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):raise RuntimeError("Enable assertions")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--require-match",action="store_true")
    p.add_argument("--verify-only",action="store_true",help="Run tests on existing EC34 ELF images")
    a=p.parse_args()
    if any(c.isspace() or c in "$;" for c in str(root)):raise RuntimeError("Select a short plain checkout path")
    os.environ.update(EC34_BUILD_ENV=str(env),PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",ZEPHYR_BASE=(env/"zephyr").as_posix(),
        ZEPHYR_SDK_INSTALL_DIR=str(env/"zephyr-sdk-0.17.0"),
        PYTHONPATH=os.pathsep.join([str(env/"pydeps"),os.environ.get("EC34_TESTDEPS",str(root/"receiver-dev/bolt/testdeps"))]))
    if not a.verify_only:
        for app in ("ble","uni"):run(four/"build.py","--only",app)
        for name in ("build_probe.py","build_uni.py"):run(d/name)
    for name in ("test_boot19.py","test_led19_elf.py","test_gesture19.py","test_ble19.py"):
        run(four/name,four)
    run(d/"test_led20.py")
    run(d/"test_scan20.py")
    run(d/"test_tx21.py")
    run(d/"release_trial.py")
    out=d/"generated/EC34-4in1"
    data=(out/"EC34-4in1.uf2").read_bytes()
    meta=json.loads((out/"checks.json").read_text(encoding="utf8"))
    sha=hashlib.sha256(data).hexdigest()
    assert len(data)==meta['bytes'] and sha==meta['sha256']
    for k,name in [('ble','ble'),('unifying','uni')]:
        assert meta[k]['sha256']==hashlib.sha256((four/name/'build/zephyr/zmk.bin').read_bytes()).hexdigest()
    print("Combined UF2",out/"EC34-4in1.uf2",sha)
    release = root/"firmware"/"EC34-4in1.uf2"
    same = release.is_file() and data == release.read_bytes()
    print(f"UF2 byte-for-byte match with firmware/EC34-4in1.uf2: {same} ({len(data)} bytes)", flush=True)
    if not same and (a.require_match or sha == reference):
        raise SystemExit("Published UF2 missing or different from the release build")
    if sha!=reference:
        print("WARNING: image differs from the V22.4 release reference")
        if a.require_match:raise SystemExit(1)
if __name__=="__main__":main()
