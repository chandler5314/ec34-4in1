#include <errno.h>
#include <stddef.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/settings/settings.h>
#include <zephyr/sys/crc.h>
#include "storage.h"

#define RECORD "ec34u/slot"
#define VERSION 0x55333401u
#define BLOCK 8192u

struct record {
    uint32_t version, next;
    struct ec34_pair pair;
    uint8_t pad[3];
    uint32_t crc;
};
BUILD_ASSERT(sizeof(struct record) == 36);
static atomic_t loaded;
static int on_value(const char *name, size_t n, settings_read_cb cb, void *arg) {
    /* The worker reads only its own record after ZMK startup is complete. */
    ARG_UNUSED(name); ARG_UNUSED(n); ARG_UNUSED(cb); ARG_UNUSED(arg);
    return 0;
}
static int on_commit(void) { atomic_set(&loaded, 1); return 0; }
SETTINGS_STATIC_HANDLER_DEFINE(ec34u, "ec34u", NULL, on_value, on_commit, NULL);

bool ec34_storage_ready(void) { return atomic_get(&loaded) != 0; }
struct snapshot { struct record r; int result; };
static int read_one(const char *name, size_t n, settings_read_cb cb, void *arg, void *ctx) {
    struct snapshot *s = ctx;
    if (name && !strcmp(name, "slot")) {
        s->result = -EBADMSG;
        if (n == sizeof(s->r) && cb(arg, &s->r, n) == (ssize_t)n &&
            s->r.version == VERSION && s->r.crc == crc32_ieee((const uint8_t *)&s->r, offsetof(struct record, crc))) {
            s->result = 0;
        }
    }
    return 0;
}

int ec34_load(struct ec34_pair *pair, uint32_t *first) {
    struct snapshot s = {.result = -ENOENT};
    int rc = settings_load_subtree_direct("ec34u", read_one, &s);
    if (rc || s.result) return rc ? rc : s.result;
    *pair = s.r.pair;
    *first = s.r.next;
    return 0;
}

int ec34_reserve(const struct ec34_pair *pair, uint32_t first, uint32_t *limit) {
    if (first > UINT32_MAX - BLOCK) return -EOVERFLOW;
    struct record r = {.version = VERSION, .next = first + BLOCK, .pair = *pair};
    r.crc = crc32_ieee((const uint8_t *)&r, offsetof(struct record, crc));
    int rc = settings_save_one(RECORD, &r, sizeof(r));
    if (rc) return rc;
    uint32_t next;
    struct ec34_pair check;
    rc = ec34_load(&check, &next);
    if (rc || next != r.next || memcmp(&check, pair, sizeof(check))) return -EIO;
    *limit = r.next;
    return 0;
}
