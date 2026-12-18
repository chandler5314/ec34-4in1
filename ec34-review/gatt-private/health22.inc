/* SPDX-License-Identifier: MIT
 * Only the selector changes the watchdog. Callback/shell counters are atomic.
 * All recovery is local to the validated EC34 peer. No pairing or settings
 * operations. In particular idle links need never send synthetic keypresses. */
extern bool ec34_watch22_allowed(void);
extern bool ec34_tx22_failed(void);
extern uint32_t ec34_tx22_probe(void);
extern bool ec34_tx22_probe_failed(uint32_t stamp);
extern void ec34_tx22_ready(void);
extern bool ec34_tx22_media(struct bt_conn *);
extern bool ec34_tx22_routed(void);
extern void ec34_refresh_endpoint(void);
/* The linked Thumb tests stub bt_conn_get_info at these pinned offsets. */
BUILD_ASSERT(offsetof(struct bt_conn_info,le.interval)==20);
BUILD_ASSERT(offsetof(struct bt_conn_info,state)==28);
extern atomic_t ec34_bolt_closes, ec34_bolt_reason;
extern atomic_t tx22_peak_ms, tx22_late, tx22_slow, tx22_done_count, tx22_errno;
extern atomic_t scan22_usb_changes, scan22_peak_ms, scan22_gaps;
extern atomic_t event22_peak, event22_full;
enum h22_stage { H22_IDLE, H22_SEEK, H22_AUTH, H22_SUB, H22_ROUTE, H22_OK, H22_TX };
static atomic_t h22_stage, h22_keep, h22_params, h22_int, h22_lat, h22_sup;
static atomic_t h22_auto_count, h22_auto_rc;
static atomic_t h22_l4, h22_kicks, h22_reason, h22_rc, h22_restores, h22_repairs;
static atomic_t h22_level, h22_sub, h22_seen, h22_age;
static struct {
    uint32_t generation, closes, since, last_kick, probe;
    uint8_t stage, subscription, retries, penalty;
    bool blocked;
} h22;

static bool h22_allowed(void) {
    return ec34_watch22_allowed() && active_profile==PILOT_SLOT &&
           !atomic_get(&waiting) && !atomic_get(&pilot_limited) &&
           !ec34_pairing_busy() && pilot_has_bond();
}

static bool h22_match(struct bt_conn *conn, struct bt_conn_info *info) {
    return conn && !bt_conn_get_info(conn,info) && info->state==BT_CONN_STATE_CONNECTED &&
           info->type==BT_CONN_TYPE_LE && info->role==BT_CONN_ROLE_PERIPHERAL &&
           info->id==ec34_local_id(PILOT_SLOT) &&
           !bt_addr_le_cmp(bt_conn_get_dst(conn),&profiles[PILOT_SLOT].peer);
}

/* Zephyr's default peripheral update is optional. A central sharing its
 * schedule with other devices can already have chosen an appropriate interval.
 * Do not override that schedule on a verified private Bolt link. Use ordinary
 * ZMK policy for slow/unknown links, ID0, pairing and unverified peers. */
bool ec34_keep22_schedule(struct bt_conn *conn, bool *track_auto) {
    struct bt_conn_info i;
    *track_auto = h22_allowed() && h22_match(conn,&i) && i.id==1;
    if (!*track_auto || bt_conn_get_security(conn)!=BT_SECURITY_L4 ||
        !ec34_hid_subscribed(conn)) return false;

    /* C548 with the mouse active: 7.5 ms interval, up to 60 skipped
     * events (457.5 ms idle spacing), 4 s supervision. Do not grant
     * the same skip count at longer intervals or change ZMK defaults. */
    bool c548 = i.le.interval==6 && i.le.latency==60 && i.le.timeout==400;
    bool baseline = i.le.interval>=6 && i.le.interval<=24 && i.le.latency<=30 &&
                    i.le.timeout>=50 && i.le.timeout<=600;
    if (!baseline && !c548) return false;
    atomic_inc(&h22_keep);
    return true;
}

/* Count the local submit result, not a reply from the receiver. */
void ec34_auto22_result(int rc) {
    atomic_set(&h22_auto_rc,rc);
    atomic_inc(&h22_auto_count);
}

static void h22_snapshot(const struct bt_conn_info *i, bool fresh) {
    int interval=atomic_set(&h22_int,i->le.interval);
    int latency=atomic_set(&h22_lat,i->le.latency);
    int timeout=atomic_set(&h22_sup,i->le.timeout);
    if (!fresh && (interval!=i->le.interval || latency!=i->le.latency ||
                   timeout!=i->le.timeout)) atomic_inc(&h22_params);
}

static void h22_phase(uint8_t stage, uint32_t now) {
    if (stage!=h22.stage) {
        h22.since=now;
        h22.retries=0;
        h22.stage=stage;
        atomic_set(&h22_stage,stage);
    }
    atomic_set(&h22_age,k_ticks_to_ms_floor32(now-h22.since));
}

void ec34_health22_reset(void) {
    h22.stage=H22_IDLE;
    h22.subscription=h22.retries=0;
    atomic_clear(&h22_stage);
    atomic_clear(&h22_sub);
    atomic_clear(&h22_level);
    atomic_clear(&h22_age);
    /* Keep the disconnect rate limit across rapid changes of mode. */
}

static bool h22_current(struct bt_conn *conn) {
    struct bt_conn_info i;
    return h22_allowed() && (uint32_t)atomic_get(&links)==h22.generation &&
           (uint32_t)atomic_get(&ec34_bolt_closes)==h22.closes && h22_match(conn,&i);
}

/* Require a persistent fault and verify it on the same retained connection
 * again immediately before the action. Never treat missing media CCC alone,
 * a slow scan, inactivity or a late single notification as a failed link. */
static void h22_relink(struct bt_conn *conn, uint32_t now, uint8_t cause) {
    if (h22.blocked || !h22_current(conn)) return;
    bool auth=bt_conn_get_security(conn)==BT_SECURITY_L4;
    if (cause==H22_AUTH ? auth :
        cause==H22_SUB ? (!auth || ec34_hid_subscribed(conn)) :
        cause==H22_TX ? (!auth || !ec34_hid_subscribed(conn) ||
                          !ec34_tx22_routed() || !ec34_tx22_failed() ||
                          !ec34_tx22_probe_failed(h22.probe)) : true) return;
    h22.last_kick=now;
    h22.blocked=true;
    if (h22.penalty<4) ++h22.penalty;
    atomic_inc(&h22_kicks);
    atomic_set(&h22_reason,cause);
    int rc=bt_conn_disconnect(conn,BT_HCI_ERR_REMOTE_USER_TERM_CONN);
    atomic_set(&h22_rc,rc);
}

void ec34_health22_poll(void) {
    if (!h22_allowed()) {
        ec34_health22_reset();
        return;
    }
    uint32_t now=(uint32_t)k_uptime_ticks();
    if (h22.blocked &&
        now-h22.last_kick >= k_ms_to_ticks_ceil32(15000U << (h22.penalty-1)))
        h22.blocked=false;
    uint32_t gen=(uint32_t)atomic_get(&links);
    uint32_t closed=(uint32_t)atomic_get(&ec34_bolt_closes);
    struct bt_conn *conn=zmk_ble_active_profile_conn();
    struct bt_conn_info i;
    if (!h22_match(conn,&i)) {
        if (conn) bt_conn_unref(conn);
        h22.subscription=0;
        atomic_clear(&h22_sub);
        atomic_clear(&h22_level);
        h22_phase(H22_SEEK,now);
        if (h22_allowed() && !zmk_ble_active_profile_is_connected()) ec34_adv22_poll();
        return;
    }
    bool fresh=h22.stage<=H22_SEEK || gen!=h22.generation || closed!=h22.closes;
    if (fresh) {
        h22.stage=H22_IDLE;
        h22.subscription=0;
        h22.generation=gen;
        h22.closes=closed;
        atomic_inc(&h22_seen);
    }
    h22_snapshot(&i,fresh);
    int level=bt_conn_get_security(conn);
    atomic_set(&h22_level,level);
    uint8_t sub=0;
    if (level==BT_SECURITY_L4) {
        if (ec34_hid_subscribed(conn)) sub|=1;
        if (ec34_tx22_media(conn)) sub|=2;
    }
    atomic_set(&h22_sub,sub);
    bool routed=ec34_tx22_routed();
    uint8_t stage=level!=BT_SECURITY_L4 ? H22_AUTH :
                  !(sub&1) ? H22_SUB : !routed ? H22_ROUTE :
                  ec34_tx22_failed() ? H22_TX : H22_OK;
    if (!routed) sub=0;
    if ((sub & ~h22.subscription) && h22_current(conn)) {
        ec34_tx22_ready();
        atomic_inc(&h22_restores);
    }
    h22.subscription=sub;
    if (stage==H22_TX && h22.stage!=H22_TX) h22.probe=ec34_tx22_probe();
    h22_phase(stage,now);
    uint32_t elapsed=now-h22.since;
    switch (stage) {
    case H22_AUTH:
        if (elapsed>=k_ms_to_ticks_ceil32(15000)) h22_relink(conn,now,stage);
        else if (h22.retries<2 && elapsed>=k_ms_to_ticks_ceil32(h22.retries ? 8000 : 3000)
                 && h22_current(conn)) {
            ++h22.retries;
            atomic_inc(&h22_l4);
            pilot_restore_security(conn);
        }
        break;
    case H22_SUB:
        if (elapsed>=k_ms_to_ticks_ceil32(12000)) h22_relink(conn,now,stage);
        break;
    case H22_ROUTE:
        if (elapsed>=k_ms_to_ticks_ceil32(2000) && !h22.retries && h22_current(conn)) {
            ++h22.retries;
            atomic_inc(&h22_repairs);
            ec34_refresh_endpoint();
        }
        break;
    case H22_TX:
        if (elapsed>=k_ms_to_ticks_ceil32(1000)) h22_relink(conn,now,stage);
        break;
    case H22_OK:
        if (elapsed>=k_ms_to_ticks_ceil32(60000)) {
            h22.penalty=0;
            h22.blocked=false;
        }
        break;
    default: break;
    }
    bt_conn_unref(conn);
}

static int h22_status(const struct shell *sh,size_t argc,char **argv) {
    ARG_UNUSED(argc);
    ARG_UNUSED(argv);
#define H22(x) ((unsigned int)atomic_get(&(x)))
    shell_print(sh,"EC34H/1 rev=221 ms=%u stage=%u age=%u level=%u sub=%u sessions=%u drops=%u reason=%u",
                k_uptime_get_32(),H22(h22_stage),H22(h22_age),H22(h22_level),H22(h22_sub),
                H22(h22_seen),H22(ec34_bolt_closes),H22(ec34_bolt_reason));
    shell_print(sh,"EC34H/1 interval=%u latency=%u sup=%u changes=%u kept=%u auth=%u edges=%u route=%u auto=%u rc_auto=%d",
                H22(h22_int),H22(h22_lat),H22(h22_sup),H22(h22_params),H22(h22_keep),
                H22(h22_l4),H22(h22_restores),H22(h22_repairs),
                H22(h22_auto_count),(int)atomic_get(&h22_auto_rc));
    shell_print(sh,"EC34H/1 done=%u peak=%u late=%u slow=%u err=%d usb=%u scan=%u gaps=%u",
                H22(tx22_done_count),H22(tx22_peak_ms),H22(tx22_late),H22(tx22_slow),
                (int)atomic_get(&tx22_errno),H22(scan22_usb_changes),H22(scan22_peak_ms),H22(scan22_gaps));
    shell_print(sh,"EC34H/1 adv=%u arc=%d relink=%u cause=%u rc=%d event=%u full=%u",
                H22(adv22_attempts),(int)atomic_get(&adv22_err),H22(h22_kicks),H22(h22_reason),
                (int)atomic_get(&h22_rc),H22(event22_peak),H22(event22_full));
#undef H22
    return 0;
}
SHELL_CMD_REGISTER(ec34health,NULL,"Read EC34 link health counters",h22_status);
