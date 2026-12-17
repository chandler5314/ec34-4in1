/* SPDX-License-Identifier: MIT
 * EC34 device side interoperability experiment. Included by the pinned ZMK ble.c.
 * An unauthenticated mode request is a hint only. It never authorizes input.
 */
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/shell/shell.h>
#include <zephyr/sys/atomic.h>
#include <zmk/endpoints.h>

#define PILOT_SLOT 3
#define PILOT_MARK "EC34 FD72"
BUILD_ASSERT(ZMK_BLE_PROFILE_COUNT > PILOT_SLOT);
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT_SMP_SC_ONLY) && IS_ENABLED(CONFIG_BT_SMP_SC_PAIR_ONLY));
BUILD_ASSERT(IS_ENABLED(CONFIG_BT_SMP_ENFORCE_MITM));
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT_KEYS_OVERWRITE_OLDEST));
BUILD_ASSERT(!IS_ENABLED(CONFIG_ZMK_BLE_CLEAR_BONDS_ON_START));
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT_SMP_ALLOW_UNAUTH_OVERWRITE));
BUILD_ASSERT(!IS_ENABLED(CONFIG_LOG));
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT_GATT_AUTO_SEC_REQ));
BUILD_ASSERT(!IS_ENABLED(CONFIG_TAKO_REGOUT0_3V));

extern bool ec34_hid_subscribed(struct bt_conn *conn);
extern int ec34_output_override(void);
extern atomic_t ec34_reports;
static const struct bt_conn_auth_cb bolt_auth;
/* Each connection uses the pairing policy selected when the link was established. */
static atomic_t connection_slot[CONFIG_BT_MAX_CONN];
static atomic_t normal_peer;
static atomic_t profile_err, adv_err;
/* No addresses, passkey digits or credential material in the diagnostics. */
static atomic_t mode_reads, mode_err, reject_cause, key_err;
static atomic_t links, writes, rejects, accepted, completions, failures, sec_err, last_level;
static atomic_t hint_peer, keypress_enabled, confirming, waiting, submitted, last_drop;
static struct k_spinlock pin_lock;
static uint32_t input_value;
static unsigned int input_len;

/* Signal PIN entry on the existing LED without echoing digits or their count. */
bool ec34_waiting_digits(void) {
    return active_profile == PILOT_SLOT && atomic_get(&waiting) != 0;
}

bool ec34_pairing_busy(void) {
    return atomic_get(&confirming) || atomic_get(&normal_peer);
}

static bool selected_link(struct bt_conn *conn) {
    return atomic_get(&connection_slot[bt_conn_index(conn)]) == active_profile + 1;
}

static bool pilot_available(void) {
    return zmk_ble_profile_is_open(PILOT_SLOT) ||
           !memcmp(profiles[PILOT_SLOT].name, PILOT_MARK, sizeof(PILOT_MARK));
}

static bool pilot_match(struct bt_conn *conn) {
    return atomic_get(&hint_peer) == bt_conn_index(conn) + 1;
}

static bool pilot_target(struct bt_conn *conn) {
    if (active_profile != PILOT_SLOT || !selected_link(conn) || !pilot_available() ||
        ec34_output_override() == 3 || ec34_output_override() == 1) {
        return false;
    }
    int existing = zmk_ble_profile_index(bt_conn_get_dst(conn));
    return zmk_ble_active_profile_is_open() ? existing < 0 : existing == PILOT_SLOT;
}

/* Own name, keyboard appearance and supported services. No borrowed VID, PID or model. */
static const struct bt_data pilot_data[] = {
    BT_DATA_BYTES(BT_DATA_FLAGS, BT_LE_AD_GENERAL | BT_LE_AD_NO_BREDR),
    BT_DATA_BYTES(BT_DATA_GAP_APPEARANCE, BT_BYTES_LIST_LE16(CONFIG_BT_DEVICE_APPEARANCE)),
    BT_DATA_BYTES(BT_DATA_UUID16_SOME, BT_UUID_16_ENCODE(BT_UUID_HIDS_VAL),
                  BT_UUID_16_ENCODE(BT_UUID_BAS_VAL), BT_UUID_16_ENCODE(0xfd72)),
};

/* Advertise our own complete set of 16-bit primary services during initial
 * discovery. CSS 1.1 excludes GAP/GATT. The offline ELF audit checks the
 * linked database so a new service cannot silently make the list incomplete.
 * During limited discovery only, test HID and FD72 adjacent in the list.
 * Keep ordinary profiles and the general advertisement unchanged. */
BUILD_ASSERT(IS_ENABLED(CONFIG_BT_DIS) && IS_ENABLED(CONFIG_BT_BAS));
static const struct bt_data pilot_services =
    BT_DATA_BYTES(BT_DATA_UUID16_ALL, BT_UUID_16_ENCODE(BT_UUID_HIDS_VAL),
                  BT_UUID_16_ENCODE(0xfd72), BT_UUID_16_ENCODE(BT_UUID_BAS_VAL),
                  BT_UUID_16_ENCODE(BT_UUID_DIS_VAL));

/* Experimental scan response on a physically opened, unbound slot only.
 * The service data layout is a compatibility hypothesis based on public
 * keyboard observations, not a published vendor spec. Advertise the same
 * product number that this board provides in its own DIS PnP ID. Do not
 * copy a reference device's ID, address, pairing data or manufacturer AD.
 * The final byte has varied across public examples. Use zero for the
 * unknown field, consistent with an observed keyboard and our 0 dBm build.
 * The normal L4 and passkey gates are independent of this metadata. */
BUILD_ASSERT(IS_ENABLED(CONFIG_BT_DIS_PNP) && CONFIG_BT_DIS_PNP_PID == 0x615e);
BUILD_ASSERT(CONFIG_BT_DEVICE_APPEARANCE == 961 && CONFIG_BT_DEVICE_NAME_MAX <= 17);
static const uint8_t pilot_keyboard_data[] = {
    BT_UUID_16_ENCODE(0xfd72), 0x10, 0x01, 0x01,
    BT_BYTES_LIST_LE16(CONFIG_BT_DIS_PNP_PID), 0x01, 0x01, 0x00
};
static const int8_t pilot_tx_dbm = CONFIG_BT_CTLR_TX_PWR_DBM;
BUILD_ASSERT(sizeof(pilot_keyboard_data) == 10);

/* Only the physical selector arms this window. A restored boot profile and
 * bonded reconnects keep normal advertising. Switching and expiry are
 * serialized by the same selector worker. */
static atomic_t pilot_limited;
bool ec34_bolt_arm(bool enable) {
    return atomic_set(&pilot_limited, enable && zmk_ble_profile_is_open(PILOT_SLOT));
}

int update_advertising(void);
int ec34_bolt_expire(void) {
    if (active_profile != PILOT_SLOT || !zmk_ble_profile_is_open(PILOT_SLOT)) {
        atomic_clear(&pilot_limited);
        return 0;
    }
    /* Restart to restore both the flags and the 100–150 ms interval.
     * A failed stop is retried, and a failed start retries only the start. */
    if (atomic_get(&pilot_limited) && advertising_status == ZMK_ADV_CONN) {
        int rc = bt_le_adv_stop();
        if (rc) {
            atomic_set(&adv_err, rc);
            return rc;
        }
        advertising_status = ZMK_ADV_NONE;
    }
    atomic_clear(&pilot_limited);
    int rc = update_advertising();
    atomic_set(&adv_err, rc);
    return rc;
}

static int pilot_advertise(void) {
    if (active_profile != PILOT_SLOT) {
        return bt_le_adv_start(ZMK_ADV_CONN_NAME, zmk_ble_ad, ARRAY_SIZE(zmk_ble_ad), NULL, 0);
    }
    struct bt_le_adv_param param = *ZMK_ADV_CONN_NAME;
    struct bt_data ad[ARRAY_SIZE(pilot_data)+1];
    struct bt_data sd[3];
    char name[CONFIG_BT_DEVICE_NAME_MAX + 1] = {0};
    size_t ad_n = ARRAY_SIZE(pilot_data), sd_n = 0;
    memcpy(ad, pilot_data, sizeof(pilot_data));
    static const uint8_t flags = BT_LE_AD_LIMITED | BT_LE_AD_NO_BREDR;
    if (atomic_get(&pilot_limited) && zmk_ble_profile_is_open(PILOT_SLOT)) {
        ad[0].data = &flags;
        ad[2] = pilot_services;
        param.interval_min = 0x0030; /* 30 ms in 0.625 ms units */
        param.interval_max = 0x0050; /* 50 ms */
        /* Explicit names avoid Zephyr auto-inserting a second name and
         * rejecting the response. Both legacy blocks are at most 31 bytes.
         * Use a fixed name snapshot while the controller copies both blocks. */
        param.options &= ~(BT_LE_ADV_OPT_USE_NAME | BT_LE_ADV_OPT_FORCE_NAME_IN_AD);
        const char *current = bt_get_name();
        if (current) strncpy(name, current, sizeof(name)-1);
        size_t n = strlen(name);
        if (!n) {
            memcpy(name, CONFIG_BT_DEVICE_NAME, sizeof(CONFIG_BT_DEVICE_NAME));
            n = sizeof(CONFIG_BT_DEVICE_NAME) - 1;
        }
        if (n <= 12) {
            ad[ad_n++] = (struct bt_data)BT_DATA(BT_DATA_NAME_COMPLETE, name, n);
        }
        sd[sd_n++] = (struct bt_data)BT_DATA(BT_DATA_NAME_COMPLETE, name, n);
        sd[sd_n++] = (struct bt_data)BT_DATA(BT_DATA_SVC_DATA16, pilot_keyboard_data,
                                           sizeof(pilot_keyboard_data));
        if (n <= 14) {
            sd[sd_n++] = (struct bt_data)BT_DATA(BT_DATA_TX_POWER, &pilot_tx_dbm, 1);
        }
    }
    int rc = bt_le_adv_start(&param, ad, ad_n, sd_n ? sd : NULL, sd_n);
    atomic_set(&adv_err, rc);
    return rc;
}

static ssize_t mode_read(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                         void *buf, uint16_t len, uint16_t offset) {
    if (!pilot_target(conn)) {
        return BT_GATT_ERR(BT_ATT_ERR_READ_NOT_PERMITTED);
    }
    atomic_inc(&mode_reads);
    uint8_t mode = pilot_match(conn) ? 2 : 0;
    return bt_gatt_attr_read(conn, attr, buf, len, offset, &mode, sizeof(mode));
}

static ssize_t mode_denied(uint8_t att_error) {
    atomic_set(&mode_err, att_error);
    return BT_GATT_ERR(att_error);
}

static ssize_t mode_write(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                          const void *buf, uint16_t len, uint16_t offset, uint8_t flags) {
    if (!pilot_target(conn) || (flags & BT_GATT_WRITE_FLAG_PREPARE)) {
        return mode_denied(BT_ATT_ERR_WRITE_NOT_PERMITTED);
    }
    if (offset) {
        return mode_denied(BT_ATT_ERR_INVALID_OFFSET);
    }
    if (len != 1) {
        return mode_denied(BT_ATT_ERR_INVALID_ATTRIBUTE_LEN);
    }
    if (*(const uint8_t *)buf != 2) {
        return mode_denied(BT_ATT_ERR_VALUE_NOT_ALLOWED);
    }
    if (!atomic_cas(&hint_peer, 0, bt_conn_index(conn) + 1) && !pilot_match(conn)) {
        return mode_denied(BT_ATT_ERR_WRITE_NOT_PERMITTED);
    }
    atomic_clear(&mode_err);
    atomic_inc(&writes);
    return len;
}

/* Public observation of mouse mode selection, not verified for a hardware keyboard. */
BT_GATT_SERVICE_DEFINE(zz_ec34_mode,
    BT_GATT_PRIMARY_SERVICE(BT_UUID_DECLARE_16(0xfd72)),
    BT_GATT_CHARACTERISTIC(BT_UUID_DECLARE_128(
        BT_UUID_128_ENCODE(0xfd720003, 0x0000, 0x1000, 0x8000, 0x011f2000046d)),
        BT_GATT_CHRC_WRITE | BT_GATT_CHRC_WRITE_WITHOUT_RESP | BT_GATT_CHRC_READ,
        BT_GATT_PERM_WRITE | BT_GATT_PERM_READ, mode_read, mode_write, NULL));

static bool pilot_has_bond(void);
static int pilot_status(const struct shell *sh, size_t argc, char **argv) {
    int level = 0, subscribed = 0, online = 0;
    if (active_profile == PILOT_SLOT) {
        struct bt_conn *conn = zmk_ble_active_profile_conn();
        if (conn) {
            struct bt_conn_info info;
            if (!bt_conn_get_info(conn, &info) && info.state == BT_CONN_STATE_CONNECTED) {
                online = 1;
                level = bt_conn_get_security(conn);
                subscribed = ec34_hid_subscribed(conn);
            }
            bt_conn_unref(conn);
        }
    }
    bool bonded = pilot_has_bond();
    shell_print(sh, "EC34B/2 adv_err=%d save_err=%d mode_reads=%d mode_err=%d cause=%d key_err=%d bond=%d",
                (int)atomic_get(&adv_err), (int)atomic_get(&profile_err), (int)atomic_get(&mode_reads),
                (int)atomic_get(&mode_err), (int)atomic_get(&reject_cause), (int)atomic_get(&key_err), bonded);
    shell_print(sh, "slot=%d slot4=%s fd72_adv=%d links=%d mode_writes=%d mode_live=%d limited=%d",
                active_profile + 1, zmk_ble_profile_is_open(PILOT_SLOT) ? "free" :
                (pilot_available() ? "bound" : "occupied"),
                active_profile == PILOT_SLOT && advertising_status == ZMK_ADV_CONN,
                (int)atomic_get(&links), (int)atomic_get(&writes), !!atomic_get(&hint_peer),
                active_profile == PILOT_SLOT && advertising_status == ZMK_ADV_CONN &&
                zmk_ble_profile_is_open(PILOT_SLOT) && atomic_get(&pilot_limited));
    shell_print(sh, "accept=%d reject=%d waiting=%d complete=%d failed=%d last_level=%d sec_err=%d drop=%d",
                (int)atomic_get(&accepted), (int)atomic_get(&rejects), (int)atomic_get(&waiting),
                (int)atomic_get(&completions), (int)atomic_get(&failures), (int)atomic_get(&last_level),
                (int)atomic_get(&sec_err), (int)atomic_get(&last_drop));
    struct zmk_endpoint_instance ep = zmk_endpoint_get_selected();
    bool routed = ep.transport == ZMK_TRANSPORT_BLE && ep.ble.profile_index == PILOT_SLOT;
    shell_print(sh, "online=%d level=%d hid_ccc=%d route4=%d ready=%d queued=%d",
                online, level, subscribed, routed, bonded && routed && online && level == BT_SECURITY_L4 && subscribed,
                (int)atomic_get(&ec34_reports));
    return 0;
}
SHELL_CMD_REGISTER(bolt, NULL, "Read EC34 FD72 pilot counters (no key data)", pilot_status);
