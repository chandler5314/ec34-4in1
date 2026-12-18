
/* Fn+0 and Fn+7 overlay the blue LED. Both engines keep running their
 * own pattern, so the latest underlying state is available on handoff. */
extern bool ec34_led_priority(void);
extern void ec34_led_raw(bool on);
void ec34_led_normal(bool on);
void ec34_show_mode(void);
static struct k_spinlock hint19_lock;
static struct {
    bool normal, active, interrupted, sample, unavailable;
    uint8_t mode, count, step;
} hint19;

static uint8_t __attribute__((noinline)) ec34_mode_pulses(uint32_t mode) {
    switch (mode) {
    case EC34_UNI: return 1;
    case EC34_BOLT: return 2;
    case EC34_USB: return 3;
    case 1: return 4;
    case 2: return 5;
    case 3: return 6;
    case EC34_AUTO: return 8;
    default: return 0;
    }
}

/* Only the onboard nRF GPIO write is done under the lock. No work or radio
 * callbacks, sleeps or external bus transactions occur in the critical section. */
void ec34_led_normal(bool on) {
    bool priority = ec34_led_priority();
    k_spinlock_key_t key = k_spin_lock(&hint19_lock);
    hint19.normal = on;
    if (priority && hint19.active) hint19.interrupted = true;
    if (!hint19.active || hint19.interrupted) ec34_led_raw(on);
    k_spin_unlock(&hint19_lock, key);
}

static void hint19_end_locked(void) {
    hint19.active = false;
    ec34_led_raw(hint19.normal);
}

static void hint19_tick(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(hint19_timer, hint19_tick);
static void hint19_schedule(uint32_t delay) {
    if (k_work_reschedule(&hint19_timer, K_MSEC(delay)) < 0) {
        k_spinlock_key_t key = k_spin_lock(&hint19_lock);
        hint19_end_locked();
        k_spin_unlock(&hint19_lock, key);
    }
}
static bool hint19_abort(bool priority) {
    return !hint19.active || hint19.interrupted || priority || !atomic_get(&ready) ||
           atomic_get(&switching) || atomic_get(&current_mode) != hint19.mode;
}
static void hint19_tick(struct k_work *work) {
    ARG_UNUSED(work);
    bool priority = ec34_led_priority();
    k_spinlock_key_t key = k_spin_lock(&hint19_lock);
    if (hint19.sample && !hint19_abort(priority)) {
        /* One fresh conversion outside the lock, between matrix sweeps.
         * The running hint owns the LED until it finishes or is cancelled. */
        hint19.sample = false;
        k_spin_unlock(&hint19_lock, key);
        int pct = ec34_battery_percent();
        atomic_inc(&battery22_queries);
        priority = ec34_led_priority();
        key = k_spin_lock(&hint19_lock);
        hint19.unavailable = pct < 0 || pct > 100;
        hint19.count = hint19.unavailable || !pct ? 1 : (pct + 19) / 20;
    }
    uint8_t step = hint19.step;
    if (hint19_abort(priority) || step > 2U * hint19.count) {
        hint19_end_locked();
        k_spin_unlock(&hint19_lock, key);
        return;
    }
    /* Darkness at each end separates the count from the previous and next
     * state, including when the connection LED is already solid. */
    bool on = (step & 1U) != 0;
    uint32_t lit_ms = hint19.unavailable ? 1500U : 160U;
    uint32_t delay = !step ? 240U : on ? lit_ms : step == 2U * hint19.count ? 480U : 180U;
    hint19.step++;
    ec34_led_raw(on);
    k_spin_unlock(&hint19_lock, key);
    hint19_schedule(delay);
}

static void hint19_begin(bool battery) {
    if (!atomic_get(&ready) || atomic_get(&switching) || ec34_led_priority()) return;
    uint32_t mode = (uint32_t)atomic_get(&current_mode);
    uint8_t count = ec34_mode_pulses(mode);
    if (!count) return;
    k_spinlock_key_t key = k_spin_lock(&hint19_lock);
    bool start = !hint19.active;
    if (start) {
        hint19.mode = (uint8_t)mode;
        hint19.count = count;
        hint19.sample = battery;
        hint19.unavailable = false;
        hint19.step = 0;
        hint19.interrupted = false;
        hint19.active = true;
    }
    k_spin_unlock(&hint19_lock, key);
    if (start) hint19_schedule(0);
}

void __attribute__((noinline)) ec34_show_mode(void) { hint19_begin(false); }
void __attribute__((noinline)) ec34_show_battery(void) { hint19_begin(true); }
