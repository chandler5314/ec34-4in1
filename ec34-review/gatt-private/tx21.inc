/* SPDX-License-Identifier: MIT
 * Bolt only. The two lanes share a system work item, never the ZMK HOG
 * queue. No waiting for space, one tracked submit per lane. A timed-out
 * notification may still be in the controller; only retry an all-up.
 * Tick subtraction stays unsigned across a low-word wrap. */
#define TX21_DEPTH 8
#define TX21_FRESH_MS 80
#define TX21_TIMEOUT_MS 160
#define TX21_RETRIES 5
#define TX22_SLOW_MS 300
#define TX22_MAX_SHIFT 3
#define TX22_FAULT_MS 2000
struct tx21_frame {
    uint32_t tick;
    uint8_t body[7];
    bool down;
};
struct tx21_lane {
    struct tx21_frame fifo[TX21_DEPTH];
    uint32_t token, started, retry_at, queued_at;
    uint32_t first_error, last_error;
    uint8_t head, count, failures, strikes;
    bool zero, may_hold, force, delayed, overload, committed;
    bool retiring, paused;
};
static struct tx21_lane tx21_lanes[2];
static struct k_spinlock tx21_lock;
static uint32_t tx21_sequence;
atomic_t tx21_stale, tx21_overflow, tx21_timeout, tx21_errors, tx21_resets, tx21_exhausted;
atomic_t tx22_peak_ms, tx22_late, tx22_slow, tx22_done_count, tx22_errno;
static void tx21_worker(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(tx21_work, tx21_worker);
static int tx21_send(unsigned kind, const uint8_t *body, uint32_t token);

static void tx21_wake(void) {
    k_work_reschedule(&tx21_work, K_NO_WAIT);
}

/* Called by the selector only for a known, ready Bolt link. Require fresh
 * evidence across a real interval; one old, delayed callback is insufficient.
 * A missing media subscription is not evidence of a broken keyboard link. */
static unsigned tx22_fault(void) {
    unsigned fault = 0;
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    for (unsigned i = 0; i < 2; ++i) {
        const struct tx21_lane *q = &tx21_lanes[i];
        if (!q->paused && !q->retiring && q->force && q->strikes >= TX21_RETRIES &&
            q->last_error - q->first_error >= k_ms_to_ticks_ceil32(TX22_FAULT_MS))
            fault |= 1U << i;
    }
    k_spin_unlock(&tx21_lock, key);
    return fault;
}

/* Preserve uncertainty about a key already handed to the controller. Never
 * replay the old nonzero body, even if the next link has the same address. */
static void tx21_discard(struct tx21_lane *q) {
    q->head = q->count = 0;
    q->force |= q->may_hold;
}
static void tx21_reset(bool disconnected) {
    bool wake = false;
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    for (unsigned i = 0; i < 2; ++i) {
        struct tx21_lane *q = &tx21_lanes[i];
        tx21_discard(q);
        if (!q->committed) q->token = 0;
        if (disconnected) { q->token = 0; q->overload = false; }
        q->failures = q->strikes = 0;
        q->paused = disconnected;
        q->retiring = !disconnected;
        q->delayed = false;
        wake |= q->force;
    }
    k_spin_unlock(&tx21_lock, key);
    if (!disconnected && wake) tx21_wake();
}
static void tx21_ready(void) {
    bool wake = false;
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    for (unsigned i=0; i<2; ++i) {
        struct tx21_lane *q = &tx21_lanes[i];
        q->paused = q->retiring = false;
        if (q->force) {
            q->failures = 0;
            q->delayed = false;
            wake = true;
        }
    }
    k_spin_unlock(&tx21_lock,key);
    if (wake) tx21_wake();
}
static int tx21_enqueue(unsigned kind, const uint8_t *body) {
    const unsigned len = kind ? 4 : 7;
    struct tx21_frame f = {.tick = ec34_event22_tick()};
    memcpy(f.body, body, len);
    f.down = memcmp(f.body, (uint8_t[7]){0}, len) != 0;
    struct tx21_lane *q = &tx21_lanes[kind];
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    /* A fresh report can probe a reselected route before its ready edge.
     * The endpoint switch itself may enqueue all-up for the previous peer. */
    if (f.down) q->retiring = false;
    if (q->paused) {
        q->paused = false;
        q->failures = 0;
        q->delayed = false;
    }
    if (q->failures >= TX21_RETRIES) {
        /* Never accelerate slow probes with typing or hold a backlog for
         * later delivery. A successful zero callback reopens this lane. */
        k_spin_unlock(&tx21_lock,key);
        return 0;
    }
    if (q->overload) {
        /* Do not replay the tail of the same burst after the queue reset. */
        q->force = true;
    } else if (q->count == TX21_DEPTH) {
        q->overload = true;
        atomic_inc(&tx21_overflow);
        tx21_discard(q);
        q->force = true;
    } else {
        q->fifo[(q->head + q->count) % TX21_DEPTH] = f;
        ++q->count;
    }
    k_spin_unlock(&tx21_lock, key);
    tx21_wake();
    return 0;
}

/* Called only after checking the bond, destination, local identity, L4,
 * route and the appropriate subscription, immediately before notify. */
static bool tx21_commit(unsigned kind, uint32_t token) {
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    struct tx21_lane *q = &tx21_lanes[kind];
    bool valid = token && token == q->token;
    bool wake = false;
    if (valid) {
        /* Routing and security checks can be preempted after dequeue. Check
         * age again immediately before handing a nonzero body to Zephyr. */
        uint32_t now = (uint32_t)k_uptime_ticks();
        if (!q->zero && now - q->queued_at >= k_ms_to_ticks_ceil32(TX21_FRESH_MS)) {
            atomic_inc(&tx21_stale);
            tx21_discard(q);
            q->token = 0;
            valid = false;
            wake = q->force;
        } else {
            q->started = now;
            q->committed = true;
            if (!q->zero) q->may_hold = true;
        }
    }
    k_spin_unlock(&tx21_lock,key);
    if (wake) tx21_wake();
    return valid;
}
static void tx21_done(struct bt_conn *conn, void *user_data) {
    (void)conn;
    uint32_t token = (uint32_t)(uintptr_t)user_data;
    struct tx21_lane *q = &tx21_lanes[token & 1U];
    bool wake = false;
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    if (token && q->token == token) {
        uint32_t elapsed = (uint32_t)k_uptime_ticks() - q->started;
        uint32_t ms = k_ticks_to_ms_floor32(elapsed);
        if (ms > (uint32_t)atomic_get(&tx22_peak_ms)) atomic_set(&tx22_peak_ms, ms);
        atomic_inc(&tx22_done_count);
        q->token = 0;
        /* The watchdog and completion can both run on a stalled system
         * queue. Whichever retires the token first must enforce its age. */
        if (elapsed >= k_ms_to_ticks_ceil32(TX21_TIMEOUT_MS)) {
            atomic_inc(&tx22_late);
            atomic_inc(&tx21_timeout);
            atomic_set(&tx22_errno, -ETIMEDOUT);
            tx21_discard(q);
        }
        if (q->zero) q->may_hold = q->force = q->overload = false;
        q->failures = q->strikes = 0;
        q->delayed = false;
        wake = q->count || q->force;
    }
    k_spin_unlock(&tx21_lock,key);
    if (wake) tx21_wake();
}

/* Caller holds tx21_lock. A burst of five errors switches to one release
 * probe after 300, 600, 1200, then 2400 ms between attempts. Stop on link
 * loss, after a bounded drain on route change, or when awaiting a CCC edge.
 * A missing completion already consumed the fast delay in its watchdog. */
static uint32_t tx22_retry(struct tx21_lane *q, uint32_t now, int err, bool watchdog) {
    atomic_set(&tx22_errno, err);
    bool closed = err == -ENOTCONN || err == -ECANCELED;
    if (q->committed && !closed && err != -EACCES && !q->retiring) {
        if (!q->strikes) q->first_error = now;
        q->last_error = now;
        if (q->strikes < TX21_RETRIES) ++q->strikes;
    } else {
        q->strikes = 0;
    }
    if (!q->force || closed) {
        q->paused = closed;
        return 0;
    }
    if (q->failures < TX21_RETRIES + TX22_MAX_SHIFT) ++q->failures;
    uint32_t delay;
    if (q->failures < TX21_RETRIES) {
        delay = watchdog ? 0 : 10U << (q->failures-1);
    } else {
        if (q->failures == TX21_RETRIES) atomic_inc(&tx21_exhausted);
        if (q->retiring || (err == -EACCES && q->failures == TX21_RETRIES + TX22_MAX_SHIFT)) {
            q->paused = true;
            return 0;
        }
        delay = TX22_SLOW_MS << (q->failures - TX21_RETRIES);
    }
    if (delay) {
        q->delayed = true;
        q->retry_at = now + k_ms_to_ticks_ceil32(delay);
    }
    return delay;
}

/* At most one attempt per invocation. Each lane has its own watchdog and
 * recovery budget. Return the next wake in ms, or zero when idle. */
static uint32_t tx21_step(unsigned kind) {
    struct tx21_lane *q = &tx21_lanes[kind];
    struct tx21_frame f = {0};
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    uint32_t now = (uint32_t)k_uptime_ticks();
    if (q->paused) {
        k_spin_unlock(&tx21_lock,key);
        return 0;
    }
    if (q->token) {
        uint32_t age = now - q->started;
        uint32_t limit = k_ms_to_ticks_ceil32(TX21_TIMEOUT_MS);
        if (age < limit) {
            k_spin_unlock(&tx21_lock,key);
            return k_ticks_to_ms_ceil32(limit - age);
        }
        atomic_inc(&tx21_timeout);
        q->token = 0;
        tx21_discard(q);
        q->force = true;
        uint32_t delay = tx22_retry(q, now, -ETIMEDOUT, true);
        if (delay || q->paused) {
            k_spin_unlock(&tx21_lock,key);
            return delay;
        }
    }
    if (q->delayed && (int32_t)(now - q->retry_at) < 0) {
        uint32_t left = q->retry_at - now;
        k_spin_unlock(&tx21_lock,key);
        return k_ticks_to_ms_ceil32(left);
    }
    q->delayed = false;
    if (q->count && now - q->fifo[q->head].tick >= k_ms_to_ticks_ceil32(TX21_FRESH_MS)) {
        atomic_inc(&tx21_stale);
        tx21_discard(q);
    }
    if (!q->force && !q->count) {
        k_spin_unlock(&tx21_lock,key);
        return 0;
    }
    if (q->force) {
        if (q->failures >= TX21_RETRIES) atomic_inc(&tx22_slow);
        atomic_inc(&tx21_resets);
    } else {
        f = q->fifo[q->head];
        q->head = (q->head + 1) % TX21_DEPTH;
        --q->count;
    }
    uint32_t token;
    do { token = (++tx21_sequence << 1) | kind; } while (!token);
    q->committed = false;
    q->token = token;
    q->started = now;
    q->queued_at = f.tick;
    q->zero = !f.down;
    k_spin_unlock(&tx21_lock,key);

    int err = tx21_send(kind, f.body, token);
    if (!err) return TX21_TIMEOUT_MS;
    key = k_spin_lock(&tx21_lock);
    if (q->token != token) {
        k_spin_unlock(&tx21_lock,key);
        return 0;
    }
    q->token = 0;
    tx21_discard(q);
    if (err != -ENOTCONN) {
        atomic_inc(&tx21_errors);
        if (!f.down && err != -EACCES) q->force = true;
    }
    uint32_t delay = tx22_retry(q, (uint32_t)k_uptime_ticks(), err, false);
    k_spin_unlock(&tx21_lock,key);
    return delay;
}
static void tx21_worker(struct k_work *work) {
    (void)work;
    uint32_t wait = tx21_step(0);
    uint32_t other = tx21_step(1);
    if (!wait || (other && other < wait)) wait = other;
    /* schedule does not postpone a more urgent wake queued by a producer. */
    if (wait) k_work_schedule(&tx21_work, K_MSEC(wait));
}
