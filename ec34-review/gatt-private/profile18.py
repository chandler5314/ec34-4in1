"""Isolated, offline trial for the pinned EC34 v16 generated C and ARM test.

Call ble, pilot, pair, hog after the existing transformations. Call tests last.
Requires a fresh CONFIG_BT_PRIVACY=y, CONFIG_BT_ID_MAX=2 configuration.
No file I/O is performed by the transforms. No identity or key values are
inspected in application code. The Zephyr host owns its arrays in settings.
"""

def one(s, old, new):
    if s.count(old) != 1:
        raise ValueError(('profile18 anchor',s.count(old),old[:95]))
    return s.replace(old,new)

_id = r'''
/* EC34 v18. ID 0 stays on the old static advertising route. ID 1 is
 * reserved for a NEW fourth-slot pairing. Zephyr retains both identities.
 * Never adopt an unmarked second identity or regenerate a lost one. */
BUILD_ASSERT(CONFIG_BT_ID_MAX==2 && IS_ENABLED(CONFIG_BT_PRIVACY));
BUILD_ASSERT(IS_ENABLED(CONFIG_BT_SETTINGS) && IS_ENABLED(CONFIG_SETTINGS_NVS));
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT_EXT_ADV) && !IS_ENABLED(CONFIG_BT_LOG_SNIFFER_INFO));
#define EC34_P18_MARK "EC34 PRV1"
#define EC34_P18_OWNER 0x18u
BUILD_ASSERT(sizeof(EC34_P18_MARK)<=sizeof(profiles[PILOT_SLOT].name));
static uint8_t p18_owner;
static atomic_t p18_ready;
static atomic_t p18_error, p18_req_id, p18_peer_id;

static bool p18_tag(void) {
    return !memcmp(profiles[PILOT_SLOT].name, EC34_P18_MARK, sizeof(EC34_P18_MARK));
}
uint8_t ec34_local_id(uint8_t slot);
uint8_t ec34_local_id(uint8_t slot) {
    if (slot!=PILOT_SLOT) return BT_ID_DEFAULT;
    return (zmk_ble_profile_is_open(PILOT_SLOT) || p18_tag()) ? 1 : BT_ID_DEFAULT;
}
bool ec34_local_link(const struct bt_conn *conn, uint8_t slot);
bool ec34_local_link(const struct bt_conn *conn, uint8_t slot) {
    struct bt_conn_info info;
    uint8_t local=ec34_local_id(slot);
    if (local && !atomic_get(&p18_ready)) return false;
    return conn && !bt_conn_get_info(conn,&info) && info.type==BT_CONN_TYPE_LE &&
           info.role==BT_CONN_ROLE_PERIPHERAL && info.id==local;
}
/* NVS metadata only. Never invoke the read callback on a host record. */
static int p18_size_cb(const char *name,size_t len,settings_read_cb reader,void *arg,void *ctx) {
    ARG_UNUSED(reader); ARG_UNUSED(arg);
    int *size=ctx;
    if ((name && *name) || *size || len>32) return -EINVAL;
    *size=(int)len;
    return 0;
}
static int __attribute__((noinline)) p18_size(const char *path) {
    int size=0;
    int rc=settings_load_subtree_direct(path,p18_size_cb,&size);
    return rc ? -EIO : size;
}
/* A successful settings_load_subtree_direct() is not proof that a backend
 * returned any data. For an existing keyboard, require a witness in the
 * same metadata-only traversal before recommending migration. */
struct p18_rows { int addr, privacy; bool witness, bad; };
static int p18_row(const char *n,size_t len,settings_read_cb cb,void *arg,void *ctx) {
    ARG_UNUSED(cb); ARG_UNUSED(arg);
    struct p18_rows *r=ctx;
    if (!n || !*n || !len) return 0;
    int *out=!strcmp(n,"id") ? &r->addr : !strcmp(n,"irk") ? &r->privacy : NULL;
    if (!out) { r->witness=true; return 0; }
    if (*out || len>32) { r->bad=true; return 0; }
    *out=(int)len;
    return 0;
}
static int __attribute__((noinline)) p18_layout(void) {
    struct p18_rows rows={0};
    size_t count=0;
    bt_id_get(NULL,&count);
    if (settings_load_subtree_direct("bt",p18_row,&rows) || rows.bad) return -EIO;
    if (count==1 && !p18_owner) {
        if (!rows.addr && !rows.privacy && rows.witness) return 1;
        if (rows.addr==sizeof(bt_addr_le_t) && rows.privacy==16) return 1;
        if (rows.addr==sizeof(bt_addr_le_t) && !rows.privacy) return -ENODATA;
    }
    if (count==2 && p18_owner==EC34_P18_OWNER &&
        rows.addr==2*sizeof(bt_addr_le_t) && rows.privacy==32) return 2;
    return -EPERM;
}
static void p18_bond_present(const struct bt_bond_info *info,void *ctx) {
    ARG_UNUSED(info);
    *(bool *)ctx=true;
}
/* Only the selector thread calls this function, after settings commit.
 * Host stores are asynchronous. Require both expected record lengths
 * before marking ownership and allowing any advertising with the new ID. */
static int __attribute__((noinline)) p18_prepare(bool armed) {
    if (ec34_local_id(PILOT_SLOT)==BT_ID_DEFAULT) return 0;
    bool open=zmk_ble_profile_is_open(PILOT_SLOT);
    if (!atomic_get(&p18_ready)) {
        size_t count=0;
        bt_id_get(NULL,&count);
        if (count==1) {
            if (!open || !armed || p18_owner) return -EPERM;
            int a=p18_size("bt/id"), b=p18_size("bt/irk");
            /* A static factory ID can have no stored rows. A partial
             * legacy record must not be extended by guessing its contents. */
            if (!((a==0 && b==0) || (a==sizeof(bt_addr_le_t) && b==16))) return -EIO;
            int made=bt_id_create(NULL,NULL);
            if (made!=1) return made<0 ? made : -EIO;
            for (int i=0;i<12;i++) {
                if (p18_size("bt/id")==2*sizeof(bt_addr_le_t) && p18_size("bt/irk")==32) break;
                if (i==11) return -EIO;
                k_sleep(K_MSEC(30));
            }
            uint8_t mark=EC34_P18_OWNER;
            int rc=settings_save_one("ble/p18owner",&mark,sizeof(mark));
            if (rc) return rc;
            p18_owner=mark;
        } else if (count!=2 || p18_owner!=EC34_P18_OWNER ||
                   p18_size("bt/id")!=2*sizeof(bt_addr_le_t) || p18_size("bt/irk")!=32) {
            return -EPERM;
        }
        atomic_set(&p18_ready,1);
    }
    if (open) {
        bool occupied=false;
        bt_foreach_bond(1,p18_bond_present,&occupied);
        if (occupied) return -EEXIST;
    }
    return 0;
}
'''

def pilot(s):
    a='#define PILOT_MARK "EC34 FD72"'
    s=one(s,a,a+'\n'+_id)
    s=one(s,'    return atomic_get(&connection_slot[bt_conn_index(conn)]) == active_profile + 1;',
          '''    return atomic_get(&connection_slot[bt_conn_index(conn)]) == active_profile + 1 &&
           ec34_local_link(conn,active_profile);''')
    s=one(s,'    return zmk_ble_profile_is_open(PILOT_SLOT) ||','    return zmk_ble_profile_is_open(PILOT_SLOT) || p18_tag() ||')
    s=one(s,'    atomic_clear(&direct_now);\n    const bt_addr_le_t *peer=', '''    uint8_t local=ec34_local_id(PILOT_SLOT);
    if (local && !atomic_get(&p18_ready)) return -EPERM;
    atomic_clear(&direct_now);
    const bt_addr_le_t *peer=''')
    s=one(s,'        dir.options |= BT_LE_ADV_OPT_DIR_ADDR_RPA;', '''        dir.id=local;
        dir.options |= local ? BT_LE_ADV_OPT_DIR_ADDR_RPA : BT_LE_ADV_OPT_USE_IDENTITY;''')
    a='    struct bt_le_adv_param param = *ZMK_ADV_CONN_NAME;'
    s=one(s,a,a+'''
    param.id=local;
    if (local) param.options &= ~BT_LE_ADV_OPT_USE_IDENTITY;''')
    a='    bool bonded = pilot_has_bond();'
    s=one(s,a,a+'''
    shell_print(sh,"EC34I/1 private=%d ready=%d err=%d requested=%d offered=%d layout=%d",
                (int)p18_tag(),(int)atomic_get(&p18_ready),(int)atomic_get(&p18_error),
                (int)atomic_get(&p18_req_id),(int)atomic_get(&p18_peer_id),p18_layout());''')
    return s

def ble(s):
    s=one(s,'BT_LE_ADV_PARAM(BT_LE_ADV_OPT_CONN | BT_LE_ADV_OPT_USE_NAME |',
          'BT_LE_ADV_PARAM(BT_LE_ADV_OPT_CONN | BT_LE_ADV_OPT_USE_IDENTITY | BT_LE_ADV_OPT_USE_NAME |')
    a='bt_conn_lookup_addr_le(BT_ID_DEFAULT, addr)'
    if s.count(a)!=4: raise ValueError('unexpected lookup inventory')
    for slot in ('index','active_profile','index','active_profile'):
        s=s.replace(a,'bt_conn_lookup_addr_le(ec34_local_id('+slot+'), addr)',1)
    s=one(s,'        bt_unpair(BT_ID_DEFAULT, &profiles[profile].peer);','''        /* Private records can only be repaired through the existing guarded action. */
        if (ec34_local_id(profile)!=BT_ID_DEFAULT) return;
        bt_unpair(BT_ID_DEFAULT, &profiles[profile].peer);''')
    a='    const uint8_t previous = active_profile;'
    s=one(s,a,'''    if (index==PILOT_SLOT || (p18_tag() && !atomic_get(&p18_ready))) {
        int init_rc=p18_prepare(index==PILOT_SLOT && atomic_get(&pilot_limited));
        atomic_set(&p18_error,init_rc);
        if (init_rc && index==PILOT_SLOT) return init_rc;
    }
'''+a)
    a='    if (settings_name_steq(name, "profiles", &next) && next) {'
    s=one(s,a,'''    if (settings_name_steq(name,"p18owner",&next) && !next) {
        uint8_t token=0;
        if (len!=1 || read_cb(cb_arg,&token,1)!=1 || token!=EC34_P18_OWNER) {
            p18_owner=0xff;
            return -EINVAL;
        }
        p18_owner=token;
        return 0;
    }
'''+a)
    a='    return bt_addr_le_cmp(bt_conn_get_dst(conn), &profiles[active_profile].peer) == 0;'
    s=one(s,a,'''    return ec34_local_link(conn,active_profile) &&
           bt_addr_le_cmp(bt_conn_get_dst(conn), &profiles[active_profile].peer) == 0;''')
    a='    atomic_set(&connection_slot[bt_conn_index(conn)], active_profile + 1);'
    s=one(s,a,'''    if (!ec34_local_link(conn,active_profile)) {
        atomic_clear(&connection_slot[bt_conn_index(conn)]);
        k_work_submit(&update_advertising_work);
        return;
    }
'''+a)
    return s

def pair(s):
    s=one(s,'    bt_foreach_bond(BT_ID_DEFAULT, pilot_check_bond, &bonded);','''    uint8_t local=ec34_local_id(PILOT_SLOT);
    if (local && !atomic_get(&p18_ready)) return false;
    bt_foreach_bond(local, pilot_check_bond, &bonded);''')
    s=one(s,'    if (!pilot_target(conn) || !zmk_ble_active_profile_is_open()) why = 1;',
          '''    if (!pilot_target(conn) || !zmk_ble_active_profile_is_open() ||
        !atomic_get(&p18_ready) || !atomic_get(&pilot_limited)) why = 1;''')
    a='    atomic_inc(&accepted);'
    s=one(s,a,'''    atomic_set(&p18_req_id,!!(feat->resp_key_dist & 2));
    atomic_set(&p18_peer_id,!!(feat->init_key_dist & 2));
'''+a)
    s=one(s,'    struct zmk_ble_profile next = {.name = PILOT_MARK};',
          '    struct zmk_ble_profile next = {.name = EC34_P18_MARK};')
    a='    struct bt_conn *conn=bt_conn_lookup_addr_le(BT_ID_DEFAULT,&peer);'
    s=one(s,a,'''    uint8_t local=ec34_local_id(PILOT_SLOT);
    if (local && !atomic_get(&p18_ready)) return -EPERM;
    struct bt_conn *conn=bt_conn_lookup_addr_le(local,&peer);''')
    return one(s,'bt_unpair(BT_ID_DEFAULT,&peer)','bt_unpair(local,&peer)')

def hog(s):
    a='extern int ec34_output_override(void);'
    s=one(s,a,a+'''
extern uint8_t ec34_local_id(uint8_t slot);
extern bool ec34_local_link(const struct bt_conn *conn,uint8_t slot);''')
    s=one(s,'    return ec34_routed_to(slot) &&','    return ec34_routed_to(slot) && ec34_local_link(conn,slot) &&')
    s=one(s,'    if (!ec34_on4(conn) || bt_conn_get_security(conn)!=BT_SECURITY_L4) return false;',
          '    if (!ec34_on4(conn) || !ec34_local_link(conn,3) || bt_conn_get_security(conn)!=BT_SECURITY_L4) return false;')
    s=one(s,'bt_foreach_bond(BT_ID_DEFAULT,ec34_hog_bond,','bt_foreach_bond(ec34_local_id(3),ec34_hog_bond,')
    a='bt_conn_lookup_addr_le(BT_ID_DEFAULT, target)'
    if s.count(a)!=2: raise ValueError('unexpected report targets')
    return s.replace(a,'bt_conn_lookup_addr_le(ec34_local_id(packet.slot), target)')

def tests(src):
    """Extend generated v16 scripted ARM exercise. Stub only host boundaries."""
    src=one(src,'def bt_call(uc, addr, size, name):',r'''
newtag=b"EC34 PRV1".ljust(15,b"\0")
oldtag=b"EC34 FD72".ljust(15,b"\0")
def id4(uc):
    p=bytes(uc.mem_read(symbols["profiles"]+66,22))
    return int(p[15:]==bytes(7) or p[:15]==newtag)
def bt_call(uc, addr, size, name):''')
    src=one(src,'    if name=="bt_unpair":',r'''    if name=="bt_id_get":
        assert a==0
        uc.mem_write(b,struct.pack("<I",data["count18"]))
    elif name=="bt_id_create":
        assert a==0 and b==0 and data["count18"]==1
        data["made18"]+=1
        result=data.get("create18",1)
        if result==1:
            data.update(count18=2,sizes18=(14,32))
    elif name=="p18_size":
        path=bytes(uc.mem_read(a,12)).split(b"\0")[0]
        assert path in (b"bt/id",b"bt/irk")
        result=data["sizes18"][int(path==b"bt/irk")]
    elif name=="bt_unpair":''')
    src=one(src,'data.get("recover") and a==0 and bytes','data.get("recover") and a==id4(uc) and bytes')
    src=one(src,'assert a==0 and bytes(uc.mem_read(b,7))==peer','assert a==id4(uc) and bytes(uc.mem_read(b,7))==peer')
    src=one(src,'        assert b == symbols["profiles"] + data["wanted_slot"] * 22 + 15',
            '''        assert a==(id4(uc) if data["wanted_slot"]==3 else 0)
        assert b == symbols["profiles"] + data["wanted_slot"] * 22 + 15''')
    src=one(src,r'        uc.mem_write(b, b"\x01\x01\x00\x00")', '''        slot=uc.mem_read(symbols["active_profile"],1)[0]
        local=data.get("force_id",id4(uc) if slot==3 else 0)
        uc.mem_write(b,bytes([1,1,local,0]))''')
    src=one(src,'        assert a == 0 and b in (symbols["pilot_check_bond"],symbols["ec34_hog_bond"])',
            '''        if b==symbols["p18_bond_present"]:
            assert a==1 and id4(uc)
            if data.get("orphan18"):
                uc.mem_write(uc.reg_read(UC_ARM_REG_R2),bytes([1]))
            uc.reg_write(UC_ARM_REG_R0,0)
            uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
            return
        assert a==id4(uc) and b in (symbols["pilot_check_bond"],symbols["ec34_hog_bond"])''')
    src=one(src,'        if data.get("recover"):', '''        if path==b"ble/p18owner":
            assert value==bytes([0x18]) and data["sizes18"]==(14,32)
            data["owner18"]+=1
        elif data.get("recover"):''')
    src=one(src,r'assert value == b"EC34 FD72".ljust(15, b"\0") + bytes','assert value == newtag + bytes')
    src=one(src,'        bound=slot==3 and row[:10]==b"EC34 FD72"+bytes(1) and row[15:]!=bytes(7)',
            '''        bound=slot==3 and row[:15] in (oldtag,newtag) and row[15:]!=bytes(7)
        local=id4(uc) if slot==3 else 0
        assert uc.mem_read(a,1)[0]==local and bool(opts&4)==(local==0)''')
    src=one(src,'assert opts==51 and bound', 'assert opts==(51 if local else 23) and bound')
    src=one(src,'for function in ("bt_unpair","bt_conn_index",',
            'for function in ("bt_id_get","bt_id_create","p18_size","bt_unpair","bt_conn_index",')
    a='print("PASS: image at 0x28000, normal BLE uses no-input callbacks, Bolt uses private keyboard callbacks")'
    src=one(src,a,a+r'''
assert {"CONFIG_BT_ID_MAX=2","CONFIG_BT_PRIVACY=y"} <= cfg
data.update(count18=1,made18=0,sizes18=(0,0),owner18=0)
def prepare18(armed):return call("p18_prepare",armed)
def mark18(v):cpu.mem_write(symbols["p18_owner"],bytes([v]))
def ready18(v):cpu.mem_write(symbols["p18_ready"],struct.pack("<I",v))
assert prepare18(0)!=0
data.update(count18=2,sizes18=(14,32))
assert prepare18(1)!=0
mark18(0x18)
data.update(sizes18=(14,16))
assert prepare18(1)!=0
data.update(count18=1,sizes18=(7,16))
assert prepare18(1)!=0
mark18(0)
data.update(sizes18=(7,0))
assert prepare18(1)!=0 and not data["made18"]
data.update(sizes18=(0,0),create18=-12)
assert prepare18(1)==0xfffffff4 and not read("p18_ready")
data.update(create18=1)
assert prepare18(1)==0 and read("p18_ready")==1 and data["owner18"]==1
ready18(0)
assert prepare18(0)==0 and data["made18"]==2
data.update(orphan18=True)
assert prepare18(1)!=0
data.update(orphan18=False)
print("PASS: no automatic creation, foreign identity/partial rows refused, creation error, marker, reboot and orphan guard")''')
    src=one(src,'register_link(3)\n', '''data["force_id"]=0
assert call("ec34_local_link",CONN,3)==0
data.pop("force_id")
assert call("ec34_local_link",CONN,3)==1
register_link(3)
call("ec34_bolt_arm",1)
''')
    src=one(src,'call("ec34_bolt_arm",0)\ncpu.mem_write(symbols["writes"]',
            'call("ec34_bolt_arm",0)\nassert pair()!=0\ncall("ec34_bolt_arm",1)\ncpu.mem_write(symbols["writes"]')
    src=one(src,'peer = bytes(cpu.mem_read(DST, 7))','''peer = bytes(cpu.mem_read(DST, 7))
assert read("p18_req_id")==read("p18_peer_id")==1
call("ec34_bolt_arm",0)''')
    src=one(src,'        select(later, 2)\n        call(f"send_{kind}_report_callback", 0)',
            '''        select(later, 2)
        data["force_id"]=id4(cpu) if slot==3 else 0
        call(f"send_{kind}_report_callback", 0)
        data.pop("force_id")''')
    src=one(src,'print("PASS: saved slot directed reconnect with controller RPA, manual general response, missing bond and controller fallback")',
            '''assert call("ec34_local_id",3)==0
assert call("ec34_local_id",0)==call("ec34_local_id",1)==call("ec34_local_id",2)==0
cpu.mem_write(symbols["profiles"]+66,newtag+peer)
assert call("ec34_local_id",3)==1
data.update(bond=peer)
assert call("apply_ble",4)==0 and read("direct_now")==1 and data["dir"]==4
assert call("apply_ble",4)==0 and read("direct_now")==0
assert call("apply_ble",2)==0
cpu.mem_write(symbols["profiles"]+66,oldtag+peer)
print("PASS: ID0 legacy static, ID1 private, independent directed and undirected advertising")''')
    src+='''\n# New local ID after the existing narrow ID0 repair exercise.
data.update(bond=peer)
cpu.mem_write(target,newtag+peer)
ready18(0)
assert recover()!=0 and data["unpairs"]==2
assert prepare18(0)==0
assert recover()==0 and data["unpairs"]==3
assert not data["bond"] and data["clears"]==3
assert bytes(cpu.mem_read(base,5*22))==old[:66]+bytes(22)+old[88:]
assert data["made18"]==2 and data["owner18"]==1
print("PASS: ID1 guarded recovery retained ID0 profile storage and did not reprovision identity")
'''
    return src
