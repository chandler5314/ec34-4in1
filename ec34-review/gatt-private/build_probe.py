"""Link the V22.2 BLE application after the base configuration step.
Use build.py in the repository root to build and test both applications.
"""
from pathlib import Path
import os, sys, subprocess, hashlib
root = Path(__file__).resolve().parent
sys.path.insert(0,str(root))
from check import BLE, HOST, SRC, BUILD_ENV, text, inventory, instrument

def run():
    if not __debug__: raise RuntimeError("Assertions required")
    out = BLE/"build"
    gen = root / 'generated'
    gen.mkdir(exist_ok=True)
    assert not any(c.isspace() for c in str(gen))
    assert hashlib.sha256((BLE/'pilot.inc').read_bytes()).digest()==hashlib.sha256((SRC/'pilot.inc').read_bytes()).digest()
    ninja=BUILD_ENV/'pydeps/bin/ninja.exe'
    build=text(out/'build.ninja')
    import led19, delivery21, reconnect21, health22
    files=[(BLE/"config/tako_drivers/bt_status_led/bt_status_led.c",led19.transform_ble),(HOST/'att.c',instrument.att_host),(SRC/'ble.c',lambda s:delivery21.ble(reconnect21.ble(instrument.zmk_ble(s)))),
           (SRC/'hog.c',lambda s:delivery21.hog(instrument.hog(s))),
           (SRC/'endpoints.c',delivery21.endpoints),
           (SRC/'physical_layouts.c',health22.layouts),
           (BLE.parent/'common/modes.c',lambda s:health22.worker(reconnect21.mode_worker(instrument.mode_worker(s)))),
           (HOST/'conn.c',health22.host)]
    for path, fn in files:
        target=gen/path.name
        source=fn(text(path))
        if path==SRC/'ble.c': source=health22.ble(source)
        target.write_text(source,encoding='utf8',newline='\n')
        old=path.as_posix().replace(':','$:')
        new=target.as_posix().replace(':','$:')
        rows=build.splitlines(keepends=True)
        i,=[i for i,v in enumerate(rows) if v.startswith('build ') and 'C_COMPILER__' in v and (' '+old+' ') in v]
        rows[i]=rows[i].replace(old,new)
        j,=[j for j in range(i+1,i+12) if rows[j].startswith('  INCLUDES = ')]
        rows[j]=rows[j].replace('  INCLUDES = ','  INCLUDES = -I'+path.parent.as_posix()+' ',1)
        build=''.join(rows)
    for name,fn in [('pilot',lambda s:reconnect21.pilot(instrument.pilot(s))),('pair',lambda s:health22.pair(instrument.pair(s)))]:
        (gen/(name+'.inc')).write_text(fn(text(SRC/(name+'.inc'))),encoding='utf8',newline='\n')
    (gen/'audit.inc').write_bytes((root/'audit.inc').read_bytes())
    (gen/'post.inc').write_bytes((root/'post.inc').read_bytes())
    desc=gen/'probe.ninja'
    desc.write_text(build,encoding='utf8',newline='\n')
    os.environ.update(ZEPHYR_BASE=(BUILD_ENV/'zephyr').as_posix(),PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(BUILD_ENV/'pydeps'),
                      TMP=str(BLE/'tmp'),TEMP=str(BLE/'tmp'))
    os.environ['PATH']=str(BUILD_ENV/'pydeps/bin')+os.pathsep+os.environ['PATH']
    log=gen/'build.log'
    with log.open('w',encoding='utf8') as f:
        rc=subprocess.call([str(ninja),'-f',desc.as_posix(),'-j','6'],cwd=out,stdout=f,stderr=subprocess.STDOUT)
    if rc:
        print(*[line[:220] for line in text(log).splitlines() if 'error' in line or 'FAILED:' in line][-8:],sep='\n')
        raise SystemExit(rc)
    inventory(out/'zephyr/zmk.elf')
    app=(out/'zephyr/zmk.bin').read_bytes()
    assert b'EC34A/1 mtu=' in app and b'ec34att' in app
    assert b'EC34P/1 n=' in app and b'ec34post' in app
    assert b'EC34H/1 ' in app and b'ec34health' in app
    assert app.count(b'rev=222') == 3 and b'auto=%u rc_auto=%d' in app
    print('PASS local ATT diagnostics',len(app),hashlib.sha256(app).hexdigest())
if __name__=='__main__':run()
