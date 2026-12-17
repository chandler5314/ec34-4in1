"""Local reconnect build. Check authenticated-link notifications and advertising.
The published fifth build still has a different service layout and test file.
"""
from pathlib import Path
import sys
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from check import BLE,text,inventory
from instrument import once
sys.path.insert(0,str(BLE.parent))
from trial_output import load_package
package = load_package()
assert package.ROOT==BLE.parent
inventory(BLE/'build/zephyr/zmk.elf')
src=text(BLE/'test_arm.py')
src=once(src,'ROOT = Path(__file__).resolve().parent','ROOT = Path(__file__).resolve().parents[3] / "receiver-dev/four/ble"')
src=once(src,'symbols["attr_zz_ec34_mode"] + 40','symbols["attr_zz_ec34_mode"] + 120')
src=once(src,'''assert call("mode_read", CONN, 0, BYTE, 1, 0) == 1 and read("mode_reads") == 1
assert bytes(cpu.mem_read(BYTE, 1)) == bytes([0])''','''assert 'mode_read' not in symbols
for n in range(1,7):
    v = symbols["attr_zz_ec34_mode"] + 40*n
    assert (call("bt_gatt_check_perm", CONN, v, 0x12a)==0)==(n in (3,6))
    assert (call("bt_gatt_check_perm", CONN, v, 0x15)==0)==(n not in (3,6))
for cb, public in (("trial_revision",bytes([1,0])),("trial_model",b"EC34")):
    for offset in range(len(public)+1):
        cpu.mem_write(BYTE,bytes([0xee])*8)
        assert call(cb,CONN,0,BYTE,8,offset)==len(public)-offset
        assert bytes(cpu.mem_read(BYTE,8))==public[offset:]+bytes([0xee])*(8-len(public)+offset)
    assert call(cb,CONN,0,BYTE,1,len(public)+1)==0xfffffff9
assert call("trial_header", CONN, 0, BYTE, 7, 0) == 2
assert bytes(cpu.mem_read(BYTE,2))==bytes([0x10,1])
assert call("trial_header", CONN, 0, BYTE, 7, 1)==1 and cpu.mem_read(BYTE,1)[0]==1
assert call("trial_header", CONN, 0, BYTE, 7, 2)==0
assert call("trial_header", CONN, 0, BYTE, 7, 3)==0xfffffff9
assert call("trial_feature", CONN, 0, BYTE, 7, 0)==1 and cpu.mem_read(BYTE,1)[0]==1
assert call("trial_feature", CONN, 0, BYTE, 7, 2)==0xfffffff9
assert read("hint_peer")==0
data["level"]=1
call("ec34_bolt_arm",1)
for cb in ("trial_header","trial_feature","trial_model","trial_revision"):
    assert hint(byte=1)!=1 and read("hint_peer")==0
    assert call(cb,CONN,0,BYTE,8,0) in (1,2,4)
assert hint(OTHER,byte=1)!=1 and read("hint_peer")==0
assert hint(byte=0)!=1 and hint(byte=3)!=1 and read("mode_kind")==3
assert hint(byte=1)==1 and read("mode_kind")==1 and not read("accepted")
assert pair(auth=0x05)!=0
call("pilot_reset",CONN)
assert hint(byte=1)!=1 and not read("hint_peer")
call("ec34_bolt_arm",0)
cpu.mem_write(symbols["writes"],bytes(4))
data["level"]=4
print("PASS: physical window, four reads on same link, reset and SC protection")
assert call("trial_unavailable_write", CONN, 0, BYTE, 1, 0, 0) == 0xfffffffa
assert read("writes")==0 and read("mode_reads")==0''')
src=once(src,'assert call("mode_read", CONN, 0, BYTE, 1, 0) == 1 and bytes(cpu.mem_read(BYTE, 1)) == bytes([2])',
         '''assert read("mode_reads")==0 and read("writes")==1
assert call("trial_unavailable_write", CONN, 0, BYTE, 1, 0, 0) == 0xfffffffa
assert read("writes")==1
print("PASS: public EC34 revision/model, prefix, write-only mode and unsupported extra write")''')
src=once(src,"mode read/write and specific","prefix reads, mode write and specific")
src=once(src,'peer = bytes(cpu.mem_read(DST, 7))','''peer = bytes(cpu.mem_read(DST, 7))
old_writes=read("writes")
data["level"]=3
assert hint(byte=0)!=1 and not read("status_updates")
data["level"]=4
assert hint(byte=0,offset=1)!=1 and not read("status_updates")
assert hint(byte=0,length=2)!=1 and not read("status_updates")
assert hint(byte=0)==1 and read("status_updates")==1 and not read("mode_err")
assert read("writes")==old_writes and read("completions")==1
print("PASS: separate selected L4 status, length, offset and L3 denial")''')
src=once(src,'        assert opts & 0x4000b == (3 if limited else 0x4000b), hex(opts)', '''        row=bytes(uc.mem_read(symbols["profiles"]+3*22,22))
        bound=slot==3 and row[:10]==b"EC34 FD72"+bytes(1) and row[15:]!=bytes(7)
        full=limited or bound
        assert opts & 0x4000b == (3 if full else 0x4000b), hex(opts)''')
src=once(src,"list_type = 3 if limited else 2", "list_type = 3 if full else 2")
assert src.count("        if limited:")==2
src=src.replace("        if limited:","        if full:")
src+="""
assert not read("pilot_limited")
data.update(expect_limited=False,connected=0,bond=peer)
assert call("apply_ble",4)==0 and data["starts"][-1]==3
assert not read("pilot_limited")
assert call("apply_ble",2)==0
assert "ec34_repair_local_four" not in symbols
print("PASS: saved slot reconnect response, normal flags/timing and no recovery gesture")
"""
adapted=here/'generated/test_trial_arm.py'
adapted.write_text(src,'utf8')
base=package.simulate
def simulate(tests):
    assert tests.count('ble/test_arm.py')==1 and len(tests)==10
    return base([('../../'+adapted.relative_to(here.parents[1]).as_posix()) if t=='ble/test_arm.py' else t for t in tests])
package.simulate=simulate
package.release()
from trial_output import verify_archive
verify_archive()
