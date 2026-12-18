"""Exercise production Bolt notification scheduling against a fake, lossy transport."""
from pathlib import Path
import os
import subprocess
import tempfile

here = Path(__file__).resolve().parent
tools = here.parents[1] / "receiver-dev/tools"

source = r"""
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

#define assert(check) do { if (!(check)) { \
    fprintf(stderr, "tx simulation line %d failed: %s\n", __LINE__, #check); \
    exit(EXIT_FAILURE); \
} } while (0)

static uint64_t now;
static int locks;
struct k_spinlock { bool held; };
typedef int k_spinlock_key_t;
static int k_spin_lock(struct k_spinlock *lock) {
    assert(!lock->held);
    lock->held = true;
    return ++locks;
}
static void k_spin_unlock(struct k_spinlock *lock, int key) {
    assert(lock->held && key == locks);
    lock->held = false;
    --locks;
}
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define K_MSEC(ms) (ms)
#define K_NO_WAIT 0
static int64_t k_uptime_ticks(void) { return (int64_t)now; }
#define k_ms_to_ticks_ceil32(t) ((uint32_t)(t))
#define k_ticks_to_ms_floor32(t) ((uint32_t)(t))
#define k_ticks_to_ms_ceil32(t) ((uint32_t)(t))
typedef int atomic_t;
#define atomic_inc(v) (*(v))++
#define atomic_get(v) (*(v))
#define atomic_set(v,x) (*(v)=(x))

struct k_work { void (*cb)(struct k_work *); };
struct k_work_delayable { struct k_work work; };
#define K_WORK_DELAYABLE_DEFINE(w,cb) struct k_work_delayable w = {{cb}}
static struct k_work *scheduled;
static uint64_t due;
static int k_work_reschedule(struct k_work_delayable *w, int ms) {
    assert(ms >= 0 && (!scheduled || scheduled == &w->work));
    scheduled = &w->work;
    due = now + (unsigned)ms;
    return 1;
}

static int k_work_schedule(struct k_work_delayable *w, int ms) {
    return scheduled ? 0 : k_work_reschedule(w, ms);
}

struct bt_conn { int dummy; };
static struct bt_conn link;
struct event {
    unsigned kind;
    uint8_t body[7];
    uint32_t token;
    bool completed;
};
static struct event accepted[128];
static int sent, tries, failures, interrupt, error = -ENOMEM;
static uint32_t preempt;
static bool released(int index) {
    assert(index >= 0 && index < sent);
    return !memcmp(accepted[index].body, (uint8_t[7]){0}, 7);
}
static bool tx21_commit(unsigned kind, uint32_t token);
static void tx21_reset(bool disconnected);
static int tx21_send(unsigned kind, const uint8_t *body, uint32_t token) {
    assert(!locks && kind < 2 && token && sent < (int)ARRAY_SIZE(accepted));
    ++tries;
    if (interrupt) {
        tx21_reset(interrupt == 2);
        interrupt = 0;
        assert(!tx21_commit(kind, token));
        return -ECANCELED;
    }
    if (preempt) {
        now += preempt;
        preempt = 0;
        assert(!tx21_commit(kind, token));
        return -ECANCELED;
    }
    if (!failures || error == -ENOMEM) assert(tx21_commit(kind, token));
    if (failures > 0) {
        --failures;
        return error;
    }
    struct event *e = &accepted[sent++];
    memcpy(e->body, body, kind ? 4 : 7);
    e->kind = kind;
    e->token = token;
    return 0;
}
static uint32_t ec34_event22_tick(void) { return (uint32_t)k_uptime_ticks(); }
#include "tx21.inc"

static void complete(int index) {
    assert(index >= 0 && index < sent && !accepted[index].completed);
    struct event *e = &accepted[index];
    e->completed = true;
    tx21_done(&link, (void *)(uintptr_t)e->token);
    assert(!locks);
}
static void step(void) {
    assert(scheduled);
    if (now < due) now = due;
    struct k_work *work = scheduled;
    scheduled = NULL;
    work->cb(work);
    assert(!locks);
}
static void settle(void) {
    for (int i = 0; i < 120; ++i) {
        int j = 0;
        while (j < sent && accepted[j].completed) ++j;
        if (j < sent) complete(j);
        else if (scheduled) step();
        else return;
    }
    assert(!"retry loop");
}
static void push(unsigned kind, uint8_t value) {
    uint8_t body[7] = {0};
    body[kind ? 0 : 1] = value;
    assert(tx21_enqueue(kind, body) == 0);
    memset(body, 0xcc, sizeof(body));
    assert(!locks);
}
static void expect(int index, unsigned kind, uint8_t value) {
    assert(index >= 0 && index < sent && accepted[index].kind == kind);
    uint8_t expected[7] = {0};
    expected[kind ? 0 : 1] = value;
    assert(!memcmp(accepted[index].body, expected, sizeof(expected)));
}
static void only_zeros(int first) {
    for (int i=first; i<sent; ++i) assert(released(i));
}
static void reach_backoff(void) {
    for (int i = 0; i < 20 && !tx21_exhausted; ++i) step();
    assert(tx21_exhausted == 1 && scheduled && due == now + TX22_SLOW_MS);
    assert(!tx22_fault());
}
static void normal(unsigned k, uint8_t key) {
    int base = sent;
    push(k, key);
    push(k, 0);
    step();
    assert(sent == base + 1);
    expect(base, k, key);
    settle();
    assert(sent == base + 2);
    expect(base + 1, k, 0);
}

static void exercise(int test, unsigned k) {
    uint8_t key = k ? 0xe9 : 4;
    now = UINT32_MAX - 10u;
    switch (test) {
    case 0:   /* A blocked keyboard must not block volume release, and vice versa. */
        push(k, key);
        step();
        expect(0, k, key);
        push(k, 0);
        push(1-k, k ? 5 : 0xea);
        step();
        assert(sent == 2);
        expect(1, 1-k, k ? 5 : 0xea);
        push(1-k, 0);
        complete(1);
        step();
        assert(sent == 3);
        expect(2, 1-k, 0);
        complete(0);
        settle();
        assert(sent == 4);
        expect(3, k, 0);
        break;
    case 1:   /* Delayed worker. Exercise age calculation across a 32-bit wrap. */
        push(k, key);
        push(k, 0);
        now += 100;
        settle();
        only_zeros(0);
        break;
    case 2:   /* A burst queued while the work thread is stalled must not replay. */
        for (int i = 0; i < 6; ++i) {
            push(k, key);
            push(k, 0);
        }
        settle();
        only_zeros(0);
        break;
    case 3:   /* A lost release is retried without repeating the original press. */
        push(k, key);
        step();
        complete(0);
        failures = 1;
        push(k, 0);
        settle();
        assert(tries == 3 && sent == 2 && now >= (uint64_t)UINT32_MAX);
        expect(0, k, key);
        expect(1, k, 0);
        break;
    case 4:   /* Sustained congestion must stop spinning, then recover on readiness. */
        push(k, key);
        step();
        complete(0);
        failures = 100;
        push(k, 0);
        reach_backoff();
        assert(sent == 1 && tries == 1 + TX21_RETRIES && tx21_exhausted == 1);
        failures = 0;
        tx21_ready();
        settle();
        assert(sent == 2);
        expect(1, k, 0);
        break;
    case 5:   /* Work resumes only after a disconnect and a new same-slot session. */
        push(k, key);
        push(k, 0);
        tx21_reset(true);
        tx21_ready();
        settle();
        only_zeros(0);
        break;
    case 6:   /* Old completion must not retire a release submitted on a new link. */
        push(k, key);
        step();
        push(k, key + 1);
        tx21_reset(true);
        tx21_ready();
        step();
        assert(sent == 2 && accepted[0].token != accepted[1].token);
        expect(1, k, 0);
        complete(0);
        push(k, key);
        step();
        assert(sent == 2);
        complete(1);
        settle();
        assert(sent == 3);
        expect(2, k, key);
        push(k, 0);
        settle();
        expect(3, k, 0);
        break;
    case 7:   /* Leaving the profile discards presses but still releases the old peer. */
        push(k, key);
        step();
        push(k, key + 1);
        tx21_reset(false);
        complete(0);
        settle();
        assert(sent == 2);
        expect(1, k, 0);
        break;
    case 8:   /* Missing completion: watchdog may only offer an all-up report. */
        push(k, key);
        step();
        push(k, key + 1);
        push(k, 0);
        now += 200;
        step();
        assert(sent == 2);
        expect(1, k, 0);
        complete(0);
        settle();
        only_zeros(1);
        break;
    case 9:   /* A refused press and any queued sequence must never be replayed. */
        failures = 1;
        push(k, key);
        push(k, key + 1);
        push(k, 0);
        settle();
        tx21_ready();
        settle();
        only_zeros(0);
        break;
    case 10:  /* Never replay the report after a missing connection. */
    case 11:  /* A refused subscription or insufficient security must not leak input. */
    case 12:  /* Routing changed between dequeue and submission. */
        error = test == 10 ? -ENOTCONN : test == 11 ? -EACCES : -ECANCELED;
        failures = 1;
        push(k, key);
        push(k, 0);
        settle();
        tx21_ready();
        settle();
        assert(!sent);
        break;
    case 13:  /* A second release must still reach a new connection. */
        push(k, key);
        step();
        complete(0);
        error = -ENOTCONN;
        failures = 1;
        push(k, 0);
        settle();
        tx21_reset(true);
        tx21_ready();
        settle();
        assert(sent == 2);
        expect(1, k, 0);
        break;
    case 14:  /* Last key-up delayed after a successful press. */
        push(k, key);
        step();
        complete(0);
        push(k, 0);
        now += TX21_FRESH_MS;
        settle();
        assert(sent == 2 && tx21_stale == 1);
        expect(1, k, 0);
        break;
    case 15:  /* Route or link changed during the pre-submit checks. */
    case 16:
        interrupt = test == 15 ? 1 : 2;
        push(k, key);
        step();
        assert(!sent && !interrupt);
        tx21_ready();
        settle();
        only_zeros(0);
        break;
    case 17:  /* Every callback is missing, including all-up. */
        push(k, key);
        step();
        push(k, 0);
        reach_backoff();
        assert(tx21_timeout == TX21_RETRIES);
        assert(sent == TX21_RETRIES);
        only_zeros(1);
        tx21_ready();
        settle();
        assert(sent == TX21_RETRIES + 1);
        only_zeros(1);
        break;
    case 18:  /* Fresh input cannot overtake a pending release retry. */
        push(k, key);
        step();
        complete(0);
        failures = 1;
        push(k, 0);
        step();
        assert(sent == 1 && !failures);
        push(k, key + 1);
        push(k, 0);
        settle();
        assert(sent == 4);
        expect(1, k, 0);
        expect(2, k, key + 1);
        expect(3, k, 0);
        break;
    case 19: {  /* The failed frame releases just one key in a chord. */
        uint8_t chord[7] = {0};
        chord[k ? 0 : 1] = key;
        chord[2] = key + 1;
        assert(tx21_enqueue(k, chord) == 0);
        step();
        complete(0);
        failures = 1;
        push(k, key);
        settle();
        assert(sent == 2 && !memcmp(accepted[0].body, chord, sizeof(chord)));
        expect(1, k, 0);
        break;
    }
    case 20:  /* Just below the stale cutoff, preserve the complete pair. */
        push(k, key);
        push(k, 0);
        now += TX21_FRESH_MS - 1;
        settle();
        assert(sent == 2 && !tx21_stale);
        expect(0, k, key);
        expect(1, k, 0);
        break;
    case 21: { /* No new input or edge is required after transient congestion. */
        push(k, key);
        step();
        complete(0);
        uint64_t begin = now;
        failures = TX21_RETRIES;
        push(k, 0);
        reach_backoff();
        assert(!failures && sent == 1 && tx22_errno == -ENOMEM);
        settle();
        assert(now >= begin + 450 && sent == 2 && tx22_slow == 1 && !tx22_fault());
        expect(1, k, 0);
        break;
    }
    case 22:  /* Completion dequeued first when a stalled worker resumes. */
        push(k, key);
        step();
        now += 2000;
        push(k, key + 1);
        push(k, 0);
        complete(0);
        settle();
        assert(sent == 2 && tx22_late == 1 && tx21_timeout == 1);
        assert(tx22_peak_ms == 2000 && tx22_done_count == 2 && tx22_errno == -ETIMEDOUT);
        assert(!tx22_fault());
        expect(1, k, 0);
        break;
    case 23:  /* L4 restored before subscription. No need to wait for next edge. */
        push(k, key);
        step();
        complete(0);
        tx21_reset(true);
        error = -EACCES;
        failures = TX21_RETRIES;
        tx21_ready();
        reach_backoff();
        assert(!failures && tx22_errno == -EACCES);
        settle();
        assert(sent == 2 && tx22_slow == 1 && !tx22_fault());
        expect(1, k, 0);
        break;
    case 24: { /* Persistent errors, 32-bit wrap, typing during backoff. */
        push(k, key);
        step();
        complete(0);
        failures = 100;
        push(k, 0);
        uint64_t start = now;
        reach_backoff();
        for (int i = 0; i < 5; ++i) {
            uint64_t until = due;
            for (int j = 0; j < 8; ++j) {
                push(k, key + j);
                push(k, 0);
            }
            assert(due == until && sent == 1);
            step();
            assert(tx22_fault() == (now - start >= TX22_FAULT_MS ? 1U<<k : 0U));
            assert(due - now == (TX22_SLOW_MS << (i < 3 ? i+1 : 3)));
        }
        assert(tx21_exhausted == 1 && tx22_slow == 5 && tx22_fault());
        failures = 0;
        settle();
        assert(sent == 2 && !tx22_fault());
        expect(1, k, 0);
        break;
    }
    case 25: { /* Drop while unhealthy. A stale wake must not probe a dead link. */
        push(k, key);
        step();
        complete(0);
        failures = 100;
        push(k, 0);
        reach_backoff();
        for (int i=0; i<3; ++i) step();
        assert(tx22_fault());
        int before = tries;
        tx21_reset(true);
        settle();
        assert(!scheduled && tries == before && !tx22_fault());
        failures = 0;
        tx21_ready();
        settle();
        assert(sent == 2);
        expect(1, k, 0);
        break;
    }
    case 26:  /* Leaving Bolt must silence its slow probes on a retained link. */
        push(k, key);
        step();
        complete(0);
        failures = 100;
        push(k, 0);
        reach_backoff();
        tx21_reset(false);
        settle();
        assert(!scheduled && !tx22_fault() && tries == 1 + 2*TX21_RETRIES);
        failures = 0;
        tx21_ready();
        settle();
        assert(sent == 2);
        expect(1, k, 0);
        break;
    case 27:  /* The watchdog wins. The retired callback cannot count twice. */
        push(k, key);
        step();
        now += TX21_TIMEOUT_MS;
        step();
        complete(0);
        assert(tx21_timeout == 1 && tx22_late == 0 && tx22_done_count == 0);
        now += 15;
        complete(1);
        settle();
        assert(tx22_done_count == 1 && tx22_peak_ms == 15 && sent == 2);
        expect(1, k, 0);
        break;
    case 28: { /* Healthy lane stays responsive despite slow release probes. */
        push(k, key);
        step();
        complete(0);
        failures = TX21_RETRIES;
        push(k, 0);
        reach_backoff();
        uint64_t backoff = due;
        push(1-k, key + 1);
        step();
        expect(1, 1-k, key + 1);
        now += 30;
        complete(1);
        push(1-k, 0);
        step();
        expect(2, 1-k, 0);
        now += 15;
        complete(2);
        settle();
        assert(sent == 4 && tx22_slow == 1 && now >= backoff);
        expect(3, k, 0);
        break;
    }
    case 29: { /* Synthetic competing traffic. No assumption about C548 slots. */
        const unsigned latency[] = {7, 15, 30, 45, 60, 75};
        for (int j = 0; j < 30; ++j) {
            push(k, key + (j % 3));
            step();
            push(k, 0);
            now += latency[j % ARRAY_SIZE(latency)];
            complete(j*2);
            step();
            now += latency[(j+1) % ARRAY_SIZE(latency)];
            complete(j*2+1);
            expect(j*2, k, key + (j % 3));
            expect(j*2+1, k, 0);
        }
        assert(sent == 60 && tx22_peak_ms == 75 && tx22_done_count == 60);
        assert(!tx21_stale && !tx21_timeout && !tx22_fault());
        break;
    }
    case 30:  /* No CCC: a dormant lane must not restart an otherwise good link. */
        push(k, key);
        step();
        complete(0);
        error = -EACCES;
        failures = 100;
        push(k, 0);
        settle();
        assert(!scheduled && tx22_slow == TX22_MAX_SHIFT && !tx22_fault());
        failures = 0;
        tx21_ready();
        settle();
        assert(sent == 2);
        expect(1, k, 0);
        break;
    case 31:  /* A late all-up already releases the host. No stale tail replay. */
        push(k, key);
        step();
        complete(0);
        push(k, 0);
        step();
        push(k, key + 1);
        now += TX21_TIMEOUT_MS;
        complete(1);
        settle();
        assert(sent == 2 && tx22_late == 1 && tx21_timeout == 1 && !tx22_fault());
        break;
    case 32:  /* The commit check uses the initial enqueue timestamp. */
        push(k, key);
        now += TX21_FRESH_MS - 1;
        preempt = 1;
        settle();
        assert(!sent && !preempt && tx21_stale == 1);
        break;
    case 33:  /* Preemption during a chord transition requires immediate all-up. */
        push(k, key);
        step();
        complete(0);
        push(k, key + 1);
        preempt = 500;
        settle();
        assert(sent == 2 && !preempt && tx21_stale == 1);
        expect(1, k, 0);
        break;
    case 34:  /* Only multiple confirmed failures across 2 s count. */
        push(k, key);
        step();
        now += 5000;
        step();
        assert(!tx22_fault());
        for (int i=0; i<16 && !tx22_fault(); ++i) step();
        assert(tx22_fault() && tx21_timeout >= TX21_RETRIES && tx22_slow > 0);
        only_zeros(1);
        tx21_reset(true);
        settle();
        assert(!scheduled && !tx22_fault());
        tx21_ready();
        settle();
        only_zeros(1);
        break;
    default:
        assert(!"unknown test");
    }
    normal(k, key);
}

int main(int argc, char **argv) {
    assert(argc == 3);
    exercise(atoi(argv[1]), atoi(argv[2]));
    return 0;
}
"""

env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(tools/"zig-cache"),
           ZIG_LOCAL_CACHE_DIR=str(tools/"zig-local"))
cc = tools / "hostcc/ziglang/zig.exe"
with tempfile.TemporaryDirectory() as t:
    path = Path(t) / "transport.c"
    path.write_text(source, "utf8")
    out = path.with_suffix(".exe")
    subprocess.run([str(cc), "cc", "-std=c11", "-Wall", "-Werror", "-I", str(here),
                    str(path), "-o", str(out)], env=env, check=True, timeout=180)
    for kind in (0, 1):
        for test in range(35):
            subprocess.run([str(out), str(test), str(kind)], check=True, timeout=10)
print("PASS Bolt transport: 35 cases each keyboard/media, queue stalls, wrap, overflow, "
      "slow release recovery, synthetic traffic, late callbacks, CCC, route and watchdog")
