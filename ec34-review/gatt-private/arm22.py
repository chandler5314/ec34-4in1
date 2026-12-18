"""Exercise the production V22 selector watchdog with synthetic BLE events."""
from delivery21 import once

def tests(src):
    marker='        uc.mem_write(b,bytes([1,1,local,0]))'
    src=once(src,marker,marker+'''
        if data.get("h22"):
            # Static assertions in health22.inc guard this exact ARM layout.
            uc.mem_write(b+20,struct.pack("<HHH",*data["radio22"]))
            uc.mem_write(b+28,bytes([data.get("state22",2)]))''')
    return src + _RUN


_RUN=r'''
assert "CONFIG_BT_GAP_AUTO_UPDATE_CONN_PARAMS=y" in cfg
assert "CONFIG_BT_GAP_PERIPHERAL_PREF_PARAMS=y" in cfg
assert "CONFIG_BT_CONN_PARAM_UPDATE_TIMEOUT=5000" in cfg
# Peer, not passkeys or link keys. The host supplies only reported timings.
def poll22(ms=0):
    advance21(ms)
    call("ec34_health22_poll")
    assert data["refs"]==0

def private22():
    cpu.mem_write(symbols["profiles"]+66,newtag+peer)
    ready18(1)
    select(3,2)
    for sym,value in {"ready":1,"current_mode":4,"switching":0,"pilot_limited":0,
                      "confirming":0,"waiting":0,"normal_peer":0}.items():r21_set(sym,value)
    data.update(h22=True,override=2,bond=peer,connected=1,wanted_slot=3,
                radio22=(12,0,400),keyboard_sub=True,media_sub=True,state22=2,
                level=4,notify=[],callbacks21=[],integration=False)
    call("ec34_health22_reset")

private22()
call("tx21_connected",CONN,0)
data["ticks21"]=0xfffffe00
before22=data["drop"]
# Vary whether the OTHER PC's USB is configured throughout the same live link.
for wired in (0,1,1,0,1,0):
    data["wired"]=wired
    assert call("get_selected_transport")==2
    poll22(1000)
    assert read("h22_stage")==5 and read("h22_sub")==3
    data["connected"]=0
    assert call("get_selected_transport")==0
    data["connected"]=1
    assert not data["notify"] and data["drop"]==before22
assert read("h22_restores")==1
def keep22():
    return call("ec34_keep22_schedule", CONN, BYTE + 32)

for params,ok in [((6,0,400),1),((24,30,600),1),((25,0,400),0),
                  ((5,0,400),0),((12,31,400),0),((12,0,601),0),((6,0,49),0)]:
    data["radio22"]=params
    assert keep22()==ok
data["radio22"]=(8,1,300)
poll22(1000)
assert (read("h22_int"),read("h22_lat"),read("h22_sup"))==(8,1,300)
assert read("h22_params")==1 and read("h22_keep")==2
# Missing optional media, idle periods or parameter changes cannot trigger a reset.
data["media_sub"]=False
poll22(90000)
assert read("h22_sub")==1 and read("h22_stage")==5
data["media_sub"]=True
poll22(1000)
assert read("h22_restores")==2 and data["drop"]==before22
data["radio22"]=(6,60,400)
for flag,val in (("ready",0),("switching",1),("current_mode",0),("waiting",1),
                 ("confirming",1),("pilot_limited",1),("p18_ready",0)):
    saved=read(flag)
    r21_set(flag,val)
    assert not keep22()
    poll22(60000)
    assert read("h22_stage")==0
    r21_set(flag,saved)
for flag,val in (("bond",None),("override",1),("level",3),("keyboard_sub",False),
                 ("state22",3),("force_id",0)):
    saved=data.get(flag)
    data[flag]=val
    assert not keep22()
    if flag=="force_id":del data[flag]
    else:data[flag]=saved
cpu.mem_write(symbols["profiles"]+66,oldtag+peer)
assert not keep22()
select(1,2)
poll22(60000)
assert data["drop"]==before22 and not read("h22_stage")
print("PASS V22 ARM shared receiver schedule, thresholds, USB changes on other host, idle/CCC and identity guards")

# Exercise the actual deferred handler in the linked Zephyr host. Intercept
# only its lower-level parameter submission and inspect the generated request.
def host221():
    original = bytes(cpu.mem_read(CONN,256))
    sent = []
    def submit(uc, addr, size, _):
        assert uc.reg_read(UC_ARM_REG_R0)==CONN
        sent.append(struct.unpack("<4H",uc.mem_read(uc.reg_read(UC_ARM_REG_R1),8)))
        uc.reg_write(UC_ARM_REG_R0, result & 0xffffffff)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def run(params, *, keep=False, track=True, rc=0, explicit=False):
        nonlocal result
        result=rc
        sent.clear()
        data["radio22"]=params
        before = (read("h22_keep"),read("h22_auto_count"),read("h22_auto_rc"))
        cpu.mem_write(CONN,bytes(256))
        cpu.mem_write(CONN+2,bytes([1,1]))
        cpu.mem_write(CONN+13,bytes([7]))
        if explicit:
            cpu.mem_write(CONN+4,struct.pack("<I",1<<13))
            cpu.mem_write(CONN+136,struct.pack("<2H",8,12))
            cpu.mem_write(CONN+144,struct.pack("<2H",4,400))
        call("deferred_work",CONN+64)
        expected=[] if keep else [(8,12,4,400) if explicit else (6,12,30,400)]
        assert sent==expected, (params,sent,expected)
        flags=struct.unpack("<I",cpu.mem_read(CONN+4,4))[0]
        assert flags==((1<<11) | (1<<12 if sent and not explicit and not rc else 0))
        counted=bool(sent) and not explicit and track
        assert read("h22_keep")==before[0]+int(keep)
        assert read("h22_auto_count")==before[1]+int(counted)
        assert read("h22_auto_rc")==((rc & 0xffffffff) if counted else before[2])
        assert data["refs"]==0

    result = 0
    addr=symbols["send_conn_le_param_update"] & ~1
    hook=cpu.hook_add(UC_HOOK_CODE,submit,None,addr,addr)
    try:
        private22()
        c548=(6,60,400)
        for wired in (0,1):
            data["wired"]=wired
            run(c548,keep=True)
        run((24,30,600),keep=True)
        for near in ((6,59,400),(6,61,400),(7,60,400),(24,60,400),(6,60,399),(6,60,401)):
            run(near)
        run((12,31,400),rc=-12)
        run(c548,explicit=True)
        data["level"]=3
        run(c548)
        data.update(level=4,keyboard_sub=False)
        run(c548)
        data.update(keyboard_sub=True,media_sub=False)
        run(c548,keep=True)
        # Ordinary BLE keeps ZMK defaults and never touches Bolt counters.
        for slot in range(3):
            select(slot,2)
            run(c548,track=False)
        assert data["drop"]==before22
    finally:
        cpu.hook_del(hook)
        cpu.mem_write(CONN,original)

host221()
print("PASS V22.1 ARM Zephyr deferred_work: C548 6/60/400, USB, neighbors, L4/CCC, ordinary slots, explicit request and local submit results")

private22()
data.update(ticks21=0xffffff00,level=1)
requests22=len(data["requests"])
poll22()
poll22(2999)
assert len(data["requests"])==requests22
poll22(1)
poll22(5000)
assert data["requests"][requests22:]==[4,4]
assert read("h22_stage")==2 and not read("h22_kicks")
data.update(level=4,keyboard_sub=False)
poll22(1000)
poll22(11999)
assert read("h22_stage")==3 and data["drop"]==before22
data["keyboard_sub"]=True
poll22(1)
assert read("h22_stage")==5 and data["drop"]==before22
# An endpoint event was missed. Refresh the route without any key input.
select(3,0)
poll22(1)
assert read("h22_stage")==4
poll22(2000)
assert read("h22_repairs")==1 and data["drop"]==before22
poll22(1000)
assert read("h22_stage")==5
data["keyboard_sub"]=False
poll22(1)
poll22(12000)
assert data["drop"]==before22+1 and read("h22_reason")==3
poll22(1000)
assert data["drop"]==before22+1
# Second connection: stale age from previous peer session must not carry.
r21_set("links",read("links")+1)
data.update(level=1,keyboard_sub=True)
poll22(1000)
poll22(14999)
assert data["drop"]==before22+1
poll22(1)
assert data["drop"]==before22+2 and read("h22_reason")==2
poll22(15000)
assert data["drop"]==before22+2 # second cooldown doubles
data.update(level=4)
poll22(1)
poll22(61000)
assert read("h22_stage")==5
print("PASS V22 ARM L4 retry, delayed keyboard CCC, missing route and controlled disconnect cooldown")

# The real sender and monitor interact. Only persistent failed submissions can
# request a controlled disconnect. A restored CCC must release old holds first.
call("tx21_connected",CONN,0)
call("tx21_security",CONN,4,0)
drain21()
data.update(notify=[])
payload22=bytes([0,0,4])+bytes(5)
# A burst delayed upstream of HOG must never get a new timestamp at enqueue.
at=data["ticks21"]
advance21(2000)
for _ in range(4):
    call("event22_begin",at)
    queue21(payload22)
    queue21(bytes(8))
    call("event22_end")
drain21()
assert not data["notify"] and read("event22_peak")>=2000
assert call("ec34_event22_tick")==data["ticks21"]
print("PASS V22 ARM delayed ZMK queue: expired burst dropped before notify")

def hold22(payload):
    queue21(payload)
    drain21()
    queue21(bytes(len(payload)))
    for delay in (0,10,20,40,80,300,600,1200):
        advance21(delay)
        data["tx_fault"]=-12
        drain21()
        assert "tx_fault" not in data

hold22(bytes([0xe9])+bytes(11))
data.update(media_sub=False)
poll22()
poll22(1000)
assert read("h22_stage")==5 and data["drop"]==before22+2
data.update(media_sub=True)
poll22()
drain21()
assert data["notify"][-1]==bytes(4)
data.update(notify=[])
hold22(payload22)
poll22()
assert read("h22_stage")==6
poll22(1000)
assert data["drop"]==before22+2  # no new negative evidence yet
advance21(980)
drain21(False)
poll22(20)  # valid probe, 20 ms in flight and no callback yet
assert data["drop"]==before22+2  # all-up in flight
drain21()
poll22(1)
assert read("h22_stage")==5 and data["notify"][-1]==bytes(7)
print("PASS V22 ARM media isolation, recovered release and no relink on old errors")
data.update(notify=[])
hold22(payload22)
assert call("ec34_tx22_failed")
poll22()
assert read("h22_stage")==6
advance21(1)
data["tx_fault"]=-12
drain21()
assert "tx_fault" not in data
poll22(998)
assert data["drop"]==before22+2
poll22(1)
assert data["drop"]==before22+3 and read("h22_reason")==6
call("ec34_media_closed",CONN,8)
call("tx21_connected",CONN,0)
data.update(keyboard_sub=False,media_sub=False)
poll22(1000)
drain21()
assert data["notify"]==[bytes([0,4])+bytes(5)]
data.update(keyboard_sub=True)
poll22(1000)
drain21()
assert data["notify"][-1]==bytes(7) and read("h22_stage")==5
assert len(data["notify"])==2 and data["refs"]==0
print("PASS V22 ARM sustained TX failure, controlled relink, delayed CCC, autonomous all-up and no replay")
'''
