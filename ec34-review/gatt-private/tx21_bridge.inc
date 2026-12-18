/* SPDX-License-Identifier: MIT
 * Zephyr's GATT allocator uses K_NO_WAIT from the system work queue. A zero
 * return means submitted; the callback is not an OS-level acknowledgement. */
static int tx21_send(unsigned kind, const uint8_t *body, uint32_t token) {
    bt_addr_le_t *target = zmk_ble_profile_address(3);
    if (!target || !bt_addr_le_cmp(target, BT_ADDR_LE_ANY)) return -ENOTCONN;
    struct bt_conn *conn = bt_conn_lookup_addr_le(ec34_local_id(3), target);
    if (!conn) return -ENOTCONN;
    bool selected = ec34_routed_to(3);
    uint16_t width = kind ? 4 : 7;
    int err = -EACCES;
    if (!selected && memcmp(body, (uint8_t[7]){0}, width)) {
        err = -ECANCELED;
    } else if (!ec34_on4(conn) || !ec34_local_link(conn,3)) {
        err = -ENOTCONN;
    } else if (bt_conn_get_security(conn) < BT_SECURITY_L4) {
        if (selected) bt_conn_set_security(conn, BT_SECURITY_L4);
    } else if (ec34_secure4(conn) &&
               (kind ? ec34_media_ready(conn,&hog_svc.attrs[10])
                     : bt_gatt_is_subscribed(conn,&hog_svc.attrs[6],BT_GATT_CCC_NOTIFY))) {
        struct bt_gatt_notify_params p = {
            .attr = &hog_svc.attrs[kind ? 9 : 5],
            .data = body, .len = width,
            .func = tx21_done, .user_data = (void *)(uintptr_t)token,
        };
        if (tx21_commit(kind,token)) {
            err = bt_gatt_notify_cb(conn, &p);
            if (kind) {
                if (!err) atomic_inc(&ec34_media_sent);
                else atomic_inc(&ec34_media_errors);
            } else if (!err) {
                atomic_inc(&ec34_reports);
            }
        } else err = -ECANCELED;
    }
    bt_conn_unref(conn);
    return err;
}

void ec34_leave_bolt(void) { tx21_reset(false); }
/* An optional media failure cannot break a working keyboard connection. */
bool ec34_tx22_failed(void) { return (tx22_fault() & 1U) != 0; }
/* Give a recovered channel a fresh all-up before considering a reconnect.
 * Do not accelerate media or restart the retry budget. */
uint32_t ec34_tx22_probe(void) {
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    struct tx21_lane *q = &tx21_lanes[0];
    uint32_t stamp = q->last_error;
    bool wake = q->force && !q->token && !q->paused && !q->retiring;
    if (wake) q->delayed = false;
    k_spin_unlock(&tx21_lock,key);
    if (wake) tx21_wake();
    return stamp;
}
bool ec34_tx22_probe_failed(uint32_t stamp) {
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    const struct tx21_lane *q = &tx21_lanes[0];
    bool failed = !q->paused && !q->retiring && q->force && !q->token &&
                  q->strikes>=TX21_RETRIES && q->last_error!=stamp;
    k_spin_unlock(&tx21_lock,key);
    return failed;
}
void ec34_tx22_ready(void) { tx21_ready(); }
bool ec34_tx22_routed(void) { return ec34_routed_to(3); }
bool ec34_tx22_media(struct bt_conn *conn) {
    return bt_gatt_is_subscribed(conn, &hog_svc.attrs[10], BT_GATT_CCC_NOTIFY);
}
static void tx21_connected(struct bt_conn *conn, uint8_t err) {
    if (!err && ec34_on4(conn) && ec34_local_link(conn,3)) tx21_reset(true);
}
static void tx21_security(struct bt_conn *conn, bt_security_t level, enum bt_security_err err) {
    if (!err && level == BT_SECURITY_L4 && ec34_on4(conn) && ec34_local_link(conn,3) &&
        ec34_routed_to(3))
        tx21_ready();
}
BT_CONN_CB_DEFINE(ec34_tx21_cb) = {
    .connected = tx21_connected, .security_changed = tx21_security,
};
