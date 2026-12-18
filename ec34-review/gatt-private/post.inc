/* SPDX-License-Identifier: MIT
 * EC34 fixed GATT table, handles 1..55. Include after pilot.inc.
 * Per-boot counts. Record visits before permission checks, not response data.
 * No packet, key, identity, HID value or requested handle reaches this code.
 */
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT_GATT_DYNAMIC_DB));
static atomic_t post_op[CONFIG_BT_MAX_CONN], post_h[CONFIG_BT_MAX_CONN];
static atomic_t post_last_op, post_last_h, post_err, post_err_op, post_err_h;
static atomic_t post_methods, post_reads, post_writes, post_errors, post_end;
static atomic_t post_services[6], post_fd_read, post_fd_write, post_info, post_map;
static atomic_t post_refs, post_ccc, post_inputs, post_dis;

static bool post_allowed(struct bt_conn *conn) {
    if (!conn || active_profile != PILOT_SLOT || ec34_output_override() != 2 ||
        bt_conn_get_security(conn) != BT_SECURITY_L4 || !pilot_target(conn)) return false;
    if (zmk_ble_profile_is_open(PILOT_SLOT))
        return pilot_match(conn) && atomic_get(&submitted) && atomic_get(&confirming);
    return pilot_has_bond();
}

static bool post_read_op(uint8_t op) {
    return op == 0x08 || op == 0x0a || op == 0x0c || op == 0x0e || op == 0x20;
}

static bool post_write_op(uint8_t op) {
    return op == 0x12 || op == 0x52 || op == 0x16 || op == 0x18;
}

static void post_method(struct bt_conn *conn, uint8_t op, uint8_t err) {
    if (!conn) return;
    unsigned int i = bt_conn_index(conn);
    if (!post_allowed(conn)) {
        atomic_clear(&post_op[i]);
        return;
    }
    if (err) {
        if (!op || op != atomic_get(&post_op[i])) return;
        if (err == 0x0a) {
            atomic_inc(&post_end);
        } else if (err <= 0x13 || err >= 0xfc) {
            atomic_inc(&post_errors);
            atomic_set(&post_err_op, op);
            atomic_set(&post_err_h, atomic_get(&post_h[i]));
            atomic_set(&post_err, err);
        }
        return;
    }
    atomic_clear(&post_op[i]);
    if (post_read_op(op)) atomic_inc(&post_reads);
    else if (post_write_op(op)) atomic_inc(&post_writes);
    else if (op != 0x02 && op != 0x04 && op != 0x06 && op != 0x10) return;
    atomic_clear(&post_h[i]);
    atomic_set(&post_op[i], op);
    atomic_set(&post_last_op, op);
    atomic_clear(&post_last_h);
    atomic_inc(&post_methods);
}

static void post_local(struct bt_conn *conn, uint16_t h) {
    if (!h || h > 55 || !post_allowed(conn)) return;
    unsigned int i = bt_conn_index(conn);
    uint8_t op = atomic_get(&post_op[i]);
    if (!op) return;
    atomic_set(&post_h[i], h);
    atomic_set(&post_last_h, h);
    unsigned int service = h <= 8 ? 0 : h <= 15 ? 1 : h <= 20 ? 2 :
                           h <= 27 ? 3 : h <= 42 ? 4 : 5;
    atomic_inc(&post_services[service]);
    /* Operation-specific bitmaps. Discovery alone never sets these. */
    if (post_read_op(op)) {
        if (h == 30) atomic_inc(&post_info);
        if (h == 32) atomic_inc(&post_map);
        if (h == 36 || h == 40) atomic_set_bit(&post_refs, h == 40 ? 1 : 0);
        if (h == 34 || h == 38) atomic_set_bit(&post_inputs, h == 38 ? 1 : 0);
        if (h == 23 || h == 25 || h == 27) atomic_set_bit(&post_dis, (h-23)/2);
        if (h >= 45 && (h & 1)) atomic_set_bit(&post_fd_read, (h-45)/2);
    } else if (op == 0x12 || op == 0x52) {
        if (h == 35 || h == 39) atomic_set_bit(&post_ccc, h == 39 ? 1 : 0);
        if (h >= 45 && (h & 1)) atomic_set_bit(&post_fd_write, (h-45)/2);
    }
}

static int post_status(const struct shell *sh, size_t argc, char **argv) {
    ARG_UNUSED(argc);
    ARG_UNUSED(argv);
#define PGET(a) ((unsigned int)atomic_get(&(a)))
    extern atomic_t ec34_media_sent, ec34_media_errors, ec34_media_no_ccc, ec34_media_old;
    extern atomic_t ec34_bolt_closes, ec34_bolt_reason;
    extern atomic_t tx21_stale, tx21_overflow, tx21_timeout, tx21_errors, tx21_resets, tx21_exhausted;
    shell_print(sh, "EC34T/1 stale=%u overflow=%u timeout=%u errors=%u zeros=%u exhausted=%u rev=221",
                PGET(tx21_stale), PGET(tx21_overflow), PGET(tx21_timeout), PGET(tx21_errors),
                PGET(tx21_resets), PGET(tx21_exhausted));
    shell_print(sh, "EC34M/1 sent=%u errors=%u no_ccc=%u legacy=%u closes=%u reason=%u",
                PGET(ec34_media_sent), PGET(ec34_media_errors), PGET(ec34_media_no_ccc),
                PGET(ec34_media_old), PGET(ec34_bolt_closes), PGET(ec34_bolt_reason));
    shell_print(sh, "EC34P/1 n=%u r=%u w=%u op=%u h=%u errors=%u end=%u err=%u eop=%u eh=%u",
                PGET(post_methods), PGET(post_reads), PGET(post_writes), PGET(post_last_op),
                PGET(post_last_h), PGET(post_errors), PGET(post_end), PGET(post_err),
                PGET(post_err_op), PGET(post_err_h));
    shell_print(sh, "EC34P/1 gatt=%u gap=%u bas=%u dis=%u hid=%u fd72=%u dir=%u tries=%u drc=%d",
                PGET(post_services[0]), PGET(post_services[1]), PGET(post_services[2]),
                PGET(post_services[3]), PGET(post_services[4]), PGET(post_services[5]),
                PGET(direct_now), PGET(direct_count), (int)atomic_get(&direct_err));
    shell_print(sh, "EC34P/1 info=%u map=%u ref=%u input=%u ccc=%u dr=%u fr=%u fw=%u rx6=%u len6=%u",
                PGET(post_info), PGET(post_map), PGET(post_refs), PGET(post_inputs),
                PGET(post_ccc), PGET(post_dis), PGET(post_fd_read), PGET(post_fd_write),
                PGET(notices), PGET(notice_size));
#undef PGET
    return 0;
}
SHELL_CMD_REGISTER(ec34post, NULL, "EC34 L4 service counts only", post_status);
