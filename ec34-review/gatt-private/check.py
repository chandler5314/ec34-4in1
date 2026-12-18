"""Offline check of the existing application ELF and test-only transformations.

Reading compile_commands.json never launches an arbitrary shell. The optional
--syntax option uses the pinned local ARM compiler as a syntax checker with
source from stdin, no object file, no build invocation, no source writes.
"""
import json, os, pathlib, struct, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
TOP = HERE.parents[1]
import os
BUILD_ENV = pathlib.Path(os.environ.get('EC34_BUILD_ENV', HERE.parent / 'build-env')).resolve()
BLE = TOP / 'receiver-dev/four/ble'
SRC = BLE / 'zmk/app/src'
HOST = BUILD_ENV / 'zephyr/subsys/bluetooth/host'
sys.path[:0] = [str(HERE), str(BUILD_ENV / 'pydeps')]
import instrument
from elftools.elf.elffile import ELFFile


def text(path):
    return path.read_text(encoding="utf8")


def inventory(elfpath):
    # Keep in sync with the project's independent test_gatt_services.py.
    assert '# CONFIG_BT_GATT_DYNAMIC_DB is not set' in text(elfpath.with_name('.config'))
    with elfpath.open('rb') as stream:
        elf = ELFFile(stream)
        assert elf.elfclass == 32 and elf.little_endian and elf['e_machine'] == 'EM_ARM'
        syms = {s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
        segs = [(s['p_vaddr'], s.data()) for s in elf.iter_segments()
                if s['p_type']=='PT_LOAD' and s['p_filesz']]

    def read(ptr,n):
        for start,b in segs:
            if start <= ptr and ptr+n <= start+len(b):
                return b[ptr-start:ptr-start+n]
        raise ValueError("Invalid segment")

    def uuid16(ptr):
        k,v = struct.unpack('<BxH', read(ptr,4))
        return v if k==0 else None

    assert 'bt_gatt_service_register' not in syms
    assert {'ec34_local_id', 'p18_prepare', 'ec34_show_mode', 'boot19_tick'} <= syms.keys()
    assert not {'ec34_repair_local_four','recovery_hold','usb_hold_start'}.intersection(syms)
    assert {'CONFIG_BT_PRIVACY=y','CONFIG_BT_ID_MAX=2','CONFIG_BT_SETTINGS=y',
            'CONFIG_BT_SMP_SC_PAIR_ONLY=y','CONFIG_BT_SMP_ENFORCE_MITM=y',
            'CONFIG_BT_SMP_MIN_ENC_KEY_SIZE=16'} <= set(text(elfpath.with_name('.config')).splitlines())
    handles = {}
    categories = []
    for row in range(syms['_bt_gatt_service_static_list_start'],syms['_bt_gatt_service_static_list_end'],8):
        tab, count = struct.unpack('<II',read(row,8))
        assert 0 < count < 255
        for i in range(count):
            typ,rd,wr,ptr,_,_ = struct.unpack('<IIIIHH',read(tab + i*20,20))
            h = len(handles)+1
            handles[h] = uuid16(typ)
            if h==30:
                assert handles[h]==0x2a4a and read(ptr,4)==bytes.fromhex("11010003")
            if i == 0:
                assert handles[h]==0x2800 and rd==syms['bt_gatt_attr_read_service']
                categories.append((h,h+count-1,uuid16(ptr)))
            if h in range(44,56,2):
                assert handles[h]==0x2803
                uuid,_,flags=struct.unpack('<IHB',read(ptr,7))
                num=(h-42)//2
                assert read(uuid,17)==bytes([2])+bytes.fromhex('6d0400201f01008000100000')+struct.pack('<I',0xfd720000+num)
                assert flags==(8 if num in (3,6) else 2)
            if h in (45,47):
                assert rd==syms['trial_header' if h==45 else 'trial_feature'] and wr==0
            if h in (51,53):
                assert rd==syms['trial_revision' if h==51 else 'trial_model'] and wr==0
            if h in (49,55):
                assert rd==0 and wr==syms['mode_write' if h==49 else 'trial_notice']
    assert categories == [(1,8,0x1801),(9,15,0x1800),(16,20,0x180f),
                          (21,27,0x180a),(28,42,0x1812),(43,55,0xfd72)], categories
    assert handles[27] == 0x2a50 and handles[32] == 0x2a4b and handles[35] == 0x2902
    assert [handles[h] for h in (37,38,39,40)] == [0x2803,0x2a4d,0x2902,0x2908]
    print('PASS static GATT service ranges', [(a,b,hex(u)) for a,b,u in categories])


def syntax(path, source):
    records = json.loads(text(BLE/'build/compile_commands.json'))
    row, = [e for e in records if pathlib.Path(e['file']).resolve()==path.resolve()]
    exe = BUILD_ENV/'zephyr-sdk-0.17.0/arm-zephyr-eabi/bin/arm-zephyr-eabi-gcc.exe'
    args = row['command'].split()
    assert pathlib.Path(args[0]).resolve()==exe.resolve()
    assert args[-4]=='-o' and args[-2]=='-c' and pathlib.Path(args[-1]).resolve()==path.resolve()
    flags = [f.replace(chr(92)+'"', '"') for f in args[1:-4]]
    assert not any(f.startswith(('-o','@','-fplugin','-save-temps','-M')) for f in flags)
    env = dict(os.environ,TMP=str(HERE),TEMP=str(HERE),TMPDIR=str(HERE))
    subprocess.run([str(exe), *flags, '-iquote',str(path.parent),'-fsyntax-only','-x','c','-'],
                   cwd=HERE,env=env,input=source.encode('utf8'),check=True)
    print('PASS in-memory ARM syntax:', path.name)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    inventory(BLE/'build/zephyr/zmk.elf')
    att = instrument.att_host(text(HOST/'att.c'))
    ble = instrument.zmk_ble(text(SRC/'ble.c'))
    audit = instrument.once(text(HERE/'audit.inc'),'#include "post.inc"',text(HERE/'post.inc'))
    for part,code in [('pilot',instrument.pilot(text(SRC/'pilot.inc'))),
                      ('audit',audit), ('pair',instrument.pair(text(SRC/'pair.inc')))]:
        ble = instrument.once(ble, '#include "' + part + '.inc"', code)
    hooks = [l.strip() for l in att.splitlines() if l.strip().startswith('ec34_audit_')]
    assert len(hooks)==10, hooks
    assert all(x in ('ec34_audit_method(conn, hdr->code, 0);',
                     'ec34_audit_method(chan->chan.chan.conn, req, err);',
                     'ec34_audit_local(conn, handle);', 'ec34_audit_local(data->conn, handle);',
                     'ec34_audit_local(chan->chan.chan.conn, handle);') for x in hooks)
    assert all(x not in audit for x in ('net_buf','->data','bt_conn_get_dst','bt_addr','bt_unpair',
                                       'settings_save','bt_conn_disconnect','printk(', 'LOG_'))
    print('PASS pre/post constrained hooks and no audit payload/address API')
    if '--syntax' in sys.argv:
        syntax(HOST/'att.c',att)
        syntax(SRC/'ble.c',ble)


if __name__ == '__main__':
    main()

