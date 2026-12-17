"""Build a single EC34 firmware. Never copy the two internal images to a board."""
from pathlib import Path
import argparse, os, subprocess, sys, shutil, hashlib
ROOT=Path(__file__).resolve().parent
ENV=Path(os.environ.get("EC34_BUILD_ENV",ROOT.parents[1]/"ec34-review/build-env")).resolve()
SDK=Path(os.environ.get("ZEPHYR_SDK_INSTALL_DIR", ENV/"zephyr-sdk-0.17.0")).resolve()
os.environ["ZEPHYR_SDK_INSTALL_DIR"]=str(SDK)
sys.path.insert(0,str(ENV/"pydeps"))
cmake=ENV/"pydeps/cmake/data/bin/cmake.exe"

def stage(home,env,cmd,label):
    print(home.name,label,flush=True)
    log=home/(label+'.log')
    with log.open('w',encoding='utf8') as f:
        rc=subprocess.run(cmd,env=env,cwd=home,stdout=f,stderr=subprocess.STDOUT).returncode
    lines=log.read_text('utf8',errors='replace').splitlines()
    if rc:
        print('\n'.join(l[:280] for l in lines if any(k in l for k in ('error:', 'undefined reference','FAILED:', 'error: aborting','CMake Error')))[-1800:])
        print('\n'.join(l[:220] for l in lines[-12:]))
        raise SystemExit(rc)
    print('\n'.join(l[:200] for l in lines[-8:]),flush=True)

def build(kind,configure,only_config):
    home=ROOT/kind
    cfg=home/'config'
    tmp=home/'tmp'
    tmp.mkdir(exist_ok=True)
    env=os.environ.copy()
    env.update(PYTHONPATH=str(ENV/'pydeps'),PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',
               TMP=str(tmp),TEMP=str(tmp),ZEPHYR_BASE=(ENV/'zephyr').as_posix(),
               ZEPHYR_SDK_INSTALL_DIR=SDK.as_posix(),ZEPHYR_TOOLCHAIN_VARIANT='zephyr')
    env['PATH']=os.pathsep.join((str(cmake.parent),str(ENV/'pydeps/bin'),str(Path(sys.executable).parent),env['PATH']))
    app=ENV/'zmk/app'
    extra=[cfg/'tako_drivers']
    dt=[cfg/'layout.overlay']
    opts=[]
    if kind=='ble':
        from ble.prepare import patch_app
        target=home/'zmk/app'
        if not target.exists(): shutil.copytree(app,target)
        patch_app(app,target,home)
        app=target
        opts.append('-DEXTRA_CONF_FILE='+(cfg/'bolt.conf').as_posix())
        dt.insert(0,cfg/'bolt.overlay')
    else:
        extra.append(ROOT.parent/'nordic-esb')
    mods=';'.join(f.parent.parent.as_posix() for f in sorted((ENV/'modules').glob('**/zephyr/module.yml')))
    out=home/'build'
    if configure or not (out/'build.ninja').exists() or only_config:
        cmd=[str(cmake),'-G','Ninja','-S',app.as_posix(),'-B',out.as_posix(),
             '-DBOARD=nice_nano//zmk','-DSHIELD=tako_left',
             '-DZephyr_DIR='+(ENV/'zephyr/share/zephyr-package/cmake').as_posix(),
             '-DPYTHON_EXECUTABLE='+Path(sys.executable).as_posix(),
             '-DUSER_CACHE_DIR='+(home/'cache').as_posix(),
             '-DZEPHYR_MODULES='+mods,'-DZMK_CONFIG='+cfg.as_posix(),
             '-DZMK_EXTRA_MODULES='+';'.join(f.as_posix() for f in extra),
             '-DEXTRA_DTC_OVERLAY_FILE='+';'.join(f.as_posix() for f in dt),
             '-DBUILD_VERSION=10ba6d0cb38b',*opts]
        stage(home,env,cmd,'configure')
    if only_config: return
    stage(home,env,[str(cmake),'--build',str(out),'-j','8'],'compile')
    image=(out/'zephyr/zmk.bin').read_bytes()
    print(kind,'internal bin',len(image),hashlib.sha256(image).hexdigest(),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--only',choices=['ble','uni'])
    p.add_argument('--resume',action='store_true')
    p.add_argument('--configure-only',action='store_true')
    p.add_argument('--verify-only',action='store_true')
    a=p.parse_args()
    if not a.verify_only:
        for kind in ([a.only] if a.only else ['ble','uni']):
            build(kind,not a.resume,a.configure_only)
    if not (a.only or a.configure_only):
        from package import release
        release()
