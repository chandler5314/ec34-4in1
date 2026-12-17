/* SPDX-License-Identifier: MIT
 * Called before HID processing irrespective of linker order. In an unbound
 * experimental slot never route digits to USB or a previously connected host.
 */
bool ec34_consume_pairing_key(const struct zmk_keycode_state_changed *event) {
    if (active_profile != PILOT_SLOT || !zmk_ble_active_profile_is_open()) {
        return false;
    }
    if (event->state || event->usage_page != HID_USAGE_KEY) {
        return true;
    }
    zmk_key_t key = event->keycode;
    k_spinlock_key_t lock = k_spin_lock(&pin_lock);
    struct bt_conn *conn = auth_passkey_entry_conn;
    if (!conn) {
        k_spin_unlock(&pin_lock, lock);
        return true;
    }

    if (key == HID_USAGE_KEY_KEYBOARD_ESCAPE) {
        auth_passkey_entry_conn = NULL;
        input_len = 0;
        input_value = 0;
        atomic_clear(&waiting);
        k_spin_unlock(&pin_lock, lock);
        bt_conn_auth_cancel(conn);
        pilot_reset(conn);
        bt_conn_unref(conn);
        return true;
    }

    if (key == HID_USAGE_KEY_KEYBOARD_RETURN || key == HID_USAGE_KEY_KEYBOARD_RETURN_ENTER ||
        key == HID_USAGE_KEY_KEYPAD_ENTER) {
        if (input_len != PASSKEY_DIGITS) {
            k_spin_unlock(&pin_lock, lock);
            return true;
        }
        uint32_t value = input_value;
        auth_passkey_entry_conn = NULL;
        input_len = 0;
        input_value = 0;
        atomic_clear(&waiting);
        atomic_set(&submitted, 1);
        k_spin_unlock(&pin_lock, lock);
        pilot_keypress(conn, BT_CONN_AUTH_KEYPRESS_ENTRY_COMPLETED);
        if (bt_conn_auth_passkey_entry(conn, value)) {
            bt_conn_auth_cancel(conn);
            pilot_reset(conn);
        }
        bt_conn_unref(conn);
        return true;
    }

    uint8_t digit;
    enum bt_conn_auth_keypress notice;
    if (key == HID_USAGE_KEY_KEYBOARD_DELETE_BACKSPACE || key == HID_USAGE_KEY_KEYBOARD_DELETE_FORWARD) {
        input_len = 0;
        input_value = 0;
        notice = BT_CONN_AUTH_KEYPRESS_CLEARED;
    } else if (input_len < PASSKEY_DIGITS &&
               (zmk_ble_numeric_usage_to_value(key, HID_USAGE_KEY_KEYBOARD_1_AND_EXCLAMATION,
                                                HID_USAGE_KEY_KEYBOARD_0_AND_RIGHT_PARENTHESIS, &digit) ||
                zmk_ble_numeric_usage_to_value(key, HID_USAGE_KEY_KEYPAD_1_AND_END,
                                                HID_USAGE_KEY_KEYPAD_0_AND_INSERT, &digit))) {
        input_value = input_value * 10U + digit;
        input_len++;
        notice = BT_CONN_AUTH_KEYPRESS_DIGIT_ENTERED;
    } else {
        k_spin_unlock(&pin_lock, lock);
        return true;
    }
    bt_conn_ref(conn);
    k_spin_unlock(&pin_lock, lock);
    pilot_keypress(conn, notice);
    bt_conn_unref(conn);
    return true;
}
