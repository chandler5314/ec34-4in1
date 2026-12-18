/* EC34 four-output selector. A hardware key release is the only command source. */
#define DT_DRV_COMPAT ec34_output_select
#include <errno.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/reboot.h>
#include <zephyr/shell/shell.h>
#include <drivers/behavior.h>
#include <zmk/behavior.h>
#include <zmk/usb.h>
#include <zmk/hid.h>
#include "choice.h"
#include "battery22.h"

extern int ec34_choice_save(uint32_t mode);
extern uint32_t ec34_selected(void);
static atomic_t current_mode = ATOMIC_INIT(EC34_AUTO), last_rc, switching, ready;
static atomic_t route = ATOMIC_INIT(3);
K_MSGQ_DEFINE(change_queue, sizeof(uint32_t), 1, 4);
int ec34_output_override(void) { return (int)atomic_get(&route); }

#if defined(CONFIG_ZMK_BLE)
#include <zmk/ble.h>
#include <zmk/endpoints.h>
extern bool ec34_pairing_busy(void);
extern bool ec34_bolt_arm(bool enable);
extern int ec34_bolt_expire(void);
extern void ec34_refresh_endpoint(void);
static uint8_t ordinary_slot;
static atomic_t ble_loaded;
void ec34_ble_settings_loaded(void) { atomic_set(&ble_loaded,1); }
static bool keys_up(void) {
    const struct zmk_hid_keyboard_report *k = zmk_hid_get_keyboard_report();
    const struct zmk_hid_consumer_report *c = zmk_hid_get_consumer_report();
    if (k->body.modifiers) return false;
    for (int i=0; i<ARRAY_SIZE(k->body.keys); ++i) if (k->body.keys[i]) return false;
    for (int i=0; i<ARRAY_SIZE(c->body.keys); ++i) if (c->body.keys[i]) return false;
    return true;
}
static int apply_ble(uint32_t mode) {
    if (ec34_pairing_busy()) return -EBUSY;
    uint8_t slot = mode >= 1 && mode <= EC34_BOLT ? mode-1 : ordinary_slot;
    int prev = atomic_set(&route,3);
    ec34_refresh_endpoint();
    int rc = zmk_ble_prof_select(slot);
    if (rc) {
        atomic_set(&route,prev);
        ec34_refresh_endpoint();
        return rc;
    }
    if (slot < 3) ordinary_slot=slot;
    atomic_set(&route, mode==EC34_AUTO ? 0 : mode==EC34_USB ? 1 : 2);
    atomic_set(&current_mode,mode);
    ec34_refresh_endpoint();
    return 0;
}
#else
extern bool ec34_uni_keys_up(void);
extern int ec34_uni_pause(void);
extern void ec34_uni_resume(void);
extern bool ec34_uni_online(void);
#define keys_up ec34_uni_keys_up
#endif

static int apply_request(uint32_t mode) {
    if (!ec34_choice_valid_mode(mode) || !keys_up()) return -EINVAL;
    int rc;
#if defined(CONFIG_ZMK_BLE)
    if (ec34_pairing_busy()) return -EBUSY;
    if (mode != EC34_UNI) {
        uint32_t old = atomic_get(&current_mode);
        uint8_t original_slot=ordinary_slot;
        rc = apply_ble(mode);
        if (rc) return rc;
        rc = ec34_choice_save(mode);
        if (rc) {
            ordinary_slot=original_slot;
            (void)apply_ble(old);
        }
        return rc;
    }
    int prev = atomic_set(&route,3);
    ec34_refresh_endpoint();
    /* Let Zephyr's delayed BT settings and the final releases drain. */
    k_sleep(K_MSEC(CONFIG_BT_SETTINGS_DELAYED_STORE_MS + 200));
    if (ec34_pairing_busy()) rc=-EBUSY;
    else rc=ec34_choice_save(mode);
    if (rc) {
        atomic_set(&route,prev);
        ec34_refresh_endpoint();
        return rc;
    }
#else
    if (mode == EC34_UNI) return 0;
    rc = ec34_uni_pause();
    if (!rc) rc = ec34_choice_save(mode);
    if (rc) { ec34_uni_resume(); return rc; }
#endif
    /* ZMK's normal reset path. No bootloader flag, no UICR or bond changes. */
    k_sleep(K_MSEC(40));
    sys_reboot(SYS_REBOOT_WARM);
    return 0;
}

static void initialize_mode(void) {
    uint32_t mode = ec34_selected();
#if defined(CONFIG_ZMK_BLE)
    int idx=zmk_ble_active_profile_index();
    ordinary_slot = idx >= 0 && idx < 3 ? idx : 0;
    int rc = mode == EC34_UNI ? -ENOEXEC : apply_ble(mode);
    if (rc) {
        atomic_set(&last_rc,rc);
        atomic_set(&route,0);
        atomic_set(&current_mode,EC34_AUTO);
        ec34_refresh_endpoint();
    }
#else
    atomic_set(&current_mode,EC34_UNI);
    if (mode!=EC34_UNI) atomic_set(&last_rc,-ENOEXEC);
#endif
    atomic_set(&ready,1);
}
static void mode_worker(void *a,void *b,void *c) {
    ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
    k_sleep(K_MSEC(350));
#if defined(CONFIG_ZMK_BLE)
    /* Do not select a slot before the original bindings have loaded. */
    for (int i=0; i<100 && !atomic_get(&ble_loaded); ++i) k_sleep(K_MSEC(20));
    if (!atomic_get(&ble_loaded)) {
        /* Bluetooth startup failed or is unusually slow. Keep USB and the
         * bootloader shortcut usable. Leave stored profiles untouched. */
        atomic_set(&last_rc,-ETIMEDOUT);
        atomic_set(&route,1);
        atomic_set(&current_mode,EC34_USB);
        ec34_refresh_endpoint();
        while (!atomic_get(&ble_loaded) || !keys_up()) k_sleep(K_MSEC(100));
        atomic_clear(&last_rc);
    }
#endif
    initialize_mode();
#if defined(CONFIG_ZMK_BLE)
    k_timepoint_t deadline = sys_timepoint_calc(K_FOREVER);
#endif
    for (;;) {
        uint32_t mode;
#if defined(CONFIG_ZMK_BLE)
        /* Keep a single owner for slot changes and advertising expiry.
         * A rejected request must not extend the discovery deadline. */
        if (k_msgq_get(&change_queue,&mode,sys_timepoint_timeout(deadline))) {
            int rc = ec34_bolt_expire();
            deadline = sys_timepoint_calc(rc ? K_SECONDS(1) : K_FOREVER);
            continue;
        }
        bool previous = mode == EC34_BOLT && ec34_bolt_arm(true);
        int rc = apply_request(mode);
        if (rc) {
            if (mode == EC34_BOLT) ec34_bolt_arm(previous);
        } else {
            bool limited = mode == EC34_BOLT && zmk_ble_profile_is_open(3);
            if (!limited) ec34_bolt_arm(false);
            deadline = sys_timepoint_calc(limited ? K_SECONDS(120) : K_FOREVER);
        }
#else
        if (k_msgq_get(&change_queue,&mode,K_FOREVER)) continue;
        int rc = apply_request(mode);
#endif
        atomic_set(&last_rc,rc);
        atomic_clear(&switching);
    }
}
K_THREAD_DEFINE(ec34_selector_thread,3072,mode_worker,NULL,NULL,NULL,6,0,0);

static int mode_pressed(struct zmk_behavior_binding *b,struct zmk_behavior_binding_event ev) {
    ARG_UNUSED(b); ARG_UNUSED(ev);
    return ZMK_BEHAVIOR_OPAQUE;
}
static int mode_released(struct zmk_behavior_binding *b,struct zmk_behavior_binding_event ev) {
    ARG_UNUSED(ev);
    uint32_t mode=b->param1;
    if (atomic_get(&ready) && ec34_choice_valid_mode(mode) && atomic_cas(&switching,0,1)) {
        if (k_msgq_put(&change_queue,&mode,K_NO_WAIT)) atomic_clear(&switching);
    }
    return ZMK_BEHAVIOR_OPAQUE;
}
static const struct behavior_driver_api api = {.binding_pressed=mode_pressed,.binding_released=mode_released};
BEHAVIOR_DT_INST_DEFINE(0,NULL,NULL,NULL,NULL,POST_KERNEL,CONFIG_KERNEL_INIT_PRIORITY_DEFAULT,&api);

static int mode_status(const struct shell *sh,size_t argc,char **argv) {
    ARG_UNUSED(argc); ARG_UNUSED(argv);
#if defined(CONFIG_ZMK_BLE)
    struct zmk_endpoint_instance selected=zmk_endpoint_get_selected();
    int live=selected.transport==ZMK_TRANSPORT_USB ? 1 : selected.transport==ZMK_TRANSPORT_BLE ? 2 : 0;
    int slot=zmk_ble_active_profile_index()+1;
    const char *engine="ble";
#else
    int live=ec34_uni_online()?3:0;
    int slot=0;
    const char *engine="uni";
#endif
    shell_print(sh,"EC34F/1 engine=%s mode=%d saved=%u slot=%d usb=%d output=%d ready=%d busy=%d err=%d",
        engine,(int)atomic_get(&current_mode),(unsigned)ec34_selected(),slot,zmk_usb_is_hid_ready(),live,
        (int)atomic_get(&ready),(int)atomic_get(&switching),(int)atomic_get(&last_rc));
    return 0;
}
SHELL_CMD_REGISTER(ec34,NULL,"EC34 connection status (read only)",mode_status);
