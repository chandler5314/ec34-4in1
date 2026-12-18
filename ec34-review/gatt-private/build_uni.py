from pathlib import Path
import os, sys, subprocess, hashlib
root = Path(__file__).resolve().parent
sys.path.insert(0,str(root))
from check import BLE, HOST, SRC, BUILD_ENV, text, inventory, instrument

def run():
    if not __debug__: raise RuntimeError("Assertions required")
    uni=BLE.parent/"uni"
    out = uni/"build"
    gen = root / 'generated'
    gen.mkdir(exist_ok=True)
    assert not any(c.isspace() for c in str(gen))
    ninja=BUILD_ENV/'pydeps/bin/ninja.exe'
    build=text(out/'build.ninja')
    changes=root.parent/"uni-review-13"
    import led19
    files=[(uni/"config/tako_drivers/receiver/receiver.c", lambda _:led19.transform_uni(text(changes/"receiver.c"))+"\n"+text(root/"boot19_uni.inc")),
           (uni.parent/"common/modes.c",instrument.mode_worker)]
    for path, fn in files:
        target=gen/("uni_"+path.name)
        target.write_text(fn(text(path)),encoding='utf8',newline='\n')
        old=path.as_posix().replace(':','$:')
        new=target.as_posix().replace(':','$:')
        rows=build.splitlines(keepends=True)
        i,=[i for i,v in enumerate(rows) if v.startswith('build ') and 'C_COMPILER__' in v and (' '+old+' ') in v]
        rows[i]=rows[i].replace(old,new)
        j,=[j for j in range(i+1,i+12) if rows[j].startswith('  INCLUDES = ')]
        rows[j]=rows[j].replace('  INCLUDES = ','  INCLUDES = -I'+path.parent.as_posix()+' ',1)
        build=''.join(rows)
    desc=gen/'uni.ninja'
    desc.write_text(build,encoding='utf8',newline='\n')
    os.environ.update(ZEPHYR_BASE=(BUILD_ENV/'zephyr').as_posix(),PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(BUILD_ENV/'pydeps'),
                      TMP=str(uni/'tmp'),TEMP=str(uni/'tmp'))
    os.environ['PATH']=str(BUILD_ENV/'pydeps/bin')+os.pathsep+os.environ['PATH']
    log=gen/'uni.log'
    with log.open('w',encoding='utf8') as f:
        rc=subprocess.call([str(ninja),'-f',desc.as_posix(),'-j','6'],cwd=out,stdout=f,stderr=subprocess.STDOUT)
    if rc:
        print(*[line[:220] for line in text(log).splitlines() if 'error' in line or 'FAILED:' in line][-8:],sep='\n')
        raise SystemExit(rc)
    app=(out/"zephyr/zmk.bin").read_bytes()
    assert b"EC34D/5 same_try=" in app and b"EC34D/4 short=" in app
    assert b"EC34Q/1 rev=224" in app and b"ec34burst" in app and b"EC34Q/2 extra=" in app
    print("PASS Unifying V22.4 bounded idle rescue and warm rescan build",len(app),hashlib.sha256(app).hexdigest())
if __name__=="__main__":run()
