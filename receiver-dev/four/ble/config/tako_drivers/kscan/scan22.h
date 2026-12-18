/* SPDX-License-Identifier: MIT
 * Passive diagnostics for the BLE/USB image. No timers or ADC data.
 * Count only USB HID readiness transitions visible at scan start. */
#pragma once

atomic_t scan22_usb_changes, scan22_peak_ms, scan22_gaps;

static void scan22_pause(struct kscan_ec_data *data) {
    k_spinlock_key_t key = k_spin_lock(&data->clock.lock);
    data->clock.scan22_valid = false;
    k_spin_unlock(&data->clock.lock, key);
}

static void scan22_begin(struct kscan_ec_data *data, int64_t started) {
    struct ec34_scan_clock *clock = &data->clock;
    const bool usb = zmk_usb_is_hid_ready();
    k_spinlock_key_t key = k_spin_lock(&clock->lock);
    const bool active = clock->enabled && clock->state != ZMK_ACTIVITY_SLEEP;
    const bool compare = active && clock->scan22_valid;
    const bool changed = usb != clock->scan22_usb;
    const uint64_t elapsed = (uint64_t)started - clock->scan22_last;
    clock->scan22_valid = active;
    clock->scan22_usb = usb;
    clock->scan22_last = (uint64_t)started;
    k_spin_unlock(&clock->lock, key);

    if (!compare) return;
    if (changed) atomic_inc(&scan22_usb_changes);
    /* Nominal start intervals are 10/30 ms. Flag a gap at the same
     * 80 ms as the report freshness window, including while idle. */
    if (elapsed >= k_ms_to_ticks_ceil64(80)) atomic_inc(&scan22_gaps);
    /* Only the system work queue writes this high-water mark. */
    const uint64_t ms = k_ticks_to_ms_floor64(elapsed);
    if (ms > (uint32_t)atomic_get(&scan22_peak_ms)) {
        atomic_set(&scan22_peak_ms, ms > INT32_MAX ? INT32_MAX : (int32_t)ms);
    }
}
