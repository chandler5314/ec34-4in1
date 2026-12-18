"""Test the final linked keyboard and consumer queue and completion paths."""
from delivery21 import once


def tests(src):
    src=once(src,'    elif name == "bt_gatt_is_subscribed":','''    elif name == "k_work_schedule":
        assert a == symbols["tx21_work"]
    elif name == "bt_gatt_is_subscribed" and b==symbols["attr_hog_svc"]+6*20:
        assert a==CONN and uc.reg_read(UC_ARM_REG_R2)==1
        result=int(data.get("keyboard_sub",True))
    elif name == "bt_gatt_is_subscribed":''')
    src=once(src,'"bt_gatt_is_subscribed", "bt_gatt_notify_cb"):', '"bt_gatt_is_subscribed", "bt_gatt_notify_cb", "k_work_schedule"):')
    a='        data["notify"].append(bytes(uc.mem_read(ptr, length)))'
    src=once(src,a,'''        if data["wanted_slot"]==3:
            cb, token = struct.unpack("<II",uc.mem_read(b+16,8))
            assert cb == symbols["tx21_done"]|1 and token and length in (7,4)
            assert token%2 == int(length==4)
            attr = struct.unpack("<I",uc.mem_read(b+4,4))[0]
            assert attr == symbols["attr_hog_svc"]+(9 if length==4 else 5)*20
            result = data.pop("tx_fault",0)
            if not result: data["callbacks21"].append(token)
        if not result:
    '''+a)
    a='def select(slot, endpoint):'
    src=once(src,a,'''data["callbacks21"]=[]
def drain21(done=True):
    call("tx21_worker",0)
    if done:
        while data["callbacks21"]:
            call("tx21_done",CONN,data["callbacks21"].pop(0))
    assert not data["refs"]
def queue21(body):
    data.update(body_size=len(body),wanted_slot=3)
    cpu.mem_write(BYTE,body)
    fn="zmk_hog_send_keyboard_report" if len(body)==8 else "zmk_hog_send_consumer_report"
    assert call(fn,BYTE)==0 and data["pending"] is None

'''+a)
    src=once(src,'        call(f"send_{typ}_report_callback",0)','        drain21()')
    src=once(src,'        assert data["notify"]==([w] if verified or typ=="keyboard" else [])','''        assert data["notify"]==([w] if verified or typ=="keyboard" else [])
        if data["notify"]:
            queue21(bytes(len(v)))
            drain21()
            assert data["notify"][-1]==bytes(len(w))''')
    src=once(src,'    call("send_consumer_report_callback",0)','    drain21()')
    src=once(src,'        assert data["pending"] == sample + bytes([slot])',
             '        assert data["pending"] == (None if slot==3 else sample + bytes([slot]))')
    # Use an actual consumer usage instead of 0x3333, which the wire encoder
    # correctly reduces to all-up before it enters the new queue.
    a='        sample = bytes(size) if zero else bytes([0x33]) * size'
    src=once(src,a,a+'''
        if slot==3 and kind=="consumer" and not zero:
            sample=bytes([0xe9])+bytes(11)''')
    src=once(src,'        call(f"send_{kind}_report_callback", 0)','''        if slot==3: drain21()
        else: call(f"send_{kind}_report_callback", 0)''')
    src=once(src,'else sample[:1]+sample[2:] if kind=="keyboard" else bytes(4)',
             'else sample[:1]+sample[2:] if kind=="keyboard" else sample[:4]')
    a='        assert data["notify"] == ([expected] if deliver else [])'
    src=once(src,a,a+'''
        if slot==3 and deliver and not zero:
            queue21(bytes(size))
            drain21()
            assert data["notify"][-1]==bytes(len(expected))''')
    a='cpu.mem_write(fouraddr-15,before_media)'
    return once(src,a,_SCENARIOS+'\n'+a)


_SCENARIOS=r'''
# Real ring, no Zephyr message queue mock for fourth-slot reports.
select(3,2)
data.update(ticks21=0xfffffff0,level=4,wanted_slot=3,bond=peer,override=2,notify=[])
def advance21(ms):
    data["ticks21"]=(data["ticks21"]+(ms*32768+999)//1000)&0xffffffff
for payload,wire in ((bytes([2,0,4])+bytes(5),bytes([2,4])+bytes(5)),
                     (bytes([0xe9])+bytes(11),bytes([0xe9])+bytes(3))):
    release,zero=bytes(len(payload)),bytes(len(wire))
    data["notify"]=[]
    for _ in range(3):
        queue21(payload)
        queue21(release)
    advance21(81)
    drain21()
    assert not data["notify"]
    for _ in range(6):
        queue21(payload)
        queue21(release)
    for _ in range(4):drain21()
    assert data["notify"]==[zero]
    data["notify"]=[]
    queue21(payload)
    call("ec34_media_closed",CONN,19)
    call("tx21_connected",CONN,0)
    call("tx21_security",CONN,4,0)
    drain21()
    assert not data["notify"]
    queue21(payload)
    drain21(False)
    assert data["notify"]==[wire]
    old_cb=data["callbacks21"].pop()
    queue21(release)
    drain21(False)
    assert data["notify"]==[wire]
    call("ec34_media_closed",CONN,8)
    call("tx21_connected",CONN,0)
    call("tx21_security",CONN,4,0)
    queue21(payload)
    drain21(False)
    assert data["notify"]==[wire,zero]
    call("tx21_done",CONN,old_cb)
    drain21(False)
    assert data["notify"]==[wire,zero]
    drain21()
    drain21()
    assert data["notify"]==[wire,zero,wire]
    queue21(release)
    data["tx_fault"]=-12
    drain21()
    assert data["notify"]==[wire,zero,wire]
    advance21(12)
    drain21()
    assert data["notify"]==[wire,zero,wire,zero]
    queue21(payload)
    drain21(False)
    queue21(payload)
    advance21(161)
    drain21()
    assert data["notify"][-2:]==[wire,zero]
    queue21(payload)
    call("ec34_leave_bolt")
    drain21()
    assert data["notify"]==[wire,zero,wire,zero,wire,zero]
    # V22: measure a late completion even when the callback beats the timer.
    data.update(ticks21=0xffffff00,notify=[])
    late,done=read("tx22_late"),read("tx22_done_count")
    queue21(payload)
    drain21(False)
    advance21(2000)
    queue21(payload)
    queue21(release)
    call("tx21_done",CONN,data["callbacks21"].pop(0))
    drain21()
    assert data["notify"]==[wire,zero] and not call("ec34_tx22_failed")
    assert read("tx22_late")==late+1 and read("tx22_done_count")==done+2
    assert read("tx22_peak_ms")>=2000
    # Timing is in actual ARM ticks. Slow probes must not replay new input,
    # consume another slot's report, or request a disconnect after a short stall.
    data.update(ticks21=0xffffff00,notify=[])
    probes=read("tx22_slow")
    queue21(payload)
    drain21()
    queue21(release)
    for wait in (0,10,20,40,80,300,600,1200):
        advance21(wait)
        data["tx_fault"]=-12
        drain21()
        assert "tx_fault" not in data and read("tx22_errno")==0xfffffff4
        assert call("ec34_tx22_failed")==int(wait==1200 and len(wire)==7)
        assert data["notify"]==[wire]
        if wait>=80:
            queue21(payload)
            queue21(release)
            drain21()
            assert data["notify"]==[wire]
    assert read("tx22_slow")==probes+3
    call("ec34_media_closed",CONN,8)
    advance21(3000)
    drain21()
    assert not call("ec34_tx22_failed") and data["notify"]==[wire]
    call("tx21_connected",CONN,0)
    ccc="keyboard_sub" if len(wire)==7 else "media_sub"
    data[ccc]=False
    call("tx21_security",CONN,4,0)
    drain21()
    assert data["notify"]==[wire] and not call("ec34_tx22_failed")
    data[ccc]=True
    call("ec34_tx22_ready")
    drain21()
    assert data["notify"]==[wire,zero] and not call("ec34_tx22_failed")
    # A recovered link needs no additional edge or input after 5 failures.
    data["notify"]=[]
    queue21(payload)
    drain21()
    queue21(release)
    for wait in (0,10,20,40,80):
        advance21(wait)
        data["tx_fault"]=-12
        drain21()
    assert data["notify"]==[wire]
    advance21(300)
    drain21()
    assert data["notify"]==[wire,zero] and not call("ec34_tx22_failed")
print("PASS V22 ARM keyboard/media: callback timing, automatic slow release, sustained faults, disconnected silence, CCC recovery")
assert read("tx21_overflow")>=2 and read("tx21_stale")>=2 and read("tx21_timeout")>=2
assert read("tx21_errors")>=2 and read("tx21_resets")>=6
data.update(keyboard_sub=False,notify=[])
queue21(bytes([1])+bytes(7))
drain21()
assert not data["notify"]
data.update(keyboard_sub=True,ticks21=0)
print("PASS Bolt ARM bounded submits, old completion, stale wake, reconnect, route, full queue, release retry and watchdog")
'''
