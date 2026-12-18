/* SPDX-License-Identifier: MIT
 * Shared by both EC34 images. Keep the stock periodic timer and ADC algorithm.
 * All timer changes, including disable while a sample is in flight, serialize
 * here. Callers provide the HID-ready snapshot outside the lock. */
#pragma once

static void ec34_scan_arm(struct kscan_ec_data *data, bool usb_ready,
                          bool pending, int64_t started) {
    struct ec34_scan_clock *clock = &data->clock;
    const struct kscan_ec_config *cfg = data->dev->config;
    if (!clock->enabled) return;
    uint32_t ms = cfg->poll_period_ms;
    if (clock->state == ZMK_ACTIVITY_SLEEP) {
        ms = cfg->sleep_poll_period_ms;
    } else if (clock->state == ZMK_ACTIVITY_IDLE && !usb_ready && !pending) {
        ms = cfg->idle_poll_period_ms;
    }
    if (ms == clock->period_ms) return;
    /* A 30 -> 10 ms transition schedules the second sample relative to
     * scan START. Do not add the analogue settling and ADC time again.
     * An overrun must not cause a burst of immediate catch-up samples. */
    int64_t ticks = k_ms_to_ticks_ceil64(ms);
    int64_t elapsed = started < 0 ? 0 : k_uptime_ticks() - started;
    int64_t delay = (elapsed >= 0 && elapsed < ticks) ? ticks - elapsed : ticks;
    clock->period_ms = ms;
    k_timer_start(&data->work_timer, K_TICKS(delay), K_TICKS(ticks));
}

static void ec34_scan_enable(struct kscan_ec_data *data, bool enable) {
    k_spinlock_key_t key = k_spin_lock(&data->clock.lock);
    data->clock.enabled = enable;
    if (enable) {
        data->clock.state = ZMK_ACTIVITY_ACTIVE;
        ec34_scan_arm(data, false, false, -1);
    } else {
        data->clock.period_ms = 0;
        k_timer_stop(&data->work_timer);
    }
    k_spin_unlock(&data->clock.lock, key);
}

static void ec34_scan_activity(struct kscan_ec_data *data, enum zmk_activity_state state) {
    bool ready = zmk_usb_is_hid_ready();
    k_spinlock_key_t key = k_spin_lock(&data->clock.lock);
    data->clock.state = state;
    ec34_scan_arm(data, ready, false, -1);
    k_spin_unlock(&data->clock.lock, key);
}

static void ec34_scan_finish(struct kscan_ec_data *data, int64_t started) {
    const struct kscan_ec_config *cfg = data->dev->config;
    bool pending = false;
    for (size_t i = 0; i < cfg->rows * cfg->cols; ++i) {
        if (data->press_count[i] || data->release_count[i]) {
            pending = true;
            break;
        }
    }
    bool ready = zmk_usb_is_hid_ready();
    k_spinlock_key_t key = k_spin_lock(&data->clock.lock);
    ec34_scan_arm(data, ready, pending, started);
    k_spin_unlock(&data->clock.lock, key);
}
