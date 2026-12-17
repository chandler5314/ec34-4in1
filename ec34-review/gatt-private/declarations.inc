/* EC34 experimental GATT metadata. Field semantics are provisional.
 * Fields 1 and 2 draw from the keyboard's service data.
 * Fields 4 and 5 use the local public revision and model.
 * The final write requires a selected, bonded L4 connection
 * and a preceding authenticated status on that connection.
 * Only event counters and lengths are exposed.
 * No peer identity or notice value is retained.
 */
static ssize_t trial_meta(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                          void *buf, uint16_t len, uint16_t offset,
                          const void *value, uint16_t size, unsigned int bit) {
    ssize_t n = bt_gatt_attr_read(conn, attr, buf, len, offset, value, size);
    if (offset==0 && n==size && atomic_get(&pilot_limited) &&
        zmk_ble_active_profile_is_open() && bt_conn_get_security(conn)==BT_SECURITY_L1)
        atomic_set_bit(&metadata_reads[bt_conn_index(conn)], bit);
    return n;
}
static ssize_t trial_header(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                            void *buf, uint16_t len, uint16_t offset) {
    if (!pilot_target(conn)) return BT_GATT_ERR(BT_ATT_ERR_READ_NOT_PERMITTED);
    return trial_meta(conn, attr, buf, len, offset, &pilot_keyboard_data[2], 2, 0);
}
static ssize_t trial_feature(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                             void *buf, uint16_t len, uint16_t offset) {
    if (!pilot_target(conn)) return BT_GATT_ERR(BT_ATT_ERR_READ_NOT_PERMITTED);
    return trial_meta(conn, attr, buf, len, offset, &pilot_keyboard_data[4], 1, 1);
}
static ssize_t trial_revision(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                              void *buf, uint16_t len, uint16_t offset) {
    if (!pilot_target(conn)) return BT_GATT_ERR(BT_ATT_ERR_READ_NOT_PERMITTED);
    static const uint8_t revision[] = { BT_BYTES_LIST_LE16(CONFIG_BT_DIS_PNP_VER) };
    return trial_meta(conn, attr, buf, len, offset, revision, sizeof(revision), 2);
}
static ssize_t trial_model(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                           void *buf, uint16_t len, uint16_t offset) {
    if (!pilot_target(conn)) return BT_GATT_ERR(BT_ATT_ERR_READ_NOT_PERMITTED);
    static const char model[] = CONFIG_BT_DIS_MODEL_NUMBER_STR;
    BUILD_ASSERT(sizeof(model) == 5);
    return trial_meta(conn, attr, buf, len, offset, model, sizeof(model)-1, 3);
}
static bool pilot_has_bond(void);
/* V13 observed one write here after a successful L4 status on the same
 * selected link. Model a transient notice; no settings, identity, pairing,
 * authorization or input effects. Never inspect or retain the value. */
static ssize_t trial_notice(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                                       const void *buf, uint16_t len, uint16_t offset, uint8_t flags) {
    ARG_UNUSED(attr); ARG_UNUSED(buf);
    if (!conn || flags || ec34_output_override()!=2 ||
        bt_conn_get_security(conn)!=BT_SECURITY_L4 ||
        !pilot_target(conn) || zmk_ble_active_profile_is_open() || !pilot_has_bond())
        return BT_GATT_ERR(BT_ATT_ERR_WRITE_NOT_PERMITTED);
    unsigned int i=bt_conn_index(conn);
    if (!atomic_get(&status_gate[i])) return BT_GATT_ERR(BT_ATT_ERR_WRITE_NOT_PERMITTED);
    if (offset) return BT_GATT_ERR(BT_ATT_ERR_INVALID_OFFSET);
    atomic_set(&notice_size,len);
    if (len!=4) return BT_GATT_ERR(BT_ATT_ERR_INVALID_ATTRIBUTE_LEN);
    if (!atomic_cas(&status_gate[i],1,0)) return BT_GATT_ERR(BT_ATT_ERR_WRITE_NOT_PERMITTED);
    atomic_inc(&notices);
    return len;
}
#define TRIAL_UUID(n) BT_UUID_DECLARE_128(BT_UUID_128_ENCODE(0xfd720000U | (n), 0x0000, 0x1000, 0x8000, 0x011f2000046d))
#define TRIAL_R(n, fn) BT_GATT_CHARACTERISTIC(TRIAL_UUID(n), BT_GATT_CHRC_READ, BT_GATT_PERM_READ, fn, NULL, NULL)
#define TRIAL_W(n, fn) BT_GATT_CHARACTERISTIC(TRIAL_UUID(n), BT_GATT_CHRC_WRITE, BT_GATT_PERM_WRITE, NULL, fn, NULL)
BT_GATT_SERVICE_DEFINE(zz_ec34_mode,
    BT_GATT_PRIMARY_SERVICE(BT_UUID_DECLARE_16(0xfd72)),
    BT_GATT_CHARACTERISTIC(TRIAL_UUID(1), BT_GATT_CHRC_READ, BT_GATT_PERM_READ, trial_header, NULL, NULL),
    BT_GATT_CHARACTERISTIC(TRIAL_UUID(2), BT_GATT_CHRC_READ, BT_GATT_PERM_READ, trial_feature, NULL, NULL),
    TRIAL_W(3, mode_write),
    TRIAL_R(4, trial_revision), TRIAL_R(5, trial_model), TRIAL_W(6, trial_notice));
#undef TRIAL_W
#undef TRIAL_R
#undef TRIAL_UUID

