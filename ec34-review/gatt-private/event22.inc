/* SPDX-License-Identifier: MIT
 * There is one kscan consumer. Only the synchronous HID actions on that
 * consumer inherit its event age. Never attach it to an unrelated sender. */
#include <zephyr/sys/atomic.h>
atomic_t event22_peak, event22_full;
static atomic_t event22_active;
static k_tid_t event22_owner;
static uint32_t event22_sample;
static __attribute__((noinline)) void event22_begin(uint32_t tick) {
    event22_sample=tick;
    event22_owner=k_current_get();
    uint32_t delay=k_ticks_to_ms_floor32((uint32_t)k_uptime_ticks()-tick);
    if (delay>(uint32_t)atomic_get(&event22_peak)) atomic_set(&event22_peak,delay);
    atomic_set(&event22_active,1);
}
static __attribute__((noinline)) void event22_end(void) {
    atomic_clear(&event22_active);
}
uint32_t ec34_event22_tick(void) {
    if (atomic_get(&event22_active) && event22_owner==k_current_get() && !k_is_in_isr())
        return event22_sample;
    return (uint32_t)k_uptime_ticks();
}
