"""Patch a private ZMK app copy. Refuse changed upstream versions instead of fuzzy edits."""
import hashlib

EXPECTED = {
    "battery.c": "152753e9646ba980f33f79184f4c7b08b79716ff3b2da3a61f4c9f78d23a1fc4",
    "ble.c": "fcf8925613bcf7685053911a565cf897824a56adf0a63c5e6499c604a4f459c2",
    "hog.c": "2e8c12bb4197173d238a6be1e33abf2db5dedbd4a6cf29a83d5e2f6c79d4919b",
    "hid_listener.c": "160a47da3d916f8dc4bacc8c5b8dfc0b442aa11158291f5a29d36fcb64bea9cf",
    "endpoints.c": "6524dd3f09b747f6106dd208af2a59245f0463a7c7aa5b417036a61b3533b0e8",
    "usb_hid.c": "3c7a934a2b5eac808889cd14cbc2d8b40e1dcc35a4ce0fbf6e6ac3a12b51ac8a",
}


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected ZMK source at {old!r}")
    return text.replace(old, new)


def replace_span(text, first, end, replacement):
    start = text.index(first)
    return text[:start] + replacement + "\n\n" + text[text.index(end, start):]


def patch_app(source, app, root):
    def read(name):
        f = source / "src" / name
        if hashlib.sha256(f.read_bytes()).hexdigest() != EXPECTED[name]:
            raise ValueError(f"Expected pinned ZMK ed56d81d with LF endings in {name}")
        return f.read_text(encoding="utf-8")

    def emit(name, content):
        path = app / "src" / name
        data = content.encode("utf-8")
        if not path.exists() or path.read_bytes() != data:
            path.write_bytes(data)

    for part in ("pilot.inc", "pair.inc", "keys.inc"):
        emit(part, (root / part).read_text(encoding="utf-8"))

    # Serialize SAADC access with complete EC scans and Fn+7. Keep the ZMK
    # idle/active timer and low-priority BAS/event publication unchanged.
    battery_src = replace_span(read("battery.c"), "static int zmk_battery_update(",
                               "    if (last_state_of_charge !=", """extern int ec34_battery_percent(void);
static atomic_t ec34_periodic_level = ATOMIC_INIT(-ENODATA);

static int zmk_battery_update(const struct device *battery) {
    ARG_UNUSED(battery);
    int rc = 0;
    struct sensor_value state_of_charge = {.val1 = atomic_get(&ec34_periodic_level)};
    if (state_of_charge.val1 < 0) return state_of_charge.val1;""")
    battery_src = once(battery_src, "static void zmk_battery_timer(struct k_timer *timer) {",
                       """static void ec34_periodic_sample(struct k_work *work) {
    ARG_UNUSED(work);
    atomic_set(&ec34_periodic_level, ec34_battery_percent());""")
    battery_src = once(battery_src, "K_TIMER_DEFINE(battery_timer,", """K_WORK_DEFINE(ec34_sample_work, ec34_periodic_sample);

static void zmk_battery_timer(struct k_timer *timer) {
    ARG_UNUSED(timer);
    k_work_submit(&ec34_sample_work);
}

K_TIMER_DEFINE(battery_timer,""")
    emit("battery.c", battery_src)

    ble = read("ble.c")
    ble = once(ble, "RING_BUF_DECLARE(passkey_entries, PASSKEY_DIGITS);", "")
    ble = once(ble, "static void raise_profile_changed_event(void) {",
               '#include "pilot.inc"\nstatic void pilot_reset(struct bt_conn *conn);\n'
               'static void pilot_restore_security(struct bt_conn *conn);\n\n'
               'static void raise_profile_changed_event(void) {')
    ble = once(ble, "bt_le_adv_start(ZMK_ADV_CONN_NAME, zmk_ble_ad, ARRAY_SIZE(zmk_ble_ad), NULL, 0)",
               "pilot_advertise()")
    ble = replace_span(ble, "#if IS_ENABLED(CONFIG_SETTINGS)\nstatic void ble_save_profile_work(",
                       "int zmk_ble_prof_select(uint8_t index)", '''/* A delayed callback could observe
 * the Bolt slot instead of the ordinary slot, or be lost to an ESB reboot. */
static uint8_t saved_ordinary;
static int save_ordinary(uint8_t index) {
    if (index >= PILOT_SLOT || index == saved_ordinary) return 0;
    int rc = settings_save_one("ble/active_profile", &index, sizeof(index));
    if (!rc) saved_ordinary = index;
    return rc;
}''')
    ble = once(ble, "    k_work_init_delayable(&ble_save_work, ble_save_profile_work);", "")
    ble = once(ble, '''    if (active_profile == index) {
        return 0;
    }

    active_profile = index;
    ble_save_profile();

    update_advertising();

    raise_profile_changed_event();''',
               '''    if ((index == PILOT_SLOT && !pilot_available()) || ec34_pairing_busy()) {
        return -EBUSY;
    }
    const uint8_t previous = active_profile;
    if (previous == index && index != PILOT_SLOT) {
        return 0;
    }
    /* An explicit Fn+4 retry must also recover a stopped or stale advertiser.
     * bt_le_adv_stop() is idempotent for this pinned Zephyr version. */
    if (previous == PILOT_SLOT || index == PILOT_SLOT) {
        int rc = bt_le_adv_stop();
        if (rc) {
            atomic_set(&adv_err, rc);
            return rc;
        }
        advertising_status = ZMK_ADV_NONE;
    }
    active_profile = index;
    int rc = update_advertising();
    if (rc) {
        active_profile = previous;
        if (previous != index) {
            int restore = update_advertising();
            if (restore) rc = restore;
        }
        atomic_set(&adv_err, rc);
        return rc;
    }
    atomic_clear(&adv_err);
    rc = save_ordinary(index);
    if (rc) {
        active_profile = previous;
        /* A failed switch out of Bolt may already be advertising regular HID.
         * Restore its previous advertisement before accepting another request. */
        int restore = 0;
        if (previous == PILOT_SLOT) {
            restore = bt_le_adv_stop();
            if (!restore) advertising_status = ZMK_ADV_NONE;
        }
        if (!restore) restore = update_advertising();
        atomic_set(&adv_err, restore);
        return rc;
    }
    if (previous != index) atomic_clear(&hint_peer);
    if (index == PILOT_SLOT && !zmk_ble_active_profile_is_open()) {
        struct bt_conn *conn = zmk_ble_active_profile_conn();
        if (conn) {
            pilot_restore_security(conn);
            bt_conn_unref(conn);
        }
    }
    if (previous == index) return 0;
    raise_profile_changed_event();''')
    ble = once(ble, "static int zmk_ble_complete_startup(void) {",
               '''static int zmk_ble_complete_startup(void) {
    if (active_profile >= PILOT_SLOT) {
        active_profile = 0; /* Supervisor may explicitly reselect the receiver after startup. */
    }
    saved_ordinary = active_profile;''')
    ble = once(ble, 'LOG_DBG("Connected %s", addr);',
               '''atomic_set(&connection_slot[bt_conn_index(conn)], active_profile + 1);
    if (active_profile == PILOT_SLOT) {
        atomic_inc(&links);
        if (bt_conn_auth_cb_overlay(conn, &bolt_auth)) {
            atomic_inc(&failures);
            bt_conn_disconnect(conn, BT_HCI_ERR_REMOTE_USER_TERM_CONN);
            return;
        }
        pilot_restore_security(conn);
    }''')
    ble = once(ble, "static void disconnected(struct bt_conn *conn, uint8_t reason) {",
               '''static void disconnected(struct bt_conn *conn, uint8_t reason) {
    if (active_profile == PILOT_SLOT) {
        atomic_set(&last_drop, reason);
    }
    pilot_reset(conn);
    atomic_clear(&connection_slot[bt_conn_index(conn)]);''')
    ble = once(ble, "static void security_changed(struct bt_conn *conn, bt_security_t level, enum bt_security_err err) {",
               '''static void security_changed(struct bt_conn *conn, bt_security_t level, enum bt_security_err err) {
    if (pilot_match(conn) || (active_profile == PILOT_SLOT && is_conn_active_profile(conn))) {
        atomic_set(&last_level, level);
        atomic_set(&sec_err, err);
    }''')
    ble = replace_span(ble, "/*\nstatic void auth_passkey_display(",
                       "static struct bt_conn_auth_cb zmk_ble_auth_cb_display", '#include "pair.inc"')
    ble = replace_span(ble, "static struct bt_conn_auth_cb zmk_ble_auth_cb_display = {",
                       "static struct bt_conn_auth_info_cb zmk_ble_auth_info_cb_display",
                       '''static struct bt_conn_auth_cb zmk_ble_auth_cb_display = {
    .pairing_accept = normal_pairing_accept,
    .cancel = auth_cancel,
};''')
    ble = once(ble, ".pairing_complete = auth_pairing_complete,",
               ".pairing_complete = auth_pairing_complete,\n    .pairing_failed = pilot_failed,")
    ble = replace_span(ble, "static int zmk_ble_handle_key_user(", "SYS_INIT(zmk_ble_init,",
                       '#include "keys.inc"\n#endif /* CONFIG_ZMK_BLE_PASSKEY_ENTRY */')
    ble = once(ble, "    zmk_ble_ready(0);",
               """    zmk_ble_ready(0);
    extern void ec34_ble_settings_loaded(void);
    ec34_ble_settings_loaded();""")
    emit("ble.c", ble)

    # Enforce passkey interception before either endpoint, independent of listener order.
    hid = once(read("hid_listener.c"), "int hid_listener(const zmk_event_t *eh) {",
               '''extern bool ec34_consume_pairing_key(const struct zmk_keycode_state_changed *event);

int hid_listener(const zmk_event_t *eh) {''')
    hid = once(hid, "if (ev) {\n        if (ev->state) {", '''if (ev) {
        if (ec34_consume_pairing_key(ev)) {
            return ZMK_EV_EVENT_HANDLED;
        }
        if (ev->state) {''')
    emit("hid_listener.c", hid)

    # Explicit Fn modes have no fallback and do not update saved transport preferences.
    endpoints = once(read("endpoints.c"), "static enum zmk_transport get_selected_transport(void) {",
                     '''extern int ec34_output_override(void);
void ec34_refresh_endpoint(void) { update_current_endpoint(); }

static enum zmk_transport get_selected_transport(void) {
    int override = ec34_output_override();
    if (override == 3) {
        return ZMK_TRANSPORT_NONE;
    }
    if (zmk_ble_active_profile_index() == 3 || override == 2) {
        return is_ble_ready() ? ZMK_TRANSPORT_BLE : ZMK_TRANSPORT_NONE;
    }
    if (override == 1) {
        return is_usb_ready() ? ZMK_TRANSPORT_USB : ZMK_TRANSPORT_NONE;
    }''')
    emit("endpoints.c", endpoints)

    # GET_REPORT and interrupt IN both use these getters. Blank all USB input
    # in the wireless slot, retaining report lengths/IDs for USB host compatibility.
    usb = once(read("usb_hid.c"), "#include <zmk/usb.h>", """#include <zmk/usb.h>
#include <zmk/endpoints.h>
extern int ec34_output_override(void);

static bool ec34_allow_usb(void) {
    int override = ec34_output_override();
    return override != 3 && override != 2 && zmk_ble_active_profile_index() != 3 &&
           zmk_endpoint_get_selected().transport == ZMK_TRANSPORT_USB;
}""")
    for kind in ("keyboard", "consumer"):
        usb = usb.replace(f"zmk_hid_get_{kind}_report()", f"ec34_usb_{kind}()")
        usb = once(usb, "static const struct device *hid_dev;", f'''static struct zmk_hid_{kind}_report *ec34_usb_{kind}(void) {{
    static struct zmk_hid_{kind}_report blank = {{ .report_id = ZMK_HID_REPORT_ID_{kind.upper()} }};
    return ec34_allow_usb() ? zmk_hid_get_{kind}_report() : &blank;
}}

static const struct device *hid_dev;''')
    usb = once(usb, "static const struct device *hid_dev;", '''BUILD_ASSERT(!IS_ENABLED(CONFIG_ZMK_USB_BOOT) && !IS_ENABLED(CONFIG_ZMK_POINTING));
static const struct device *hid_dev;''')
    emit("usb_hid.c", usb)

    hog = read("hog.c")
    hog = once(hog, "#include <zmk/ble.h>", '''#include <zmk/ble.h>
#include <zmk/endpoints.h>
extern int ec34_output_override(void);

static bool ec34_routed_to(int slot) {
    struct zmk_endpoint_instance selected = zmk_endpoint_get_selected();
    int override = ec34_output_override();
    return override != 1 && override != 3 && selected.transport == ZMK_TRANSPORT_BLE &&
           selected.ble.profile_index == slot && slot == zmk_ble_active_profile_index();
}

static bool ec34_report_visible(struct bt_conn *conn) {
    int slot = zmk_ble_active_profile_index();
    return ec34_routed_to(slot) &&
           bt_conn_get_security(conn) >= (slot == 3 ? BT_SECURITY_L4 : BT_SECURITY_L2) &&
           bt_addr_le_cmp(bt_conn_get_dst(conn), zmk_ble_active_profile_addr()) == 0;
}''')
    # Also protect direct GATT reads of a live report from dormant paired peers.
    for kind in ("keyboard", "consumer"):
        marker = f"struct zmk_hid_{kind}_report_body *report_body ="
        hog = once(hog, marker, '''if (!ec34_report_visible(conn)) {
        return BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);
    }
    ''' + marker)
    hog = once(hog, "K_THREAD_STACK_DEFINE(hog_q_stack,", '''atomic_t ec34_reports;
bool ec34_hid_subscribed(struct bt_conn *conn) {
    /* Pinned HIDS layout. Attribute 5 declares the keyboard and 6 is its value. */
    return bt_gatt_is_subscribed(conn, &hog_svc.attrs[6], BT_GATT_CCC_NOTIFY);
}

K_THREAD_STACK_DEFINE(hog_q_stack,''')
    # Keep the original destination in the queue. Only zero releases can outlive
    # a mode change. A queued nonzero report never follows the next selected slot.
    for kind in ("keyboard", "consumer"):
        body = f"struct zmk_hid_{kind}_report_body"
        packet = f"struct ec34_{kind}_packet"
        queue = f"zmk_hog_{kind}_msgq"
        hog = once(hog, f"K_MSGQ_DEFINE({queue}, sizeof({body}),",
                   f"""{packet} {{
    {body} body;
    uint8_t slot;
}};
K_MSGQ_DEFINE({queue}, sizeof({packet}),""")
        hog = once(hog, f"{body} report;\n\n    while (k_msgq_get(&{queue}, &report, K_NO_WAIT) == 0) {{",
                   f"""{packet} packet;
    while (k_msgq_get(&{queue}, &packet, K_NO_WAIT) == 0) {{
        {body} report = packet.body;""")
        hog = once(hog, f"int err = k_msgq_put(&{queue}, report, K_MSEC(100));",
                   f"""struct zmk_endpoint_instance ep = zmk_endpoint_get_selected();
    if (ep.transport != ZMK_TRANSPORT_BLE) {{
        return -ENOTCONN;
    }}
    {packet} packet = {{ .body = *report, .slot = ep.ble.profile_index }};
    int err = k_msgq_put(&{queue}, &packet, K_MSEC(100));""")
        hog = once(hog, f"{body} discarded_report;", f"{packet} discarded_report;")
        hog = once(hog, f"return zmk_hog_send_{kind}_report(report);",
                   f"""err = k_msgq_put(&{queue}, &packet, K_NO_WAIT);
            if (err) {{ return err; }}
            break;""")
    hog = hog.replace("""struct bt_conn *conn = zmk_ble_active_profile_conn();
        if (conn == NULL) {
            return;
        }""", """bool active = ec34_routed_to(packet.slot);
        if (!active && memcmp(&report, (uint8_t[sizeof(report)]){0}, sizeof(report))) {
            continue;
        }
        bt_addr_le_t *target = zmk_ble_profile_address(packet.slot);
        if (!bt_addr_le_cmp(target, BT_ADDR_LE_ANY)) {
            continue;
        }
        struct bt_conn *conn = bt_conn_lookup_addr_le(BT_ID_DEFAULT, target);
        if (!conn) {
            continue;
        }""", 2)
    hog = hog.replace("""int err = bt_gatt_notify_cb(conn, &notify_params);
        if (err == -EPERM) {
            bt_conn_set_security(conn, BT_SECURITY_L2);""",
                      """bt_security_t needed = packet.slot == 3 ? BT_SECURITY_L4 : BT_SECURITY_L2;
        int err = bt_conn_get_security(conn) >= needed ?
                  bt_gatt_notify_cb(conn, &notify_params) : -EPERM;
        if (err == -EPERM && active) {
            bt_conn_set_security(conn, needed);""", 2)
    hog = hog.replace("if (err == -EPERM && active) {",
                      """if (!err && packet.slot == 3) {
            atomic_inc(&ec34_reports);
        }
        if (err == -EPERM && active) {""", 1)
    if hog.count("bool active = ec34_routed_to(packet.slot)") != 2 or hog.count("bt_conn_set_security(conn, needed)") != 2:
        raise ValueError("Unexpected HID queue layout")
    emit("hog.c", hog)
