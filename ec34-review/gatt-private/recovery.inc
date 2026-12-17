/* Physical repair on a USB-only boot. Never use a wildcard with bt_unpair.
 * This function is called only by the selector's single-threaded worker.
 * Refuse ordinary profiles, shared peers, active links, or current sessions.
 */
int ec34_repair_local_four(void);
int ec34_repair_local_four(void) {
    struct zmk_ble_profile *slot = &profiles[PILOT_SLOT];
    const bt_addr_le_t peer=slot->peer;
    if (ec34_output_override()!=1 || active_profile>=PILOT_SLOT ||
        ec34_pairing_busy() || atomic_get(&completions) || atomic_get(&waiting) ||
        !pilot_available() || zmk_ble_profile_is_open(PILOT_SLOT) ||
        (peer.type!=BT_ADDR_LE_PUBLIC && peer.type!=BT_ADDR_LE_RANDOM) ||
        !bt_addr_le_is_identity(&peer) ||
        !bt_addr_le_cmp(&peer,BT_ADDR_LE_ANY) || !bt_addr_le_cmp(&peer,BT_ADDR_LE_NONE) ||
        !bt_addr_cmp(&peer.a, BT_ADDR_ANY) || !bt_addr_cmp(&peer.a,&BT_ADDR_LE_NONE->a)) return -EPERM;
    for (int i=0;i<ARRAY_SIZE(profiles);i++) {
        if (i!=PILOT_SLOT && !bt_addr_cmp(&slot->peer.a,&profiles[i].peer.a)) return -EEXIST;
    }
    struct bt_conn *conn=bt_conn_lookup_addr_le(BT_ID_DEFAULT,&peer);
    if (conn) {
        bt_conn_unref(conn);
        return -EBUSY;
    }
    if (pilot_has_bond()) {
        int rc=bt_unpair(BT_ID_DEFAULT,&peer);
        if (rc) return rc;
        if (pilot_has_bond()) return -EIO;
    }
    struct zmk_ble_profile blank={0};
    int rc=settings_save_one("ble/profiles/" STRINGIFY(PILOT_SLOT),&blank,sizeof(blank));
    atomic_set(&profile_err,rc);
    if(rc) return rc;
    *slot=blank;
    return 0;
}
