"""Keep Bolt traffic out of the ordinary BLE work queue and its blocking put."""
from pathlib import Path

def once(s, a, b):
    if s.count(a)!=1:
        raise ValueError("V21 delivery anchor "+a[:70])
    return s.replace(a,b)

def endpoints(s):
    a='        zmk_endpoint_clear_reports();\n\n        current_instance = new_instance;'
    return once(s,a,'''        if (current_instance.transport == ZMK_TRANSPORT_BLE &&
            current_instance.ble.profile_index == 3) {
            extern void ec34_leave_bolt(void);
            ec34_leave_bolt();
        }
'''+a)

def ble(s):
    a='''    if (active_profile == PILOT_SLOT) {
        atomic_set(&last_drop, reason);
    }'''
    return once(s,a,'''    if (ec34_local_link(conn,PILOT_SLOT) &&
        bt_addr_le_cmp(zmk_ble_profile_address(PILOT_SLOT),BT_ADDR_LE_ANY) &&
        !bt_addr_le_cmp(zmk_ble_profile_address(PILOT_SLOT),bt_conn_get_dst(conn))) {
        atomic_set(&last_drop, reason);
    }''')

def hog(s):
    a='static void ec34_media_closed(struct bt_conn *conn,uint8_t reason) {\n    if (ec34_on4(conn)) {'
    s=once(s,a,'''static void tx21_reset(bool disconnected);
static void ec34_media_closed(struct bt_conn *conn,uint8_t reason) {
    if (ec34_on4(conn) && ec34_local_link(conn,3)) {
        tx21_reset(true);''')
    a='struct k_work_q hog_work_q;'
    core=Path(__file__).with_name("tx21.inc").read_text("utf8")
    bridge=Path(__file__).with_name("tx21_bridge.inc").read_text("utf8")
    s=once(s,a,"extern uint32_t ec34_event22_tick(void);\n"+core+"\n"+bridge+"\n"+a)
    for kind,packer,idx,width in (("keyboard","ec34_keys4",0,7),("consumer","ec34_media4",1,4)):
        a=f'    struct ec34_{kind}_packet packet = {{ .body = *report, .slot = ep.ble.profile_index }};'
        s=once(s,a,f'''    if (ep.ble.profile_index == 3) {{
        uint8_t wire[{width}];
        {packer}(wire, report);
        return tx21_enqueue({idx},wire);
    }}
'''+a)
        # The ZMK ordinary BLE queue can no longer carry fourth-slot packets.
        a=f'        struct zmk_hid_{kind}_report_body report = packet.body;'
        s=once(s,a,a+'\n        if (packet.slot >= 3) continue;')
        start=s.index(f'        uint8_t value[{width}];',s.index(a))
        stop=s.index('        if (err == -EPERM && active)',start)
        assert 'bt_gatt_notify_cb' in s[start:stop]
        s=s[:start]+'''        const bt_security_t needed = BT_SECURITY_L2;
        int err = bt_conn_get_security(conn) >= needed ?
                  bt_gatt_notify_cb(conn, &notify_params) : -EPERM;
'''+s[stop:]
    return s
