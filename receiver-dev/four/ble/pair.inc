/* SPDX-License-Identifier: MIT
 * Zephyr owns authentication and storage. The application never reads or prints bond keys.
 */
static void pilot_keypress(struct bt_conn *conn, enum bt_conn_auth_keypress stage) {
    if (atomic_get(&keypress_enabled)) {
        (void)bt_conn_auth_keypress_notify(conn, stage);
    }
}

static void pilot_reset(struct bt_conn *conn) {
    atomic_cas(&normal_peer, bt_conn_index(conn) + 1, 0);
    if (!pilot_match(conn)) {
        return;
    }
    k_spinlock_key_t lock = k_spin_lock(&pin_lock);
    struct bt_conn *old = auth_passkey_entry_conn;
    auth_passkey_entry_conn = NULL;
    input_len = 0;
    input_value = 0;
    atomic_clear(&waiting);
    atomic_clear(&submitted);
    atomic_clear(&confirming);
    atomic_clear(&keypress_enabled);
    atomic_clear(&hint_peer);
    k_spin_unlock(&pin_lock, lock);
    if (old) {
        bt_conn_unref(old);
    }
}

/* Preserve the original ZMK no-input/no-output method on ordinary BLE slots.
 * Never let an unbound connection migrate to another profile while pairing. */
static enum bt_security_err normal_pairing_accept(struct bt_conn *conn,
                                                  const struct bt_conn_pairing_feat *const feat) {
    if (active_profile >= PILOT_SLOT || !selected_link(conn) ||
        !zmk_ble_active_profile_is_open() || ec34_output_override() == 1 ||
        ec34_output_override() == 3 ||
        zmk_ble_profile_index(bt_conn_get_dst(conn)) >= 0 ||
        !atomic_cas(&normal_peer, 0, bt_conn_index(conn) + 1)) {
        return BT_SECURITY_ERR_PAIR_NOT_ALLOWED;
    }
    return BT_SECURITY_ERR_SUCCESS;
}

static enum bt_security_err auth_pairing_accept(struct bt_conn *conn,
                                                const struct bt_conn_pairing_feat *const feat) {
    /* Require bonding and LE Secure Connections, authenticated by keyboard entry.
     * Only this connection exposes a keyboard IO capability. Check L4 again on completion. */
    const bool can_display = feat->io_capability == 0 || feat->io_capability == 1 ||
                             feat->io_capability == 4;
    if (!pilot_target(conn) || !pilot_match(conn) || !zmk_ble_active_profile_is_open() ||
        (feat->auth_req & 0x09) != 0x09 || feat->max_enc_key_size != 16 || !can_display ||
        !atomic_cas(&confirming, 0, 1)) {
        atomic_inc(&rejects);
        return BT_SECURITY_ERR_PAIR_NOT_ALLOWED;
    }
    atomic_set(&keypress_enabled, !!(feat->auth_req & 0x10));
    atomic_inc(&accepted);
    return BT_SECURITY_ERR_SUCCESS;
}

static void auth_passkey_entry(struct bt_conn *conn) {
    if (!pilot_match(conn) || !atomic_get(&confirming)) {
        bt_conn_auth_cancel(conn);
        return;
    }
    k_spinlock_key_t lock = k_spin_lock(&pin_lock);
    input_len = 0;
    input_value = 0;
    auth_passkey_entry_conn = bt_conn_ref(conn);
    atomic_set(&waiting, 1);
    k_spin_unlock(&pin_lock, lock);
    pilot_keypress(conn, BT_CONN_AUTH_KEYPRESS_ENTRY_STARTED);
}

static void auth_cancel(struct bt_conn *conn) {
    pilot_reset(conn);
}

static const struct bt_conn_auth_cb bolt_auth = {
    .pairing_accept = auth_pairing_accept,
    .passkey_entry = auth_passkey_entry,
    .cancel = auth_cancel,
};

static void pilot_failed(struct bt_conn *conn, enum bt_security_err reason) {
    if (active_profile == PILOT_SLOT) {
        atomic_inc(&failures);
        atomic_set(&sec_err, reason);
    }
    pilot_reset(conn);
}

static void auth_pairing_complete(struct bt_conn *conn, bool bonded) {
    if (atomic_get(&normal_peer) == bt_conn_index(conn) + 1) {
        if (active_profile < PILOT_SLOT && selected_link(conn) && zmk_ble_active_profile_is_open() &&
            bonded && bt_conn_get_security(conn) >= BT_SECURITY_L2 &&
            zmk_ble_profile_index(bt_conn_get_dst(conn)) < 0) {
            set_profile_address(active_profile, bt_conn_get_dst(conn));
            update_advertising();
        } else {
            bt_conn_disconnect(conn, BT_HCI_ERR_REMOTE_USER_TERM_CONN);
        }
        atomic_clear(&normal_peer);
        return;
    }
    if (!pilot_target(conn) || !pilot_match(conn) || !atomic_get(&submitted) ||
        !zmk_ble_active_profile_is_open() || !bonded ||
        bt_conn_get_security(conn) != BT_SECURITY_L4) {
        atomic_inc(&failures);
        pilot_reset(conn);
        bt_conn_disconnect(conn, BT_HCI_ERR_REMOTE_USER_TERM_CONN);
        return;
    }
    memcpy(profiles[PILOT_SLOT].name, PILOT_MARK, sizeof(PILOT_MARK));
    set_profile_address(PILOT_SLOT, bt_conn_get_dst(conn));
    atomic_inc(&completions);
    atomic_clear(&confirming);
    atomic_clear(&submitted);
    atomic_clear(&keypress_enabled);
    update_advertising();
}
