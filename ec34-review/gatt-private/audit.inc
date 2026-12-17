/* SPDX-License-Identifier: MIT
 * Include after pilot.inc. Only requests during a physical, unbound slot-four
 * discovery window are eligible. No packet objects, values or peer IDs enter
 * this interface. This probe does not implement any authorization decision.
 */
BUILD_ASSERT(CONFIG_BT_MAX_CONN < 32);
#ifndef EC34_TEST_PRE_ONLY
#include "post.inc"
#endif
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT_GATT_DYNAMIC_DB));
static atomic_t audit_fresh, audit_ops[13], audit_services[6];
static atomic_t audit_last_op, audit_last_h, audit_error, audit_error_op;
static atomic_t audit_endings, audit_errors;
static atomic_t audit_pnp, audit_open, audit_fd, audit_seen;

/* These groups are exactly the current firmware's linked static service
 * ranges. check.py rejects a different inventory. No peer handle is logged.
 */
static unsigned int audit_category(uint16_t h) {
    if (!h || h > 55) return 6;
    if (h <= 8) return 0;
    if (h <= 15) return 1;
    if (h <= 20) return 2;
    if (h <= 27) return 3;
    if (h <= 42) return 4;
    return 5;
}

static bool audit_allowed(struct bt_conn *conn) {
    return active_profile == PILOT_SLOT && atomic_get(&pilot_limited) &&
           ec34_output_override() == 2 && zmk_ble_profile_is_open(PILOT_SLOT) &&
           !atomic_get(&confirming) && !atomic_get(&normal_peer) &&
           pilot_target(conn) && bt_conn_get_security(conn) == BT_SECURITY_L1;
}

static void audit_opened(struct bt_conn *conn) {
    const unsigned int i = bt_conn_index(conn);
    atomic_clear_bit(&audit_fresh, i);
    if (audit_allowed(conn)) {
        atomic_set_bit(&audit_fresh, i);
        atomic_inc(&audit_open);
    }
}

static void audit_closed(struct bt_conn *conn) {
    atomic_clear_bit(&audit_fresh, bt_conn_index(conn));
}

static bool audit_allowed_now(struct bt_conn *conn) {
    return conn && atomic_test_bit(&audit_fresh, bt_conn_index(conn)) && audit_allowed(conn);
}

/* No reset command. Counts accumulate across physical retries in one boot.
 * A new physical selection invalidates all old per-connection eligibility.
 */
static void audit_disarm(void) {
    atomic_clear(&audit_fresh);
}

/* Index 0..12 maps to the following whitelisted standard ATT request methods. */
static const uint8_t audit_whitelist[] = {
    0x02, 0x04, 0x06, 0x08, 0x0a, 0x0c, 0x10, 0x12, 0x52, 0x0e, 0x20, 0x16, 0x18
};
BUILD_ASSERT(ARRAY_SIZE(audit_whitelist) == ARRAY_SIZE(audit_ops));

void ec34_audit_method(struct bt_conn *conn, uint8_t op, uint8_t err);
void ec34_audit_local(struct bt_conn *conn, uint16_t handle);

void ec34_audit_method(struct bt_conn *conn, uint8_t op, uint8_t err) {
#ifndef EC34_TEST_PRE_ONLY
    post_method(conn, op, err);
#endif
    if (!audit_allowed_now(conn)) return;
    for (size_t i=0; i<ARRAY_SIZE(audit_whitelist); ++i) {
        if (op != audit_whitelist[i]) continue;
        if (!err) {
            atomic_inc(&audit_ops[i]);
            atomic_clear(&audit_last_h);
            atomic_set(&audit_last_op, op);
        } else if (err == 0x0a) {
            /* Attribute Not Found often terminates discovery normally. */
            atomic_inc(&audit_endings);
        } else if (err <= 0x13 || err >= 0xfc) {
            atomic_inc(&audit_errors);
            atomic_set(&audit_error, err);
            atomic_set(&audit_error_op, op);
        }
        break;
    }
}

void ec34_audit_local(struct bt_conn *conn, uint16_t handle) {
#ifndef EC34_TEST_PRE_ONLY
    post_local(conn, handle);
#endif
    if (!audit_allowed_now(conn)) return;
    unsigned int i = audit_category(handle);
    if (i < ARRAY_SIZE(audit_services)) {
        atomic_inc(&audit_services[i]);
        atomic_set(&audit_last_h, handle);
        /* A primary-service enumeration alone is not a PnP ID read. */
        unsigned int op = atomic_get(&audit_last_op);
        if (handle == 27 && (op==8 || op==10 || op==12 || op==14 || op==32))
            atomic_inc(&audit_pnp);
        if (handle == 49) atomic_inc(&audit_fd);
        if (handle >= 45 && handle <= 55 && (handle & 1))
            atomic_set_bit(&audit_seen, (handle-45)/2);
    }
}

static int audit_status(const struct shell *sh, size_t argc, char **argv) {
    ARG_UNUSED(argc);
    ARG_UNUSED(argv);
#define AGET(x) ((unsigned int)atomic_get(&(x)))
    shell_print(sh, "EC34A/1 mtu=%u info=%u find=%u type=%u read=%u blob=%u group=%u write=%u cmd=%u multi=%u",
                AGET(audit_ops[0]), AGET(audit_ops[1]), AGET(audit_ops[2]), AGET(audit_ops[3]),
                AGET(audit_ops[4]), AGET(audit_ops[5]), AGET(audit_ops[6]), AGET(audit_ops[7]),
                AGET(audit_ops[8]), AGET(audit_ops[9]));
    shell_print(sh, "EC34A/1 gatt=%u gap=%u bas=%u dis=%u hid=%u fd72=%u var=%u prep=%u exec=%u",
                AGET(audit_services[0]), AGET(audit_services[1]), AGET(audit_services[2]),
                AGET(audit_services[3]), AGET(audit_services[4]), AGET(audit_services[5]),
                AGET(audit_ops[10]), AGET(audit_ops[11]), AGET(audit_ops[12]));
    shell_print(sh, "EC34A/1 op=%u handle=%u notfound=%u errors=%u err_op=%u err=%u opened=%u pnp=%u mode=%u seen=%u kind=%u post=%u",
                AGET(audit_last_op), AGET(audit_last_h), AGET(audit_endings),
                AGET(audit_errors), AGET(audit_error_op), AGET(audit_error),
                AGET(audit_open), AGET(audit_pnp), AGET(audit_fd), AGET(audit_seen), AGET(mode_kind), AGET(status_updates));
#undef AGET
    return 0;
}
SHELL_CMD_REGISTER(ec34att, NULL, "Read pre-pair ATT counts (no packet content)", audit_status);
