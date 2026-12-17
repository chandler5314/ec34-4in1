/* SPDX-License-Identifier: MIT
 * Appended to common/modes.c in BOTH images. Local EC events and this
 * deferred work run on the system workqueue. The listener never captures
 * a key, generates HID reports, or changes the selected transport.
 */
#include <zephyr/retention/bootmode.h>
#include <zmk/event_manager.h>
#include <zmk/events/position_state_changed.h>
#include <zmk/events/usb_conn_state_changed.h>
#include <zmk/keymap.h>

BUILD_ASSERT(IS_ENABLED(CONFIG_RETENTION_BOOT_MODE));
BUILD_ASSERT(IS_ENABLED(CONFIG_ZMK_BOOTMODE_MAGIC_VALUE_BOOTLOADER_TYPE_ADAFRUIT_NRF52));
BUILD_ASSERT(CONFIG_ZMK_BOOTMODE_BOOTLOADER_MAGIC_VALUE == 0x57);

#ifndef CONFIG_ZMK_BLE
extern bool ec34_uni_pairing_busy(void);
#endif

#define EC34_BOOT_FN BIT64(1)
#define EC34_BOOT_KEYS (EC34_BOOT_FN | BIT64(28) | BIT64(33))
#define EC34_BOOT_HOLD_MS 2000U
/* The active scanner confirms release after two 10 ms scans. Let the
 * already-running scanner and a queued release win a deadline tie. */
#define EC34_BOOT_SETTLE_MS 25U
static uint64_t boot19_down;
static uint32_t boot19_started;
static bool boot19_session, boot19_armed;
static void boot19_tick(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(boot19_work, boot19_tick);

static bool boot19_available(void) {
    if (!zmk_usb_is_hid_ready()) return false;
#if defined(CONFIG_ZMK_BLE)
    return !ec34_pairing_busy();
#else
    return !ec34_uni_pairing_busy();
#endif
}

static void boot19_cancel(void) {
    if (boot19_armed) {
        boot19_armed=false;
        k_work_cancel_delayable(&boot19_work);
    }
}

static void boot19_after(uint32_t ms) {
    if (k_work_reschedule(&boot19_work,K_MSEC(ms)) < 0) {
        boot19_armed=false;
        boot19_session=false;
    }
}

static void boot19_tick(struct k_work *work) {
    ARG_UNUSED(work);
    if (!boot19_armed) return;
    if (!boot19_session || boot19_down!=EC34_BOOT_KEYS || !zmk_keymap_layer_active(1) ||
        !boot19_available() || atomic_get(&switching)) {
        boot19_session=boot19_armed=false;
        return;
    }
    uint32_t elapsed=k_uptime_get_32()-boot19_started;
    if (elapsed < EC34_BOOT_HOLD_MS) {
        boot19_after(MIN(50U,EC34_BOOT_HOLD_MS-elapsed));
        return;
    }
    if (elapsed < EC34_BOOT_HOLD_MS+EC34_BOOT_SETTLE_MS) {
        boot19_after(EC34_BOOT_HOLD_MS+EC34_BOOT_SETTLE_MS-elapsed);
        return;
    }
    /* This also works when a disconnected radio or a stalled BLE startup
     * leaves the selector unavailable. Never wait for it or write flash. */
    boot19_session=boot19_armed=false;
    if (!atomic_cas(&switching,0,1)) return;
    if (boot19_available()) {
        int rc=bootmode_set(BOOT_MODE_TYPE_BOOTLOADER);
        if (!rc) sys_reboot(SYS_REBOOT_WARM);
        atomic_set(&last_rc,rc);
    }
    atomic_clear(&switching);
}

static int boot19_listener(const zmk_event_t *eh) {
    const struct zmk_position_state_changed *ev=as_zmk_position_state_changed(eh);
    if (!ev) {
        const struct zmk_usb_conn_state_changed *usb=as_zmk_usb_conn_state_changed(eh);
        if (usb && (usb->conn_state!=ZMK_USB_CONN_HID || !zmk_usb_is_hid_ready())) {
            boot19_session=false;
            boot19_cancel();
        }
        return ZMK_EV_EVENT_BUBBLE;
    }
    if (ev->source!=ZMK_POSITION_STATE_CHANGE_SOURCE_LOCAL || ev->position>=34)
        return ZMK_EV_EVENT_BUBBLE;
    uint64_t bit=BIT64(ev->position);
    if (!!(boot19_down & bit)==ev->state) return ZMK_EV_EVENT_BUBBLE;
#if defined(CONFIG_ZMK_BLE)
    forget19_event(boot19_down, ev->position, ev->state, k_uptime_get_32());
#endif
    if (!ev->state) {
        boot19_down &= ~bit;
        if (bit==EC34_BOOT_FN) boot19_session=false;
        boot19_cancel();
        return ZMK_EV_EVENT_BUBBLE;
    }
    boot19_down |= bit;
    if (bit==EC34_BOOT_FN) {
        /* Enter or decimal pressed before Fn keeps its original binding.
         * Releasing Fn invalidates both old secondary key presses. */
        boot19_session=boot19_down==EC34_BOOT_FN && !atomic_get(&switching) &&
                       boot19_available();
    } else if (!(bit & EC34_BOOT_KEYS)) {
        boot19_session=false;
        boot19_cancel();
    } else if (boot19_session && boot19_down==EC34_BOOT_KEYS) {
        if (!boot19_available() || atomic_get(&switching) || !zmk_keymap_layer_active(1)) {
            boot19_session=false;
        } else {
            boot19_started=k_uptime_get_32();
            boot19_armed=true;
            boot19_after(50U);
        }
    }
    return ZMK_EV_EVENT_BUBBLE;
}
ZMK_LISTENER(ec34_boot19,boot19_listener);
ZMK_SUBSCRIPTION(ec34_boot19,zmk_position_state_changed);
ZMK_SUBSCRIPTION(ec34_boot19,zmk_usb_conn_state_changed);
