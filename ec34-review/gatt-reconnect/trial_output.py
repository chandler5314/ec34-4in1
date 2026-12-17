"""Reuse the repository packager, keeping experimental outputs under generated/."""
from pathlib import Path
import importlib.util
import zipfile

HERE = Path(__file__).resolve().parent
TOP = HERE.parents[1]
GEN = HERE / "generated"
STATUS = TOP / "firmware/read-status.ps1"


def prepare(source):
    """Keep merge, chip limits, UF2 validation, test and license logic intact."""
    for old, new, count in [
        ("ROOT=Path(__file__).resolve().parent\n",
         'ROOT=Path(__file__).resolve().parents[3]/"receiver-dev/four"\n', 1),
        ('OUT=ROOT/"EC34-4in1"', 'OUT=Path(__file__).resolve().parent/"EC34-4in1"', 1),
        ('(ROOT/"tests.log")', '(OUT.parent/"tests.log")', 1),
        ('(ROOT/f).read_bytes()',
         '((ROOT.parents[1]/"firmware" if f=="read-status.ps1" else ROOT)/f).read_bytes()', 1),
        ('archive=ROOT/"EC34-4in1.zip"', 'archive=OUT.parent/"EC34-4in1.zip"', 1),
        ('f.relative_to(ROOT)', 'f.relative_to(OUT.parent)', 2),
    ]:
        if source.count(old) != count:
            raise ValueError(f"Incompatible base package.py. Review {old!r}")
        source = source.replace(old, new)
    return source


def load_package():
    if not __debug__:
        raise RuntimeError("Assertions required")
    if not STATUS.is_file() or not STATUS.stat().st_size:
        raise FileNotFoundError("Missing firmware/read-status.ps1")
    if not GEN.is_dir():
        raise RuntimeError("Run build_probe.py first.")
    source = (TOP / "receiver-dev/four/package.py").read_text(encoding="utf8")
    path = GEN / "package_trial.py"
    path.write_text(prepare(source), encoding="utf8", newline="\n")
    spec = importlib.util.spec_from_file_location("package_trial", path)
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    assert package.ROOT == TOP / "receiver-dev/four"
    assert package.OUT == GEN / "EC34-4in1"
    return package


def verify_archive():
    with zipfile.ZipFile(GEN / "EC34-4in1.zip") as archive:
        name = "EC34-4in1/read-status.ps1"
        assert [s for s in archive.namelist() if s.lower().endswith(".ps1") and
                Path(s).name.lower() == "read-status.ps1"] == [name]
        assert archive.read(name) == STATUS.read_bytes() == (GEN / name).read_bytes()
    print("PASS ZIP includes firmware/read-status.ps1")
