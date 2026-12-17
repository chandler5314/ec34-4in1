/* SPDX-License-Identifier: MIT
 * Fn + keypad decimal. Only a real ordinary BT1/2/3 selection can arm
 * this single-use request. Never enumerate or unpair a receiver identity.
 * The selector owns the transaction and reboots into USB on every exit.
 */
BUILD_ASSERT(PILOT_SLOT == 3 && BT_ID_DEFAULT == 0);
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT_CLASSIC));
extern uint32_t ec34_selected(void);
/* The pinned Zephyr host's path formatter. Values under bt/ are never read. */
extern void bt_settings_encode_key(char *path, size_t path_size, const char *subsys,
                                   const bt_addr_le_t *addr, const char *key);
bool ec34_ble_can_forget(uint32_t mode);
int ec34_ble_forget_selected(uint32_t mode);
bool ec34_ble_forget_paused(void);

struct forget19_target {
    struct zmk_ble_profile row;
    uint8_t mode, id;
};
static struct forget19_target forget19_latch;
static atomic_t forget19_armed, forget19_pause;

bool ec34_ble_forget_paused(void) { return atomic_get(&forget19_pause) != 0; }

static bool forget19_valid(const struct forget19_target *target, int expected_route) {
    if (target->mode < 1 || target->mode > 3 || target->id != BT_ID_DEFAULT ||
        ec34_output_override() != expected_route || ec34_pairing_busy() ||
        atomic_get(&waiting) || atomic_get(&submitted) || atomic_get(&pilot_limited)) return false;
    const uint8_t slot = target->mode - 1;
    const bt_addr_le_t *peer = &target->row.peer;
    if (active_profile != slot || ec34_local_id(slot) != target->id ||
        memcmp(&profiles[slot], &target->row, sizeof(target->row)) ||
        !memcmp(target->row.name, EC34_P18_MARK, sizeof(EC34_P18_MARK)) ||
        !memcmp(target->row.name, PILOT_MARK, sizeof(PILOT_MARK)) ||
        (peer->type != BT_ADDR_LE_PUBLIC && peer->type != BT_ADDR_LE_RANDOM) ||
        !bt_addr_le_is_identity(peer) || !bt_addr_cmp(&peer->a, BT_ADDR_ANY) ||
        !bt_addr_cmp(&peer->a, &BT_ADDR_LE_NONE->a)) return false;
    /* Refuse ambiguous records even if the other address has a different type. */
    for (size_t i=0; i<ARRAY_SIZE(profiles); ++i)
        if (i != slot && !bt_addr_cmp(&profiles[i].peer.a, &peer->a)) return false;
    return true;
}

struct forget19_count { const bt_addr_le_t *peer; unsigned int matches; };
static void forget19_visit(const struct bt_bond_info *info, void *ctx) {
    struct forget19_count *c=ctx;
    if (!bt_addr_le_cmp(c->peer,&info->addr)) ++c->matches;
}
static unsigned int forget19_bonds(const bt_addr_le_t *peer) {
    struct forget19_count count={.peer=peer};
    bt_foreach_bond(BT_ID_DEFAULT,forget19_visit,&count);
    return count.matches;
}

bool ec34_ble_can_forget(uint32_t mode) {
    /* One press producer, one selector consumer, serialized by switching.
     * Only RAM and the in-memory bond table are inspected here. */
    atomic_clear(&forget19_armed);
    if (mode < 1 || mode > 3 || ec34_ble_forget_paused()) return false;
    struct forget19_target t={.mode=mode,.id=ec34_local_id(mode-1),.row=profiles[mode-1]};
    if (!forget19_valid(&t,2) || forget19_bonds(&t.row.peer)!=1) return false;
    forget19_latch=t;
    atomic_set(&forget19_armed,1);
    return true;
}

struct forget19_scan {
    const char *profile;
    const char *bond;
    const struct zmk_ble_profile *expected;
    unsigned int rows, keys;
    bool bad;
};
static int forget19_row(const char *name, size_t len, settings_read_cb reader, void *arg, void *ctx) {
    struct forget19_scan *s=ctx;
    if (!name || !*name || !len) return 0;
    if (!strcmp(name,s->profile)) {
        struct zmk_ble_profile row;
        if (++s->rows!=1 || len!=sizeof(row) || reader(arg,&row,sizeof(row))!=sizeof(row) ||
            memcmp(&row,s->expected,sizeof(row))) s->bad=true;
    } else if (!strcmp(name,s->bond)) {
        ++s->keys;
    } else if (!strncmp(name,s->bond,strlen(s->bond)) && name[strlen(s->bond)]=='/') {
        /* A same-peer row on another local identity is never a safe target. */
        s->bad=true;
    }
    return 0;
}
static bool forget19_storage(const char *profile, const char *bond,
                             const struct zmk_ble_profile *expected, unsigned int keys) {
    /* An exact profile read in the same traversal witnesses the backend.
     * This Zephyr revision can return zero without delivering any rows. */
    struct forget19_scan s={.profile=profile,.bond=bond,.expected=expected};
    return !settings_load_subtree_direct(NULL,forget19_row,&s) &&
           !s.bad && s.rows==1 && s.keys==keys;
}

static int forget19_wait(const bt_addr_le_t *peer) {
    bool asked=false;
    for (int i=0; i<81; ++i) {
        struct bt_conn *conn=bt_conn_lookup_addr_le(BT_ID_DEFAULT,peer);
        if (!conn) return 0;
        struct bt_conn_info info;
        int rc=bt_conn_get_info(conn,&info);
        if (!rc && (info.id!=BT_ID_DEFAULT || info.type!=BT_CONN_TYPE_LE ||
                    info.role!=BT_CONN_ROLE_PERIPHERAL || !info.le.dst ||
                    bt_addr_le_cmp(peer,info.le.dst))) rc=-EPERM;
        if (!rc && info.state==BT_CONN_STATE_CONNECTED && !asked) {
            asked=true;
            rc=bt_conn_disconnect(conn,BT_HCI_ERR_REMOTE_USER_TERM_CONN);
            if (rc==-ENOTCONN) rc=0;
        }
        bt_conn_unref(conn);
        if (rc) return rc;
        /* Wait for the final reference and the GATT disconnect cleanup. */
        if (i<80) k_sleep(K_MSEC(25));
    }
    return -ETIMEDOUT;
}

int ec34_ble_forget_selected(uint32_t mode) {
    if (!atomic_cas(&forget19_armed,1,0)) return -EPERM;
    const struct forget19_target t=forget19_latch;
    const bt_addr_le_t *peer=&t.row.peer;
    if (mode!=t.mode || !forget19_valid(&t,3) || ec34_selected()!=0 ||
        forget19_bonds(peer)!=1 || ec34_ble_forget_paused()) return -EPERM;
    char path[]="ble/profiles/0";
    path[sizeof(path)-2]+=(char)(t.mode-1);
    char key[32]={0};
    bt_settings_encode_key(key,sizeof(key),"keys",peer,NULL);
    if (strlen(key)!=21 || strncmp(key,"bt/keys/",8) ||
        !forget19_storage(path,key,&t.row,1)) return -EIO;
    /* update_advertising() consults this flag until the USB reboot. */
    atomic_set(&forget19_pause,1);
    int rc=bt_le_adv_stop();
    if (rc) return rc;
    advertising_status=ZMK_ADV_NONE;
    rc=forget19_wait(peer);
    if (rc) return rc;
    if (!forget19_valid(&t,3) || ec34_selected()!=0 || forget19_bonds(peer)!=1)
        return -EPERM;
    rc=bt_unpair(BT_ID_DEFAULT,peer);
    if (rc) return rc;
    /* bt_unpair() does not propagate all NVS errors. Do not erase the
     * profile while a bond key is still present in RAM or storage. */
    if (forget19_bonds(peer) || !forget19_storage(path,key,&t.row,0)) return -EIO;
    struct zmk_ble_profile blank={0};
    rc=settings_save_one(path,&blank,sizeof(blank));
    if (rc || !forget19_storage(path,key,&blank,0)) return rc ? rc : -EIO;
    profiles[t.mode-1]=blank;
    return 0;
}
