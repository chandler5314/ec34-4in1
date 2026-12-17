/* EC34 Unifying test image. No interface accepts key data or pairing commands
 * over USB. The ZMK HID listener is the sole producer of non-empty reports. */
#define DT_DRV_COMPAT ec34_receiver_mode
#include <errno.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/random/random.h>
#include <zephyr/shell/shell.h>
#include <zephyr/sys/atomic.h>
#include <drivers/behavior.h>
#include <zmk/behavior.h>
#include <zmk/keymap.h>
#include <zmk/hid.h>
#include <zmk/usb.h>
#include <dt-bindings/zmk/hid_usage_pages.h>
#include "unifying.h"
#include "radio.h"
#include "storage.h"

BUILD_ASSERT(IS_ENABLED(CONFIG_ZMK_HID_REPORT_TYPE_HKRO));
BUILD_ASSERT(CONFIG_ZMK_HID_KEYBOARD_REPORT_SIZE == UNIFYING_KEYS_LEN);
BUILD_ASSERT(UNIFYING_MULTIMEDIA_KEYS_LEN == 4);
BUILD_ASSERT(IS_ENABLED(CONFIG_CSPRNG_ENABLED));
BUILD_ASSERT(!IS_ENABLED(CONFIG_BT));
BUILD_ASSERT(!IS_ENABLED(CONFIG_ZMK_USB_BOOT));

enum action { NO_COMMAND, PAIR, WIRELESS, AUTO };
enum phase { BOOT, USB, UNPAIRED, PAIRING, SEARCHING, ONLINE, RETRY, FAULT };
static const char *const phases[] = {"boot", "usb", "unpaired", "pair", "connect", "online", "retry", "fault"};
static atomic_t command, phase, has_pair, forced, last_error, drops, reports, overrun, holding;
static atomic_t attempts, pair_result, online_since;
static atomic_t progress;
static atomic_t park_requested, parked;
/* Per-boot link counters only. No report contents, peer IDs or credentials. */
enum loss_cause { LOSS_NONE, LOSS_REPORT, LOSS_TICK, LOSS_OVERFLOW, LOSS_RADIO };
static const char *const loss_names[] = {"none", "report", "tick", "overflow", "radio"};
static atomic_t uni_sessions, uni_losses, uni_recoveries, uni_fast, uni_offline;
static atomic_t uni_loss_at, uni_loss_cause, uni_loss_rc;
/* Per boot, completed unexpected outages only. Include intervening search
 * failures, but exclude the initial connection and intentional mode changes.
 * Only this worker writes these counters. The running total saturates. */
static atomic_t uni_short, uni_last_out_ms, uni_max_out_ms, uni_total_out_ms;
#define FAST_RETRY_INTERVAL_MS 5000U
#define IDLE_SEND_MS 14U
BUILD_ASSERT(UNIFYING_DEFAULT_TIMEOUT_KEYBOARD == 20);
/* Count first idle keepalive attempts only, excluding retransmissions and
 * input. Gap spans the preceding successful send's return to tick entry,
 * in whole uptime milliseconds. Late means at or past the 20 ms timeout.
 * failed_gap_ms is the latest such first attempt returning TX_ERROR. */
static atomic_t uni_keepalives, uni_late, uni_max_gap_ms, uni_failed_gap_ms;
/* One of the existing five tick attempts can revisit the last working channel.
 * Count only actual retries of a still-due keepalive, not armed intentions. */
static atomic_t uni_same_try, uni_same_ack, uni_same_miss;
/* Only the highest verified pairing milestone, with no peer identifiers. */
void ec34_pair_progress(int stage) {
    if (stage > atomic_get(&progress)) atomic_set(&progress, stage);
}
static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_NODELABEL(bt_status_led), gpios);
static void indicate(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(indicator, indicate);
static void indicate(struct k_work *work) {
    ARG_UNUSED(work);
    uint32_t t = k_uptime_get_32();
    int s = atomic_get(&phase);
    bool lit = (s == PAIRING && (t / 150) % 2) ||
               (s == UNPAIRED && (t % 2000 < 100 || (t % 2000 >= 250 && t % 2000 < 350))) ||
               ((s == RETRY || s == SEARCHING) && t % 1200 < 150) ||
               (s == ONLINE && t - (uint32_t)atomic_get(&online_since) < 2500) ||
               (s == FAULT && t % 2000 < 600 && (t / 100) % 2);
    gpio_pin_set_dt(&led, lit);
    k_work_reschedule(&indicator, K_MSEC(50));
}

struct frame {
    uint8_t keys[UNIFYING_KEYS_LEN], mods;
    bool consumer;
    uint32_t session;
};
K_MSGQ_DEFINE(events, sizeof(struct frame), 32, 4);

extern int __real_zmk_endpoint_send_report(uint16_t page);
extern struct zmk_hid_keyboard_report *__real_zmk_hid_get_keyboard_report(void);
extern struct zmk_hid_consumer_report *__real_zmk_hid_get_consumer_report(void);
static bool all_up(void);
static atomic_t wait_release;
static bool is_usb_path(int s) {
    return s == USB || s == FAULT;
}
/* In this USB-only ZMK build a change in USB presence clears the internal
 * reports. During a forced wireless session it must leave held keys alone. */
extern void __real_zmk_hid_keyboard_clear(void);
extern void __real_zmk_hid_consumer_clear(void);
static bool keep_radio_keys(void) {
    return atomic_get(&forced) && atomic_get(&phase) == ONLINE;
}
void __wrap_zmk_hid_keyboard_clear(void) {
    if (!keep_radio_keys()) __real_zmk_hid_keyboard_clear();
}
void __wrap_zmk_hid_consumer_clear(void) {
    if (!keep_radio_keys()) __real_zmk_hid_consumer_clear();
}
/* USB control transfers can request the current HID state outside the
 * listener. Never expose wireless keystrokes through that second path. */
struct zmk_hid_keyboard_report *__wrap_zmk_hid_get_keyboard_report(void) {
    static struct zmk_hid_keyboard_report blank = {.report_id = ZMK_HID_REPORT_ID_KEYBOARD};
    return is_usb_path(atomic_get(&phase)) && !atomic_get(&wait_release)
        ? __real_zmk_hid_get_keyboard_report() : &blank;
}
struct zmk_hid_consumer_report *__wrap_zmk_hid_get_consumer_report(void) {
    static struct zmk_hid_consumer_report blank = {.report_id = ZMK_HID_REPORT_ID_CONSUMER};
    return is_usb_path(atomic_get(&phase)) && !atomic_get(&wait_release)
        ? __real_zmk_hid_get_consumer_report() : &blank;
}
static void leave_usb(void) {
    if (!is_usb_path(atomic_get(&phase))) return;
    atomic_set(&phase, SEARCHING);
    if (zmk_usb_is_hid_ready()) {
        __real_zmk_endpoint_send_report(HID_USAGE_KEY);
        __real_zmk_endpoint_send_report(HID_USAGE_CONSUMER);
    }
}
static void switch_output(int s) {
    int old = atomic_get(&phase);
    if (s == old) return;
    if (s == ONLINE || !is_usb_path(old)) atomic_set(&wait_release, !all_up());
    atomic_set(&phase, s);
}
int __wrap_zmk_endpoint_send_report(uint16_t page) {
    /* The listener can be preempted between observing ONLINE and queueing.
     * A subsequent connection must never replay that session's input. */
    uint32_t session = (uint32_t)atomic_get(&uni_sessions);
    int s = atomic_get(&phase);
    if (s != ONLINE && !is_usb_path(s) && (page == HID_USAGE_KEY || page == HID_USAGE_CONSUMER))
        atomic_inc(&uni_offline);
    if (atomic_get(&wait_release)) {
        if (!all_up()) return 0;
        atomic_clear(&wait_release);
    }
    if (is_usb_path(s)) {
        return __real_zmk_endpoint_send_report(page);
    }
    if (s != ONLINE || atomic_get(&overrun)) return 0;
    struct frame report = {.session = session};
    if (page == HID_USAGE_KEY) {
        const struct zmk_hid_keyboard_report *k = __real_zmk_hid_get_keyboard_report();
        memcpy(report.keys, k->body.keys, sizeof(report.keys));
        report.mods = k->body.modifiers;
    } else if (page == HID_USAGE_CONSUMER) {
        const struct zmk_hid_consumer_report *c = __real_zmk_hid_get_consumer_report();
        report.consumer = true;
        for (unsigned int i = 0, j = 0; i < ARRAY_SIZE(c->body.keys) && j < 4; i++) {
            uint16_t usage = c->body.keys[i];
            if (usage) {
                report.keys[j++] = (uint8_t)usage;
                report.keys[j++] = (uint8_t)(usage >> 8);
            }
        }
    } else {
        return 0;
    }
    if (k_msgq_put(&events, &report, K_NO_WAIT) != 0) {
        atomic_inc(&drops);
        atomic_set(&overrun, 1);
    }
    return 0;
}

static bool all_up(void) {
    const struct zmk_hid_keyboard_report *k = __real_zmk_hid_get_keyboard_report();
    const struct zmk_hid_consumer_report *c = __real_zmk_hid_get_consumer_report();
    if (k->body.modifiers) return false;
    for (size_t i = 0; i < ARRAY_SIZE(k->body.keys); i++) if (k->body.keys[i]) return false;
    for (size_t i = 0; i < ARRAY_SIZE(c->body.keys); i++) if (c->body.keys[i]) return false;
    return true;
}

static void held(struct k_work *work) {
    ARG_UNUSED(work);
    if (!atomic_get(&park_requested) && atomic_get(&holding) && zmk_keymap_layer_active(1) && all_up())
        atomic_set(&command, PAIR);
}
static K_WORK_DELAYABLE_DEFINE(hold_pair, held);
static int pressed(struct zmk_behavior_binding *binding, struct zmk_behavior_binding_event event) {
    ARG_UNUSED(event);
    if (!all_up()) return ZMK_BEHAVIOR_OPAQUE;
    if (binding->param1 == PAIR) {
        atomic_set(&holding, 1);
        k_work_reschedule(&hold_pair, K_SECONDS(3));
    } else if (binding->param1 == WIRELESS || binding->param1 == AUTO) {
        atomic_clear(&holding);
        atomic_set(&command, binding->param1);
    }
    return ZMK_BEHAVIOR_OPAQUE;
}
static int released(struct zmk_behavior_binding *binding, struct zmk_behavior_binding_event event) {
    ARG_UNUSED(event);
    if (binding->param1 == PAIR) {
        atomic_clear(&holding);
        k_work_cancel_delayable(&hold_pair);
    }
    return ZMK_BEHAVIOR_OPAQUE;
}
static const struct behavior_driver_api mode_api = {.binding_pressed = pressed, .binding_released = released};
BEHAVIOR_DT_INST_DEFINE(0, NULL, NULL, NULL, NULL, POST_KERNEL, CONFIG_KERNEL_INIT_PRIORITY_DEFAULT, &mode_api);

/* The following protocol state is owned exclusively by the worker. */
static struct unifying_interface iface;
static struct unifying_ring_buffer tx, rx;
static void *out_slots[8], *in_slots[8];
static struct unifying_state link_state;
static bool idle_maintenance(void) {
    return link_state.timeout == UNIFYING_DEFAULT_TIMEOUT_KEYBOARD &&
           unifying_ring_buffer_empty(&tx) && unifying_ring_buffer_empty(&rx);
}
static struct ec34_pair saved, scratch;
static uint32_t counter, limit, deadline;
static bool started, active, media_down;
static bool due(uint32_t when) { return (int32_t)(k_uptime_get_32() - when) >= 0; }
static bool usb_preferred(void) { return atomic_get(&park_requested) != 0; }
bool ec34_uni_keys_up(void) { return all_up(); }
bool ec34_uni_online(void) { return atomic_get(&phase)==ONLINE; }
int ec34_uni_pause(void) {
    atomic_clear(&holding);
    atomic_set(&park_requested,1);
    atomic_set(&command,AUTO);
    for (int i=0; i<200; ++i) {
        if (atomic_get(&parked) || atomic_get(&phase)==FAULT) return 0;
        k_sleep(K_MSEC(10));
    }
    return -ETIMEDOUT;
}
void ec34_uni_resume(void) {
    atomic_set(&forced,1);
    atomic_clear(&park_requested);
}

/* Called inside every potentially blocking library loop. */
bool ec34_continue(void) {
    if (!ec34_radio_ok() || due(deadline) || atomic_get(&command) ||
        (atomic_get(&phase) == SEARCHING && usb_preferred())) return false;
    if (!due(link_state.next_transmit)) k_sleep(K_MSEC(1));
    return true;
}

static void reset_link(void) {
    if (active) unifying_state_buffers_clear(&link_state);
    active = false;
    k_msgq_purge(&events);
    atomic_clear(&overrun);
}
static int prepare(bool pairing) {
    reset_link();
    if (!started) {
        int rc = ec34_radio_init(&iface);
        if (rc) return rc;
        started = true;
    }
    int wake_rc = ec34_radio_wake();
    if (wake_rc) return wake_rc;
    scratch = pairing ? (struct ec34_pair){0} : saved;
    unifying_state_init(&link_state, &iface, &tx, &rx, scratch.address, scratch.key,
                        counter, UNIFYING_DEFAULT_TIMEOUT_KEYBOARD, unifying_channels[0]);
    active = true;
    if (unifying_state_channel_set(&link_state, link_state.channel)) return -EIO;
    if (!pairing && iface.set_address(scratch.address)) return -EIO;
    return 0;
}

static int associate(void) {
    struct { uint32_t nonce, serial, start; uint16_t product; uint8_t id; } id;
    int rc = sys_csrand_get(&id, sizeof(id));
    if (rc) return rc;
    atomic_set(&phase, PAIRING);
    atomic_clear(&attempts);
    atomic_clear(&progress);
    atomic_set(&pair_result, -EINPROGRESS);
    const uint32_t end = k_uptime_get_32() + 30000;
    while (!due(end) && !atomic_get(&command)) {
        rc = prepare(true);
        if (rc) return rc;
        atomic_inc(&attempts);
        uint32_t now = k_uptime_get_32();
        deadline = now + MIN((uint32_t)MAX(0, (int32_t)(end - now)), 1800U);
        rc = unifying_pair(&link_state, id.id, id.product, 0x0147, id.nonce, id.serial,
                           0x1e40, "EC34", 4);
        atomic_set(&last_error, rc);
        if (!rc) {
            uint32_t first = id.start & 0x0fffffff;
            uint32_t upper;
            rc = ec34_reserve(&scratch, first, &upper);
            if (rc) return rc;
            saved = scratch;
            counter = first;
            limit = upper;
            media_down = false;
            atomic_set(&has_pair, 1);
            ec34_pair_progress(6);
            atomic_set(&forced, 1);
            return 0;
        }
        if (!ec34_radio_ok()) return -EIO;
        k_sleep(K_MSEC(35));
    }
    return atomic_get(&command) ? -ECANCELED : -ETIMEDOUT;
}

/* Use a counter only after its entire range has been committed. On an
 * ambiguous ACK retry identical data only. Burn that counter on abandonment. */
static int send_frame(struct frame frame) {
    if (!frame.consumer && counter == limit) {
        int rc = ec34_reserve(&saved, counter, &limit);
        if (rc) return rc;
    }
    int rc = 0;
    for (unsigned i = 0; i < 5; i++) {
        if (frame.consumer) {
            media_down |= frame.keys[0] || frame.keys[1];
            rc = unifying_multimeia_keystroke(&link_state, frame.keys);
            if (!rc) media_down = frame.keys[0] || frame.keys[1];
        } else {
            rc = unifying_encrypted_keystroke(&link_state, frame.keys, frame.mods);
            if (link_state.aes_counter != counter) break;
        }
        if (rc != UNIFYING_TRANSMIT_ERROR || !ec34_radio_ok()) break;
    }
    if (!frame.consumer) {
        counter++;
        link_state.aes_counter = counter;
    }
    return rc;
}
static int release_keys(void) {
    int rc = send_frame((struct frame){0});
    if (!rc && media_down) rc = send_frame((struct frame){.consumer = true});
    return rc;
}
static int run_session(bool *recovering, enum loss_cause *cause) {
    atomic_set(&phase, SEARCHING);
    int rc = prepare(false);
    if (rc) return rc;
    deadline = k_uptime_get_32() + 800;
    rc = unifying_connect(&link_state);
    if (rc) return rc;
    if (atomic_get(&command) || usb_preferred()) return 0;
    rc = release_keys();
    if (rc) return rc;
    if (atomic_get(&command) || usb_preferred()) return 0;
    atomic_clear(&last_error);
    uint32_t online_at = k_uptime_get_32();
    atomic_set(&online_since, online_at);
    uint32_t session = (uint32_t)atomic_inc(&uni_sessions) + 1U;
    if (*recovering) {
        uint32_t gap = online_at - (uint32_t)atomic_get(&uni_loss_at);
        uint32_t total = (uint32_t)atomic_get(&uni_total_out_ms);
        atomic_set(&uni_last_out_ms, gap);
        if (gap > (uint32_t)atomic_get(&uni_max_out_ms)) atomic_set(&uni_max_out_ms, gap);
        atomic_set(&uni_total_out_ms, gap > UINT32_MAX - total ? UINT32_MAX : total + gap);
        atomic_inc(&uni_recoveries);
        *recovering = false;
    }
    switch_output(ONLINE);
    unsigned failures = 0;
    uint8_t revisit = 0; /* Channel zero is outside the library's set. */
    while (!atomic_get(&command) && !usb_preferred()) {
        struct frame next;
        if (atomic_get(&overrun)) {
            revisit = 0;
            k_msgq_purge(&events);
            rc = release_keys();
            if (rc) { *cause = LOSS_OVERFLOW; return rc; }
            atomic_clear(&overrun);
        }
        /* Only advance the empty-queue online schedule. Keep the timeout
         * sent to the peer, pairing, HID++ work and report sends untouched. */
        if (!failures && idle_maintenance()) {
            link_state.next_transmit = link_state.previous_transmit + IDLE_SEND_MS;
        }
        int32_t idle = (int32_t)(link_state.next_transmit - k_uptime_get_32());
        k_timeout_t wait = idle <= 0 ? K_NO_WAIT : K_MSEC(MIN(idle, 10));
        if (k_msgq_get(&events, &next, wait) == 0) {
            if (next.session != session || atomic_get(&command) || usb_preferred() ||
                atomic_get(&overrun)) continue;
            revisit = 0;
            rc = send_frame(next);
            if (rc) { *cause = LOSS_REPORT; return rc; }
            atomic_inc(&reports);
            failures = 0;
        }
        if (atomic_get(&command) || usb_preferred()) break;
        if (atomic_get(&overrun)) continue;
        uint32_t now = k_uptime_get_32();
        bool initial = !failures && (int32_t)(now - link_state.next_transmit) >= 0 &&
                       idle_maintenance();
        uint32_t gap = now - link_state.previous_transmit;
        /* The library already switched to a DIFFERENT channel on TX error.
         * A short fade need not mean the receiver moved. Poll input first,
         * then try the retained idle frame once on the previous channel if
         * still inside its timeout. Further failures resume ordinary hopping.
         * Do not change pairing, search, HID++ or report retry behavior. */
        bool same = revisit && failures == 1 && gap < link_state.timeout &&
                    (int32_t)(now - link_state.next_transmit) >= 0 &&
                    !unifying_ring_buffer_empty(&tx) && unifying_ring_buffer_empty(&rx);
        if (same) {
            if (unifying_state_channel_set(&link_state, revisit)) return -EIO;
            atomic_inc(&uni_same_try);
        }
        revisit = 0;
        uint8_t attempted = link_state.channel;
        rc = unifying_tick(&link_state);
        if (same) {
            if (!rc) atomic_inc(&uni_same_ack);
            else if (rc == UNIFYING_TRANSMIT_ERROR) atomic_inc(&uni_same_miss);
        }
        if (initial && (!rc || rc == UNIFYING_TRANSMIT_ERROR)) {
            atomic_inc(&uni_keepalives);
            if (gap >= UNIFYING_DEFAULT_TIMEOUT_KEYBOARD) atomic_inc(&uni_late);
            if (gap > (uint32_t)atomic_get(&uni_max_gap_ms)) atomic_set(&uni_max_gap_ms, gap);
            if (rc) {
                atomic_set(&uni_failed_gap_ms, gap);
                if (gap < link_state.timeout) revisit = attempted;
            }
        }
        if (!ec34_radio_ok()) return -EIO;
        if (rc && ++failures >= 5) { *cause = LOSS_TICK; return rc; }
        if (!rc) failures = 0;
    }
    atomic_set(&phase, SEARCHING);
    return release_keys();
}

static void fail_closed(int rc) {
    reset_link();
    ec34_radio_idle();
    atomic_set(&last_error, rc);
    atomic_clear(&forced);
    switch_output(FAULT);
}
static void worker(void *a, void *b, void *c) {
    ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
    if (gpio_is_ready_dt(&led) && !gpio_pin_configure_dt(&led, GPIO_OUTPUT_INACTIVE)) {
        k_work_reschedule(&indicator, K_MSEC(50));
    }
    for (int i = 0; i < 100 && !ec34_storage_ready(); i++) k_sleep(K_MSEC(50));
    if (!ec34_storage_ready()) { fail_closed(-ENODEV); return; }
    if (unifying_ring_buffer_init(&tx, out_slots, ARRAY_SIZE(out_slots)) ||
        unifying_ring_buffer_init(&rx, in_slots, ARRAY_SIZE(in_slots))) {
        fail_closed(-EINVAL);
        return;
    }
    int rc = ec34_load(&saved, &counter);
    if (rc && rc != -ENOENT && rc != -EBADMSG) { fail_closed(rc); return; }
    if (rc == -EBADMSG) atomic_set(&last_error, rc);
    limit = counter;
    atomic_set(&has_pair, !rc);
    /* USB CDC stays available. USB HID is deliberately muted in this mode. */
    atomic_set(&forced,1);
    bool recovering = false, used_fast = false;
    uint32_t last_fast = 0;
    for (;;) {
        int action = atomic_set(&command, NO_COMMAND);
        if (action != NO_COMMAND || usb_preferred()) recovering = false;
        if (atomic_get(&park_requested)) {
            reset_link();
            ec34_radio_idle();
            atomic_set(&phase,SEARCHING);
            atomic_set(&parked,1);
            while (atomic_get(&park_requested)) k_sleep(K_MSEC(10));
            atomic_clear(&parked);
            continue;
        }
        if (action == PAIR) {
            leave_usb();
            rc = associate();
            atomic_set(&pair_result, rc);
            reset_link();
            if (rc && rc != -ECANCELED && rc != -ETIMEDOUT) { fail_closed(rc); return; }
            if (atomic_get(&command)) continue;
        }
        if (!atomic_get(&has_pair)) {
            ec34_radio_idle();
            switch_output(UNPAIRED);
            k_sleep(K_MSEC(30));
            continue;
        }
        leave_usb();
        enum loss_cause cause = LOSS_NONE;
        rc = run_session(&recovering, &cause);
        bool was_online = atomic_set(&phase, RETRY) == ONLINE;
        uint32_t now = k_uptime_get_32();
        bool short_retry = false;
        reset_link();
        bool healthy = ec34_radio_ok();
        if (!healthy && rc >= 0) rc = -EIO;
        if (was_online && rc && !atomic_get(&command) && !usb_preferred()) {
            atomic_set(&uni_loss_at, now);
            atomic_set(&uni_loss_cause, healthy ? cause : LOSS_RADIO);
            atomic_set(&uni_loss_rc, rc);
            atomic_inc(&uni_losses);
            recovering = true;
            /* A confirmed online link gets one immediate retry per five
             * seconds. Further online TX losses wait one 20 ms slice each.
             * A failed search or failed initial release still waits 500 ms. */
            if (rc == UNIFYING_TRANSMIT_ERROR &&
                (!used_fast || now - last_fast >= FAST_RETRY_INTERVAL_MS)) {
                atomic_set(&last_error, rc);
                atomic_inc(&uni_fast);
                last_fast = now;
                used_fast = true;
                continue;
            }
            short_retry = rc == UNIFYING_TRANSMIT_ERROR;
        }
        if (rc < 0) { fail_closed(rc); return; }
        if (rc && !atomic_get(&command) && !usb_preferred()) {
            atomic_set(&last_error, rc);
            /* No pending PTX work during backoff. Drop our HFCLK reference
             * while the receiver is absent. prepare() wakes ESB before reuse. */
            ec34_radio_idle();
            int slices = short_retry ? 1 : 25;
            for (int i = 0; i < slices && !atomic_get(&command) && !usb_preferred(); i++) {
                if (short_retry) atomic_inc(&uni_short);
                k_sleep(K_MSEC(20));
            }
        }
    }
}
K_THREAD_DEFINE(ec34u_worker, 5120, worker, NULL, NULL, NULL, 5, 0, 0);

static int status_cmd(const struct shell *sh, size_t argc, char **argv) {
    ARG_UNUSED(argc); ARG_UNUSED(argv);
    shell_print(sh, "EC34U/1 state=%s saved=%d usb=%d force=%d err=%d pair_rc=%d attempts=%d",
                phases[atomic_get(&phase)], (int)atomic_get(&has_pair), zmk_usb_is_hid_ready(),
                (int)atomic_get(&forced), (int)atomic_get(&last_error),
                (int)atomic_get(&pair_result), (int)atomic_get(&attempts));
    shell_print(sh, "EC34U/1 stage=%d radio=%d acks=%u reports=%d overflow=%d",
                (int)atomic_get(&progress), ec34_radio_ok(), (unsigned)ec34_radio_acks(),
                (int)atomic_get(&reports), (int)atomic_get(&drops));
    return 0;
}
SHELL_CMD_REGISTER(ec34u, NULL, "EC34 Unifying read-only status", status_cmd);

static int diag_cmd(const struct shell *sh, size_t argc, char **argv) {
    ARG_UNUSED(argc); ARG_UNUSED(argv);
    /* Preserve the latest unexpected online loss through subsequent failed
     * searches and recovery. ec34u still reports the current error. */
    unsigned when = (unsigned)atomic_get(&uni_loss_at);
    int cause = atomic_get(&uni_loss_cause);
    int rc = atomic_get(&uni_loss_rc);
    shell_print(sh, "EC34D/5 same_try=%u same_ack=%u same_miss=%u",
                (unsigned)atomic_get(&uni_same_try), (unsigned)atomic_get(&uni_same_ack),
                (unsigned)atomic_get(&uni_same_miss));
    shell_print(sh, "EC34D/4 short=%u last_out_ms=%u max_out_ms=%u total_out_ms=%u",
                (unsigned)atomic_get(&uni_short), (unsigned)atomic_get(&uni_last_out_ms),
                (unsigned)atomic_get(&uni_max_out_ms), (unsigned)atomic_get(&uni_total_out_ms));
    shell_print(sh, "EC34D/3 keepalives=%u late=%u max_gap_ms=%u failed_gap_ms=%u hf_latched=%u",
                (unsigned)atomic_get(&uni_keepalives), (unsigned)atomic_get(&uni_late),
                (unsigned)atomic_get(&uni_max_gap_ms), (unsigned)atomic_get(&uni_failed_gap_ms),
                (unsigned)ec34_radio_hf_stale());
    shell_print(sh, "EC34D/1 uptime_ms=%u sessions=%u losses=%u recoveries=%u fast=%u offline=%u",
                (unsigned)k_uptime_get_32(), (unsigned)atomic_get(&uni_sessions),
                (unsigned)atomic_get(&uni_losses), (unsigned)atomic_get(&uni_recoveries),
                (unsigned)atomic_get(&uni_fast), (unsigned)atomic_get(&uni_offline));
    shell_print(sh, "EC34D/1 last_ms=%u cause=%s rc=%d", when, loss_names[cause], rc);
    return 0;
}
SHELL_CMD_REGISTER(ec34diag, NULL, "EC34 Unifying read-only link diagnostics", diag_cmd);
