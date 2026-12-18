"""EC34 slot four HID transform, applied in memory to the pinned ZMK hog.c only."""
def _one(s, old, new):
    if s.count(old)!=1: raise ValueError('slot4 HID anchor: '+old[:60])
    return s.replace(old,new)

def hog(s):
    anchor='static ssize_t read_hids_report_ref('
    s=_one(s,anchor,'''/* Slot 4 has no USB-style reserved byte. The report ID is
 * transported by the Report Reference, not in the GATT value. This
 * device has no output report or vendor management collection. */
BUILD_ASSERT(sizeof(struct zmk_hid_keyboard_report_body)==8);
BUILD_ASSERT(sizeof(struct zmk_hid_consumer_report_body)==12);
BUILD_ASSERT(CONFIG_ZMK_HID_KEYBOARD_REPORT_SIZE==6);
BUILD_ASSERT(CONFIG_ZMK_HID_CONSUMER_REPORT_SIZE==6);
BUILD_ASSERT(CONFIG_BT_MAX_CONN<32);
static const uint8_t ec34_map4[] = {
    0x05,1, 0x09,6, 0xa1,1, 0x85,1,
    0x05,7, 0x19,0xe0, 0x29,0xe7, 0x15,0, 0x25,1,
    0x75,1, 0x95,8, 0x81,2,
    0x19,0, 0x29,0xa4, 0x15,0, 0x26,0xa4,0,
    0x75,8, 0x95,6, 0x81,0, 0xc0,
    0x05,0x0c, 0x09,1, 0xa1,1, 0x85,3,
    0x19,1, 0x2a,0xff,2, 0x15,1, 0x26,0xff,2,
    0x75,16, 0x95,2, 0x81,0x60, 0xc0
};
static void ec34_hog_bond(const struct bt_bond_info *info, void *result) {
    if (!bt_addr_le_cmp(&info->addr,zmk_ble_profile_address(3))) *(bool *)result=true;
}
static bool ec34_on4(struct bt_conn *conn) {
    bt_addr_le_t *target=zmk_ble_profile_address(3);
    return conn && target && bt_addr_le_cmp(target,BT_ADDR_LE_ANY) &&
           !bt_addr_le_cmp(target,bt_conn_get_dst(conn));
}
static bool ec34_secure4(struct bt_conn *conn) {
    if (!ec34_on4(conn) || bt_conn_get_security(conn)!=BT_SECURITY_L4) return false;
    bool ok=false;
    bt_foreach_bond(BT_ID_DEFAULT,ec34_hog_bond,&ok);
    return ok;
}
static void ec34_keys4(uint8_t *dst, const struct zmk_hid_keyboard_report_body *src) {
    dst[0]=src->modifiers;
    for(unsigned i=0;i<6;i++) dst[i+1]=src->keys[i]<=0xa4 ? src->keys[i] : 0;
}
static void ec34_media4(uint8_t *dst, const struct zmk_hid_consumer_report_body *src) {
    memset(dst,0,4);
    for (unsigned i=0,n=0;i<6 && n<4;i++) {
        uint16_t key=src->keys[i];
        if (!key || key>0x2ff) continue;
        dst[n++]=(uint8_t)key;
        dst[n++]=(uint8_t)(key>>8);
    }
}
/* The dedicated identity is only assigned to the ID 3 report layout.
 * A bonded client can restore its consumer CCC without rereading 0x2908.
 * Legacy shared-identity peers may still cache ID 2 and need a fresh read.
 * Call only after ec34_secure4 verifies destination, identity, L4 and bond. */
static atomic_t media_seen4;
atomic_t ec34_media_sent, ec34_media_errors, ec34_media_no_ccc, ec34_media_old;
atomic_t ec34_bolt_closes, ec34_bolt_reason;
static bool ec34_media_ready(struct bt_conn *conn, const struct bt_gatt_attr *value) {
    if (!bt_gatt_is_subscribed(conn,value,BT_GATT_CCC_NOTIFY)) {
        atomic_inc(&ec34_media_no_ccc);
        return false;
    }
    if (ec34_local_id(3) == 1 || atomic_test_bit(&media_seen4,bt_conn_index(conn)))
        return true;
    atomic_inc(&ec34_media_old);
    return false;
}
static void ec34_media_closed(struct bt_conn *conn,uint8_t reason) {
    if (ec34_on4(conn)) {
        atomic_set(&ec34_bolt_reason, reason);
        atomic_inc(&ec34_bolt_closes);
    }
    atomic_clear_bit(&media_seen4,bt_conn_index(conn));
}
BT_CONN_CB_DEFINE(ec34_media_cb) = {.disconnected=ec34_media_closed};
'''+anchor)
    a='    return bt_gatt_attr_read(conn, attr, buf, len, offset, attr->user_data,\n                             sizeof(struct hids_report));'
    s=_one(s,a,'''    if (ec34_on4(conn)) {
        if (!ec34_secure4(conn)) return BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);
        if (attr->user_data==&consumer_input) {
            static const struct hids_report media={.id=3,.type=HIDS_INPUT};
            ssize_t n=bt_gatt_attr_read(conn,attr,buf,len,offset,&media,sizeof(media));
            if (offset==0 && n==sizeof(media)) atomic_set_bit(&media_seen4,bt_conn_index(conn));
            return n;
        }
    }
'''+a)
    a='    return bt_gatt_attr_read(conn, attr, buf, len, offset, zmk_hid_report_desc,'
    s=_one(s,a,'''    if (ec34_on4(conn)) {
        if (!ec34_secure4(conn)) return BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);
        return bt_gatt_attr_read(conn,attr,buf,len,offset,ec34_map4,sizeof(ec34_map4));
    }
'''+a)
    for kind,pack,size in [('keyboard','ec34_keys4',7),('consumer','ec34_media4',4)]:
        a=f'    struct zmk_hid_{kind}_report_body *report_body = &zmk_hid_get_{kind}_report()->body;'
        s=_one(s,a,a+'''
    if (zmk_ble_active_profile_index()==3) {
        if (!ec34_secure4(conn)) return BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);
        uint8_t value['''+str(size)+'''];
        '''+pack+'''(value,report_body);
        return bt_gatt_attr_read(conn,attr,buf,len,offset,value,sizeof(value));
    }''')
        a='        bt_security_t needed = packet.slot == 3 ? BT_SECURITY_L4 : BT_SECURITY_L2;'
        idx=s.index(a)
        guard=' || !ec34_media_ready(conn,&hog_svc.attrs[10])' if kind=='consumer' else ''
        s=s[:idx]+'''        uint8_t value['''+str(size)+'''];
        bt_security_t level=bt_conn_get_security(conn);
        if (packet.slot==3 && level==BT_SECURITY_L4) {
            if (!ec34_secure4(conn)'''+guard+''') {
                bt_conn_unref(conn);
                continue;
            }
            '''+pack+'''(value,&report);
            notify_params.data=value;
            notify_params.len=sizeof(value);
        }
        bt_security_t needed = packet.slot==3 ? BT_SECURITY_L4 : BT_SECURITY_L2;'''+s[idx+len(a):]
    # Only the consumer callback uses attribute 9 (value 10).
    assert s.count('int err = bt_conn_get_security(conn) >= needed ?')==2
    start=s.index('.attr = &hog_svc.attrs[9]')
    idx=s.index('        if (err == -EPERM && active)',start)
    s=s[:idx]+"""        if (packet.slot == 3 && level == BT_SECURITY_L4) {
            if (!err) atomic_inc(&ec34_media_sent);
            else atomic_inc(&ec34_media_errors);
        }
"""+s[idx:]
    return s.replace('int err = bt_conn_get_security(conn) >= needed ?', 'int err = level >= needed ?')

def tests(src):
    src=_one(src,'    elif name == "bt_gatt_notify_cb":','''    elif name == "bt_gatt_is_subscribed":
        assert a==CONN and b==symbols["attr_hog_svc"]+10*20 and uc.reg_read(UC_ARM_REG_R2)==1
        result=int(data.get("media_sub",True))
    elif name == "bt_gatt_notify_cb":''')
    src=_one(src,'"bt_conn_set_security", "bt_gatt_notify_cb"):', '"bt_conn_set_security", "bt_gatt_is_subscribed", "bt_gatt_notify_cb"):')
    src=_one(src,'b == symbols["pilot_check_bond"]','b in (symbols["pilot_check_bond"],symbols["ec34_hog_bond"])')
    src=_one(src,'    assert call(getter, CONN, 0, BYTE, 8, 0) == 8','''    assert call(getter, CONN, 0, BYTE, 8, 0) == 0xfffffff8
    data["bond"]=bytes(cpu.mem_read(DST,7))
    assert call(getter, CONN, 0, BYTE, 8, 0) == (4 if "consumer" in getter else 7)
    data["bond"]=None''')
    src=src.replace('assert call(getter, CONN, 0, BYTE, 8, 0) != 8','assert call(getter, CONN, 0, BYTE, 8, 0) == 0xfffffff8')
    a='for kind, size in (("keyboard", 8), ("consumer", 12)):'
    src=_one(src,a,'''select(3,2)
data.update(level=4,override=2,bond=peer)
fouraddr=symbols["profiles"]+3*22+15
before_media=bytes(cpu.mem_read(fouraddr-15,22))
cpu.mem_write(fouraddr-15,oldtag+peer)
ref=symbols["attr_hog_svc"]+12*20
def report4(fn,attr,n,off=0):
    k=call(fn,CONN,attr,BYTE,n,off)
    assert k<=n
    return bytes(cpu.mem_read(BYTE,k))
m=report4("read_hids_report_map",0,96)
assert len(m)==65 and m[6:8]==bytes([0x85,1]) and bytes([0x85,3]) in m
assert report4("read_hids_report_map",0,96,22)==m[22:]
cpu.mem_write(fouraddr,bytes(7))
assert len(report4("read_hids_report_map",0,96))==77
assert report4("read_hids_report_ref",ref,2)==bytes([2,1])
cpu.mem_write(fouraddr,peer)
assert report4("read_hids_report_ref",ref,1)==bytes([3]) and not read("media_seen4")
for typ,v,w in [("keyboard",bytes([5,0xaa,4,5,6,7,8,9]),bytes([5,4,5,6,7,8,9])),
                ("consumer",struct.pack("<6H",0,0x300,0xe9,0x201,0xea,0),bytes([0xe9,0,1,2]))]:
    live=call(f"zmk_hid_get_{typ}_report")+1
    old=bytes(cpu.mem_read(live,len(v)))
    cpu.mem_write(live,v)
    fn="read_hids_"+("consumer_" if typ=="consumer" else "")+"input_report"
    assert report4(fn,0,12)==w and report4(fn,0,12,1)==w[1:]
    cpu.mem_write(live,old)
    for verified in (False,True):
        if verified:
            assert report4("read_hids_report_ref",ref,2)==bytes([3,1])
        data.update(body_size=len(v),wanted_slot=3,notify=[],requests=[])
        cpu.mem_write(BYTE,v)
        assert call(f"zmk_hog_send_{typ}_report",BYTE)==0
        call(f"send_{typ}_report_callback",0)
        assert data["notify"]==([w] if verified or typ=="keyboard" else [])
        call("ec34_media_closed",CONN,19)
        assert not read("media_seen4") and not data["refs"]
# The dedicated V18+ identity reconnects without a fresh Report Reference.
def media20(usage, expected, later=3):
    select(3,2)
    data.update(body_size=12,wanted_slot=3,notify=[],requests=[])
    cpu.mem_write(BYTE,struct.pack("<6H",usage,0,0,0,0,0))
    assert call("zmk_hog_send_consumer_report",BYTE)==0
    select(later,2)
    call("send_consumer_report_callback",0)
    assert not data["refs"] and data["pending"] is None
    assert data["notify"]==([struct.pack("<HH",usage,0)] if expected else []), (usage, data["notify"])
    select(3,2)

assert not read("media_seen4")
media20(0xe2,False)
cpu.mem_write(fouraddr-15,newtag+peer)
assert call("ec34_local_id",3)==1
for usage in (0xe2,0xea,0xe9):
    call("ec34_media_closed",CONN,19)
    assert not read("media_seen4")
    media20(usage,True)
    media20(0,True)
data["media_sub"]=False
media20(0xe9,False)
assert report4("read_hids_report_ref",ref,2)==bytes([3,1])
media20(0xe9,False)
data["media_sub"]=True
call("ec34_media_closed",CONN,19)
data["level"]=3
media20(0xea,False)
data["level"]=4
data["bond"]=None
media20(0xea,False)
data["bond"]=peer
data["force_id"]=0
media20(0xea,False)
data.pop("force_id")
media20(0xe9,False,later=1)
assert read("ec34_media_sent")>=6 and read("ec34_media_no_ccc")>=2
assert read("ec34_media_old")>=1 and read("ec34_bolt_closes")>=3
assert read("ec34_bolt_reason")==19
cpu.mem_write(fouraddr-15,before_media)
cpu.mem_write(fouraddr,peer)
print("PASS Bolt cached ID3 mute, volume down/up, release, CCC, L4, destination, identity and legacy guards")
assert report4("read_hids_report_ref",ref,2)==bytes([3,1])
print("PASS: authenticated fourth 7-byte keyboard, filtered media ID3, old media cache suppression, map and reads")
'''+a)
    src=_one(src,'        assert data["notify"] == ([sample] if deliver else [])','''        expected=sample if slot!=3 else sample[:1]+sample[2:] if kind=="keyboard" else bytes(4)
        assert data["notify"] == ([expected] if deliver else [])''')
    return src
