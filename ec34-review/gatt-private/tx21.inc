/* SPDX-License-Identifier: MIT
 * Bolt only. The two lanes share a system work item, never the ZMK HOG
 * queue. No waiting for space and at most one outstanding submit per lane.
 * Tick subtraction stays unsigned across a low-word wrap. */
#define TX21_DEPTH 8
#define TX21_FRESH_MS 80
#define TX21_TIMEOUT_MS 160
#define TX21_RETRIES 5
struct tx21_frame {
    uint32_t tick;
    uint8_t body[7];
    bool down;
};
struct tx21_lane {
    struct tx21_frame fifo[TX21_DEPTH];
    uint32_t token, started, retry_at;
    uint8_t head, count, failures;
    bool zero, may_hold, force, delayed, overload, committed;
};
static struct tx21_lane tx21_lanes[2];
static struct k_spinlock tx21_lock;
static uint32_t tx21_sequence;
atomic_t tx21_stale, tx21_overflow, tx21_timeout, tx21_errors, tx21_resets, tx21_exhausted;
static void tx21_worker(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(tx21_work, tx21_worker);
static int tx21_send(unsigned kind, const uint8_t *body, uint32_t token);

static void tx21_wake(void) {
    k_work_reschedule(&tx21_work, K_NO_WAIT);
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
        q->failures = 0;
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
    struct tx21_frame f = {.tick = (uint32_t)k_uptime_ticks()};
    memcpy(f.body, body, len);
    f.down = memcmp(f.body, (uint8_t[7]){0}, len) != 0;
    struct tx21_lane *q = &tx21_lanes[kind];
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    if (q->failures >= TX21_RETRIES) {
        /* A new input permits one more bounded recovery round, with zero first. */
        q->failures = 0;
        q->delayed = false;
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
    if (valid) q->committed = true;
    if (valid && !q->zero) q->may_hold = true;
    k_spin_unlock(&tx21_lock,key);
    return valid;
}
static void tx21_done(struct bt_conn *conn, void *user_data) {
    (void)conn;
    uint32_t token = (uint32_t)(uintptr_t)user_data;
    struct tx21_lane *q = &tx21_lanes[token & 1U];
    bool wake = false;
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    if (token && q->token == token) {
        q->token = 0;
        if (q->zero) q->may_hold = q->force = q->overload = false;
        q->failures = 0;
        q->delayed = false;
        wake = q->count || q->force;
    }
    k_spin_unlock(&tx21_lock,key);
    if (wake) tx21_wake();
}

/* At most one attempt per invocation. Each lane has its own watchdog and
 * recovery budget. Failure of a partial release also requires all-up. */
static bool tx21_step(unsigned kind) {
    struct tx21_lane *q = &tx21_lanes[kind];
    struct tx21_frame f = {0};
    k_spinlock_key_t key = k_spin_lock(&tx21_lock);
    uint32_t now = (uint32_t)k_uptime_ticks();
    if (q->token) {
        if (now - q->started < k_ms_to_ticks_ceil32(TX21_TIMEOUT_MS)) {
            k_spin_unlock(&tx21_lock,key);
            return true;
        }
        atomic_inc(&tx21_timeout);
        q->token = 0;
        tx21_discard(q);
        q->force = true;
        if (++q->failures >= TX21_RETRIES) atomic_inc(&tx21_exhausted);
    }
    if (q->failures >= TX21_RETRIES) {
        k_spin_unlock(&tx21_lock,key);
        return false;
    }
    if (q->delayed && (int32_t)(now - q->retry_at) < 0) {
        k_spin_unlock(&tx21_lock,key);
        return true;
    }
    q->delayed = false;
    if (q->count && now - q->fifo[q->head].tick >= k_ms_to_ticks_ceil32(TX21_FRESH_MS)) {
        atomic_inc(&tx21_stale);
        tx21_discard(q);
    }
    if (!q->force && !q->count) {
        k_spin_unlock(&tx21_lock,key);
        return false;
    }
    if (q->force) {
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
    q->zero = !f.down;
    k_spin_unlock(&tx21_lock,key);

    int err = tx21_send(kind, f.body, token);
    if (!err) return true;
    key = k_spin_lock(&tx21_lock);
    if (q->token != token) {
        k_spin_unlock(&tx21_lock,key);
        return false;
    }
    q->token = 0;
    tx21_discard(q);
    bool pending = false;
    if (err != -ENOTCONN) {
        atomic_inc(&tx21_errors);
        if (!f.down && err != -EACCES) q->force = true;
        if (q->force) {
            if (++q->failures < TX21_RETRIES) {
                q->retry_at = now + k_ms_to_ticks_ceil32(10U << (q->failures-1));
                q->delayed = pending = true;
            } else {
                atomic_inc(&tx21_exhausted);
            }
        }
    }
    k_spin_unlock(&tx21_lock,key);
    return pending;
}
static void tx21_worker(struct k_work *work) {
    (void)work;
    bool pending = tx21_step(0);
    pending |= tx21_step(1);
    /* schedule does not postpone a more urgent wake queued by a producer. */
    if (pending) k_work_schedule(&tx21_work, K_MSEC(10));
}
