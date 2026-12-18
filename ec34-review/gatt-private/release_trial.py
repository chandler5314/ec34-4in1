"""V21.1 BLE identity, HID reports, mode indication and Unifying tests.
The published fifth build still has a different service layout and test file.
"""
from pathlib import Path
import sys
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from check import BLE,text,inventory
from instrument import once
from trial_output import load_package, verify_archive
package=load_package()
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
assert call("trial_notice", CONN, 0, BYTE, 1, 0, 0) == 0xfffffffd
assert read("writes")==0 and read("mode_reads")==0''')
src=once(src,'assert call("mode_read", CONN, 0, BYTE, 1, 0) == 1 and bytes(cpu.mem_read(BYTE, 1)) == bytes([2])',
         '''assert read("mode_reads")==0 and read("writes")==1
assert call("trial_notice", CONN, 0, BYTE, 1, 0, 0) == 0xfffffffd
assert read("writes")==1
print("PASS: public EC34 revision/model, prefix, write-only mode and unpaired notice denial")''')
src=once(src,"mode read/write and specific","prefix reads, mode write and specific")
src=once(src,'for function in ("bt_conn_index",','for function in ("bt_unpair","bt_conn_index",')
src=once(src,'    if name == "bt_conn_index":','''    if name=="bt_unpair":
        assert data.get("recover") and a==0 and bytes(uc.mem_read(b,7))==peer and peer!=bytes(7)
        data["unpairs"]+=1
        result=data["unpair_error"]
        if result==0:data["bond"]=None
    elif name == "bt_conn_index":''')
src=once(src,'        if path == b"ble/profiles/3":','''        if data.get("recover"):
            assert path==b"ble/profiles/3" and value==bytes(22) and data["bond"] is None
            data["clears"]+=1
        elif path == b"ble/profiles/3":''')
src=once(src,'    elif name == "bt_conn_lookup_addr_le":','''    elif name=="bt_conn_lookup_addr_le" and data.get("recover"):
        assert a==0 and bytes(uc.mem_read(b,7))==peer
        if data["linked"]:
            data["refs"]+=1
            result=CONN
    elif name == "bt_conn_lookup_addr_le":''')
src=once(src,'peer = bytes(cpu.mem_read(DST, 7))','''peer = bytes(cpu.mem_read(DST, 7))
old_writes=read("writes")
data["level"]=3
assert hint(byte=0)!=1 and not read("status_updates")
data["level"]=4
assert hint(byte=0,offset=1)!=1 and not read("status_updates")
assert hint(byte=0,length=2)!=1 and not read("status_updates")
assert hint(byte=0)==1 and read("status_updates")==1 and not read("mode_err")
assert read("writes")==old_writes and read("completions")==1
print("PASS: separate selected L4 status, length, offset and L3 denial")
def notice(conn=CONN,n=4,off=0,flags=0):
    return call("trial_notice",conn,0,BYTE,n,off,flags)
data.update(level=4,bond=None)
assert notice()==0xfffffffd
data.update(level=3,bond=peer)
assert notice()==0xfffffffd
data.update(level=4,override=1)
assert notice()==0xfffffffd
data.update(override=2)
assert notice(OTHER)==0xfffffffd
for flag in (1,2,4):assert notice(flags=flag)==0xfffffffd
assert notice(off=1)==0xfffffff9
assert notice(n=0)==0xfffffff3 and notice(n=5)==0xfffffff3 and notice(n=3)==0xfffffff3
assert read("notices")==0 and notice(n=4)==4
assert read("notices")==1 and read("notice_size")==4
assert notice()==0xfffffffd
assert hint(byte=1)==1 and notice()==4
assert hint(byte=0)==1
call("pilot_reset",CONN)
assert notice()==0xfffffffd and read("notices")==2 and read("notice_size")==4
assert read("writes")==old_writes and read("completions")==1
print("PASS: sixth notice gated by live L4, bond, route and status, flags and length limits, one per status, reset")
def visit(op,handle,err=0):
    call("ec34_audit_method",CONN,op,0)
    call("ec34_audit_local",CONN,handle)
    if err:call("ec34_audit_method",CONN,op,err)
assert read('post_methods')==0
data.update(bond=None,level=4)
visit(10,32)
data.update(bond=peer,level=3)
visit(10,32)
assert read('post_methods')==0
data['level']=4
for h in (27,30,32,36,40):visit(10,h)
visit(18,35)
visit(18,49)
visit(18,55,6)
visit(8,55,10)
assert (read("post_methods"),read("post_errors"),read("post_end"))==(9,1,1)
assert (read("post_err"),read("post_err_h"),read("post_err_op"))==(6,55,18)
assert (read("post_dis"),read("post_map"),read("post_info"),read("post_refs"))==(4,1,1,3)
assert (read("post_ccc"),read("post_fd_write"))==(1,36)
print("PASS: actual linked ATT L4 counters, denial on L3 and missing bond, CCC, discovery terminator")''')
src=once(src,'        assert opts & 0x4000b == (3 if limited else 0x4000b), hex(opts)', '''        row=bytes(uc.mem_read(symbols["profiles"]+3*22,22))
        bound=slot==3 and row[:10]==b"EC34 FD72"+bytes(1) and row[15:]!=bytes(7)
        full=limited or bound
        if opts & 16:
            assert opts==51 and bound and not limited and row[15:]==data["bond"]
            assert struct.unpack("<II",uc.mem_read(a+8,8))==(48,80)
            dest=struct.unpack("<I",uc.mem_read(a+16,4))[0]
            assert bytes(uc.mem_read(dest,7))==row[15:] and not b
            assert not uc.reg_read(UC_ARM_REG_R2) and not uc.reg_read(UC_ARM_REG_R3)
            assert bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_SP),4))==bytes(4)
            data["dir"]=data.get("dir",0)+1
            uc.reg_write(UC_ARM_REG_R0,data.pop("dir_error",0)&0xffffffff)
            uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
            return
        assert opts & 0x4000b == (3 if full else 0x4000b), hex(opts)''')
src=once(src,"list_type = 3 if limited else 2", "list_type = 3 if full else 2")
assert src.count("        if limited:")==2
src=src.replace("        if limited:","        if full:")
src=once(src,'        if full:\n            local =', '''        if bound:
            assert not limited
            assert list(fields)==[1,0x19,3,0x16] and fields[1]==bytes([4])
            assert sum(2+len(v) for v in fields.values())==29
            assert fields.pop(0x16)==bytes.fromhex("72 fd 10 01 01 5e 61 01 01 00")
            assert rsp and count in (1,2)
            blocks=[]
            for i in range(count):
                kind,size,ptr=struct.unpack("<BB2xI",uc.mem_read(rsp+8*i,8))
                blocks.append((kind,bytes(uc.mem_read(ptr,size))))
            assert blocks[0][0]==9 and len(blocks[0][1]) in range(1,18)
            assert count==1 or blocks[1][0]==10
            assert sum(2+len(v) for k,v in blocks)<=31
        elif full:
            local =''')
src=once(src,'bytes([5 if limited else 6])','bytes([5 if limited else 4 if bound else 6])')
src=once(src,'((48, 80) if limited else (160, 240))','((48, 80) if full else (160, 240))')
src+="""

assert not read("pilot_limited")
data.update(expect_limited=False,connected=0,bond=peer)
assert call("apply_ble",4)==0 and data["starts"][-1]==3
assert read("direct_now")==1 and data["dir"]==1
assert call("apply_ble",4)==0 and read("direct_now")==0 and data["dir"]==1
data["dir_error"]=-12
assert call("apply_ble",4)==0 and read("direct_now")==0 and read("direct_err")==0xfffffff4
assert data["starts"][-2:]==[3,3] and data["dir"]==2
assert call("apply_ble",4)==0 and read("direct_now")==1 and data["dir"]==3
assert not read("pilot_limited")
assert call("apply_ble",2)==0
data.update(bond=None)
assert call("apply_ble",4)==0 and read("direct_now")==0 and data["dir"]==3
assert call("apply_ble",2)==0
print("PASS: saved slot directed reconnect with controller RPA, manual general response, missing bond and controller fallback")
"""
src+='''
for begin,end,ok in [(0,8000,0),(10,6009,0),(10,6010,1),(10,12010,1),(10,12011,0),
                     (120000,127000,0),(15000,1,0),(55,8055,1)]:
    assert call("recovery_hold",begin,end)==ok
data.update(override=1,level=1,linked=False,bond=peer,recover=True,unpairs=0,clears=0,unpair_error=0)
base=symbols["profiles"]
target=base+3*22
def recover(): return call("ec34_repair_local_four")
def setv(n,v):cpu.mem_write(symbols[n],int(v).to_bytes(4,"little"))
setv("completions",1)
assert recover()!=0
setv("completions",0)
data["override"]=2
assert recover()!=0
data["override"]=1
before=bytes(cpu.mem_read(target,22))
for entry in (bytes(22),bytes(15)+peer,before[:15]+bytes(7),before[:15]+bytes([255])*7):
    cpu.mem_write(target,entry)
    assert recover()!=0
cpu.mem_write(target,before)
backup=bytes(cpu.mem_read(base,22))
cpu.mem_write(base,bytes(15)+peer)
assert recover()!=0
cpu.mem_write(base,backup)
data["linked"]=True
assert recover()!=0
assert not data["unpairs"] and not data["clears"]
data.update(linked=False,unpair_error=-5)
assert recover()!=0 and data["unpairs"]==1 and data["clears"]==0
data.update(unpair_error=0,save_error=-28)
assert recover()!=0 and data["unpairs"]==2 and data["clears"]==1
assert bytes(cpu.mem_read(target,22))==before
data.update(save_error=0)
old=bytes(cpu.mem_read(base,5*22))
assert recover()==0 and data["unpairs"]==2 and data["clears"]==2
assert bytes(cpu.mem_read(base,5*22))==old[:66]+bytes(22)+old[88:]
assert recover()!=0 and data["unpairs"]==2
print("PASS: deliberate hold, slot marker, wildcard, duplicates, connected, unpair/storage errors and single-slot recovery")
'''
import slot4_hid15
src=slot4_hid15.tests(src)
import profile18
src=profile18.tests(src)
import reconnect21, arm21
src=arm21.tests(reconnect21.tests(src))
src=src[:src.index('for begin,end,ok in [(0,8000,0)')]
src+="assert not {'ec34_repair_local_four','recovery_hold','usb_hold_start'}.intersection(symbols)\n"
src=src.replace('"p18_size","bt_unpair","bt_conn_index"', '"p18_size","bt_conn_index"').replace("Fn+4 retries","Fn+2 retries")

adapted=here/'generated/test_trial_arm.py'
adapted.write_text(src,'utf8')
uni_src=text(here.parent/"uni-review-13"/"test_arm.py")
uni_src=once(uni_src,"ROOT = Path(__file__).resolve().parent",'ROOT = Path(__file__).resolve().parents[3] / "receiver-dev/four/uni"')
uni_test=here/"generated/test_trial_uni.py"
uni_test.write_text(uni_src,"utf8")
base=package.simulate
def simulate(tests):
    assert len(tests)==10
    overlays={"ble/test_arm.py":adapted, "uni/test_arm.py":uni_test,
              "test_switch.py":here/"test_switch_v19.py"}
    assert all(tests.count(name)==1 for name in overlays)
    relative={name:"../../"+path.relative_to(here.parents[1]).as_posix()
              for name,path in overlays.items()}
    return base([relative.get(t,t) for t in tests])
package.simulate=simulate
package.release()
verify_archive()



