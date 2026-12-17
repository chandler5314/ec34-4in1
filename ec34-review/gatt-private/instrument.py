"""Pure transforms for the V18 Zephyr + ZMK source copy.

No hardware, subprocess, filesystem or build-system access. Feed normalized
source text. Both the host and application transformations must be applied.
"""
import hashlib

HOST_SHA = "5eb4fb81162d76e4eb7e7bd640ee5476eaf1d0877cda510681a3de8a23ef4771"


def once(s, needle, replacement):
    if s.count(needle) != 1:
        raise ValueError("Expected one insertion point: " + needle[:70])
    return s.replace(needle, replacement, 1)


def subsection(s, name, before, after):
    start = s.index("static uint8_t " + name + "(")
    end = s.index("\n}", start)
    return s[:start] + once(s[start:end], before, after) + s[end:]


def att_host(s):
    if hashlib.sha256(s.encode("utf8")).hexdigest() != HOST_SHA:
        raise ValueError("Not the audited Zephyr att.c revision")
    s = once(s, 'LOG_MODULE_REGISTER(bt_att);', '''LOG_MODULE_REGISTER(bt_att);
extern void ec34_audit_method(struct bt_conn *conn, uint8_t op, uint8_t err);
extern void ec34_audit_local(struct bt_conn *conn, uint16_t handle);''')
    # No slicing or parsing of packet data. The normal kernel checks length,
    # connection, dispatch method, type and minimum request size first.
    call = 'err = handler->func(att_chan, buf);'
    s = once(s, call, '''if (handler->type == ATT_REQUEST || handler->type == ATT_COMMAND) {
            ec34_audit_method(conn, hdr->code, 0);
        }
        ''' + call)
    # Here the *local* server has assembled an error response, not proof of
    # delivery. Deliberately do not pass the peer-specified request handle.
    s = once(s, 'rsp->error = err;', '''rsp->error = err;
    ec34_audit_method(chan->chan.chan.conn, req, err);''')
    # These callbacks receive only handles already visited by the local GATT
    # iterator. Count matched local targets, not necessarily successful reads.
    for fn, conn in [('read_cb','conn'), ('read_vl_cb','conn'), ('write_cb','data->conn'), ('read_type_cb','conn')]:
        marker = '/* Check attribute permissions */' if fn != 'read_type_cb' else 'LOG_DBG("handle 0x%04x", handle);'
        s = subsection(s, fn, marker, 'ec34_audit_local(' + conn + ', handle);\n\t' + marker)
    for n in (16, 128):
        marker = f'data->info{n}->handle = sys_cpu_to_le16(handle);'
        s = subsection(s, "find_info_cb", marker, marker + '\n\t\tec34_audit_local(chan->chan.chan.conn, handle);')
    marker = '/* If service has been found, error should be cleared */'
    s = subsection(s, 'find_type_cb', marker, 'ec34_audit_local(conn, handle);\n\t' + marker)
    marker = '/* continue only if there are still space for more items */'
    s = subsection(s, 'read_group_cb', marker, 'ec34_audit_local(chan->chan.chan.conn, handle);\n\t' + marker)
    return s


def base_ble(s):
    s=once(s,'if (index == PILOT_SLOT && !zmk_ble_active_profile_is_open()) {',
           'if (index == PILOT_SLOT && !zmk_ble_active_profile_is_open() && zmk_ble_active_profile_is_connected()) {')
    # The explicit Fn+4 retry already stops advertising in the selector.
    # Allow returning to the legacy, general response for a saved slot.
    s=once(s, '    active_profile = index;\n    int rc = update_advertising();',
           '''    atomic_set(&prefer_general, previous == PILOT_SLOT && index == PILOT_SLOT &&
               atomic_get(&direct_now));
    atomic_clear(&direct_now);
    active_profile = index;
    int rc = update_advertising();''')
    s=once(s,'        atomic_inc(&links);','''        atomic_clear(&direct_now);
        atomic_inc(&links);''')
    # s is the output of EC34's prepare.py, not the stock ZMK checkout.
    s = once(s, '#include "pilot.inc"', '''static void audit_disarm(void);
#include "pilot.inc"
#include "audit.inc"''')
    marker = '        pilot_restore_security(conn);\n    }\n\n    update_advertising();'
    s = once(s, marker, '        audit_opened(conn);\n' + marker)
    marker = '    pilot_reset(conn);\n    atomic_clear(&connection_slot[bt_conn_index(conn)]);'
    return once(s, marker, '    audit_closed(conn);\n' + marker)


def base_hog(s):
    # bcdHID 1.11, the revision of the keyboard's USB HID specification.
    import slot4_hid15
    return slot4_hid15.hog(once(s, '    .version = 0x0000,','    .version = 0x0111,'))

def base_pilot(s):
    s=once(s,'static int pilot_advertise(void) {','''static bool pilot_has_bond(void);
static atomic_t direct_now, direct_count, direct_err, prefer_general;
static bool directed_peer(const bt_addr_le_t *peer) {
    if (!bt_addr_le_is_identity(peer) ||
        (peer->type!=BT_ADDR_LE_PUBLIC && peer->type!=BT_ADDR_LE_RANDOM) ||
        !bt_addr_cmp(&peer->a, BT_ADDR_ANY) || !bt_addr_cmp(&peer->a,&BT_ADDR_LE_NONE->a))
        return false;
    for (unsigned int k=0;k<ARRAY_SIZE(profiles);k++)
        if(k!=PILOT_SLOT && !bt_addr_cmp(&peer->a,&profiles[k].peer.a)) return false;
    return pilot_has_bond();
}
static int pilot_advertise(void) {''')
    s=once(s,'    struct bt_le_adv_param param = *ZMK_ADV_CONN_NAME;', '''    atomic_clear(&direct_now);
    const bt_addr_le_t *peer=&profiles[PILOT_SLOT].peer;
    if (!atomic_set(&prefer_general,0) && !zmk_ble_profile_is_open(PILOT_SLOT) &&
        pilot_available() && directed_peer(peer)) {
        /* Advertising to one saved peer has no AD and no scan response.
         * On controller error or explicit retry keep the general fallback. */
        struct bt_le_adv_param dir=*BT_LE_ADV_CONN_DIR_LOW_DUTY(peer);
        dir.options |= BT_LE_ADV_OPT_DIR_ADDR_RPA;
        dir.interval_min=0x0030;
        dir.interval_max=0x0050;
        atomic_inc(&direct_count);
        int rc=bt_le_adv_start(&dir,NULL,0,NULL,0);
        atomic_set(&direct_err,rc);
        if (!rc) {
            atomic_set(&direct_now,1);
            return 0;
        }
    }
    struct bt_le_adv_param param = *ZMK_ADV_CONN_NAME;''')
    s = once(s, '''    if (atomic_get(&pilot_limited) && zmk_ble_profile_is_open(PILOT_SLOT)) {
        ad[0].data = &flags;''','''    const bool discovery = atomic_get(&pilot_limited) && zmk_ble_profile_is_open(PILOT_SLOT);
    const bool reconnect = !zmk_ble_profile_is_open(PILOT_SLOT) && pilot_available();
    if (discovery || reconnect) {
        if (discovery) ad[0].data = &flags;''')
    s = once(s, '''        param.interval_min = 0x0030; /* 30 ms in 0.625 ms units */
        param.interval_max = 0x0050; /* 50 ms */''','''        if (discovery || reconnect) {
            param.interval_min = 0x0030;
            param.interval_max = 0x0050;
        }''')
    # Offer the service data on a passive scan during fallback.
    s=once(s, "        if (n <= 12) {", """        if (reconnect) {
            static const uint8_t bound_flags=BT_LE_AD_NO_BREDR;
            ad[0].data=&bound_flags;
            ad[ad_n++]=(struct bt_data)BT_DATA(BT_DATA_SVC_DATA16, pilot_keyboard_data,
                                                sizeof(pilot_keyboard_data));
        } else if (n <= 12) {""")
    s=once(s, '        sd[sd_n++] = (struct bt_data)BT_DATA(BT_DATA_SVC_DATA16,',
              '        if (!reconnect) sd[sd_n++] = (struct bt_data)BT_DATA(BT_DATA_SVC_DATA16,')
    s = once(s,'static atomic_t pilot_limited;', '''static atomic_t pilot_limited;
static atomic_t metadata_reads[CONFIG_BT_MAX_CONN];
static atomic_t mode_kind, status_updates;
static atomic_t status_gate[CONFIG_BT_MAX_CONN];
static atomic_t notices, notice_size;
static void reset_metadata(void) {
    for (int i=0;i<CONFIG_BT_MAX_CONN;i++) atomic_clear(&metadata_reads[i]);
    for (int i=0;i<CONFIG_BT_MAX_CONN;i++) atomic_clear(&status_gate[i]);
}''')
    marker = 'bool ec34_bolt_arm(bool enable) {'
    s = once(s, marker, marker + '\n    audit_disarm();\n    reset_metadata();')
    s = once(s,'    if (*(const uint8_t *)buf != 2) {','''    /* A transport selection cannot authenticate the host. Test the keyboard
     * class code on top of the previous mouse observation. Only consider
     * the new case on a physically armed unbound link after all four reads.
     * Authentication still needs the user's passkey and LE SC level 4. */
    /* After passkey verification the receiver sends another single-byte
     * transport indication. It is not a second pairing request. Acknowledge
     * the status on the authenticated selected link without changing mode,
     * authorization, profile data or HID routing. Never retain its contents. */
    if (bt_conn_get_security(conn)==BT_SECURITY_L4 &&
        ((!zmk_ble_active_profile_is_open() && zmk_ble_profile_index(bt_conn_get_dst(conn))==PILOT_SLOT) ||
         (pilot_match(conn) && atomic_get(&submitted) && atomic_get(&confirming)))) {
        atomic_inc(&status_updates);
        atomic_set(&status_gate[bt_conn_index(conn)], 1);
        atomic_clear(&mode_err);
        return len;
    }
    const uint8_t request = *(const uint8_t *)buf;
    const bool keyboard = request == 1 && atomic_get(&pilot_limited) &&
        zmk_ble_active_profile_is_open() && bt_conn_get_security(conn)==BT_SECURITY_L1 &&
        atomic_get(&metadata_reads[bt_conn_index(conn)])==15;
    atomic_set(&mode_kind, request == 1 ? 1 : request == 2 ? 2 : 3);
    if (request != 2 && !keyboard) {''')
    start = s.index('static ssize_t mode_read(')
    end = s.index('static ssize_t mode_denied(', start)
    s = s[:start] + s[end:]
    start = s.index('/* Public observation of mouse mode selection,')
    end = s.index('static bool pilot_has_bond(void);', start)
    from pathlib import Path
    layout = Path(__file__).with_name("declarations.inc").read_text(encoding="utf8")
    return s[:start] + layout + "\n" + s[end:]


def base_pair(s):
    s = once(s,'static void pilot_reset(struct bt_conn *conn) {',
             'static void pilot_reset(struct bt_conn *conn) {\n    atomic_clear(&status_gate[bt_conn_index(conn)]);\n    atomic_clear(&metadata_reads[bt_conn_index(conn)]);')
    for marker in ('static void pilot_reset(struct bt_conn *conn) {', '    const bool can_display ='):
        s = once(s, marker, (marker + '\n    audit_closed(conn);') if marker.endswith('{')
                 else ('    audit_closed(conn);\n' + marker))
    from pathlib import Path
    return s + '\n' + Path(__file__).with_name('recovery.inc').read_text(encoding='utf8')


def mode_worker(s):
    s=once(s,'static atomic_t ble_loaded;', '')
    s=once(s,'static uint8_t ordinary_slot;', '''static uint8_t ordinary_slot;
static atomic_t ble_loaded;
extern int ec34_repair_local_four(void);
static atomic_t usb_hold_start;
#define EC34_LOCAL_REPAIR 0x3411U
static bool usb_repair_ready(void) {
    return atomic_get(&ble_loaded) && atomic_get(&ready) && atomic_get(&current_mode)==EC34_USB &&
           atomic_get(&route)==1 && zmk_usb_is_hid_ready() && !ec34_pairing_busy();
}
static bool __attribute__((noinline)) recovery_hold(uint32_t begin, uint32_t end) {
    return begin && begin < 120000 && end>=begin &&
           end-begin>=6000 && end-begin<=12000;
}''')
    s=once(s,'    ARG_UNUSED(b); ARG_UNUSED(ev);','''    ARG_UNUSED(ev);
    atomic_set(&usb_hold_start,b->param1==EC34_USB && usb_repair_ready() ? k_uptime_get_32() : 0);''')
    s=once(s,'        if (k_msgq_put(&change_queue,&mode,K_NO_WAIT)) atomic_clear(&switching);','''        uint32_t begin=atomic_set(&usb_hold_start,0);
        if(mode==EC34_USB && recovery_hold(begin,k_uptime_get_32()) && usb_repair_ready())
            mode=EC34_LOCAL_REPAIR;
        if (k_msgq_put(&change_queue,&mode,K_NO_WAIT)) atomic_clear(&switching);''')
    marker='        bool previous = mode == EC34_BOLT && ec34_bolt_arm(true);'
    return once(s,marker,'''        if(mode==EC34_LOCAL_REPAIR) {
            int recovery_rc = (usb_repair_ready() && keys_up()) ? ec34_repair_local_four() : -EBUSY;
            atomic_set(&last_rc,recovery_rc);
            atomic_clear(&switching);
            continue;
        }
''' + marker)


import profile18
def zmk_ble(s):return profile18.ble(base_ble(s))
def hog(s):return profile18.hog(base_hog(s))
def pilot(s):return profile18.pilot(base_pilot(s))
def pair(s):return profile18.pair(base_pair(s))
