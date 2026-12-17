/* Host-only tests. All records live in this process and contain synthetic data. */
#include <assert.h>
#include <stdio.h>
#include "storage.c" /* Exercise the real settings callbacks and reset volatile state on boot. */

#ifdef NDEBUG
#error Tests require assertions
#endif

enum { EXPECTED_BLOCK = 8192, RECORD_LEN = 36 };
enum fault { NONE, NO_SPACE, DROP_WRITE, PARTIAL_WRITE, FAIL_AFTER_WRITE, LOAD_ERROR,
             READ_ERROR, SHORT_READ };
static enum fault fault;
static unsigned saves;
static const struct ec34_pair sample = {.address = {1,2,3,4,5}, .key = {42}};

struct entry {
    const char *path;
    size_t size;
    uint8_t bytes[64];
};
static const struct entry baseline[] = {
    {"bt/keys/fixture", 4, {0xaa,0x55,0xbb,0x66}},
    {"ble/profiles/0", 2, {0x12,0x45}},
    {"ec34/v1", 3, {0xea,0x11,0x34}},
    {"ec34u/slot", 0, {0}},
    {"ec34u/slot/other", 1, {0x99}},
    {"ec34u/other", 1, {0x42}},
};
#define ENTRIES (sizeof(baseline) / sizeof(baseline[0]))
static struct entry flash[ENTRIES];
static struct entry *const slot = &flash[3];

static void check_neighbors(void) {
    for (size_t i = 0; i < ENTRIES; ++i) {
        if (&flash[i] != slot) assert(!memcmp(&flash[i], &baseline[i], sizeof(*flash)));
    }
}

static ssize_t read_bytes(void *ctx, void *out, size_t n) {
    struct entry *item = ctx;
    assert(item == slot && n <= item->size);
    if (fault == READ_ERROR) return -EIO;
    if (fault == SHORT_READ && n) --n;
    memcpy(out, item->bytes, n);
    return (ssize_t)n;
}

int settings_load_subtree_direct(const char *tree, settings_load_direct_cb cb, void *ctx) {
    assert(!strcmp(tree, "ec34u"));
    if (fault == LOAD_ERROR) return -EIO;
    size_t n = strlen(tree);
    for (size_t i = 0; i < ENTRIES; ++i) {
        struct entry *item = &flash[i];
        if (!item->size || strncmp(item->path, tree, n) || item->path[n] != '/') continue;
        int rc = cb(item->path + n + 1, item->size, read_bytes, item, ctx);
        if (rc) return rc;
    }
    return 0;
}

int settings_save_one(const char *path, const void *value, size_t n) {
    assert(!strcmp(path, slot->path) && n == RECORD_LEN);
    ++saves;
    if (fault == NO_SPACE) return -ENOSPC;
    if (fault == DROP_WRITE) return 0;
    if (fault == PARTIAL_WRITE) {
        /* Old CRC survives, but the first half contains the new block limit. */
        memcpy(slot->bytes, value, n / 2);
        return -EIO;
    }
    slot->size = n;
    memcpy(slot->bytes, value, n);
    check_neighbors();
    return fault == FAIL_AFTER_WRITE ? -EIO : 0;
}

static void reboot(void) {
    fault = NONE;
    loaded = 0;
    assert(!ec34_storage_ready());
    assert(!strcmp(handler_path, "ec34u"));
    if (slot->size) assert(handler_set("slot", slot->size, read_bytes, slot) == 0);
    assert(!ec34_storage_ready());
    assert(handler_commit() == 0 && ec34_storage_ready());
    check_neighbors();
}

static void expect_load(uint32_t expected) {
    struct ec34_pair result;
    uint32_t first = 0;
    assert(ec34_load(&result, &first) == 0);
    assert(first == expected && !memcmp(&sample, &result, sizeof(sample)));
}

static void expect_load_failure(int error) {
    struct ec34_pair result;
    memset(&result, 0xa5, sizeof(result));
    struct ec34_pair before = result;
    uint32_t first = 73;
    assert(ec34_load(&result, &first) == error);
    assert(first == 73 && !memcmp(&before, &result, sizeof(result)));
}

static void expect_reserve_failure(const struct ec34_pair *pair, uint32_t first, int error) {
    uint32_t limit = 19;
    assert(ec34_reserve(pair, first, &limit) == error);
    assert(limit == 19);
}

static void start_fresh(void) {
    memcpy(flash, baseline, sizeof(flash));
    saves = 0;
    reboot();
    expect_load_failure(-ENOENT);
    uint32_t limit;
    assert(ec34_reserve(&sample, 0, &limit) == 0 && limit == EXPECTED_BLOCK);
    assert(saves == 1);
    expect_load(limit);
}

static void test_restart(void) {
    start_fresh();
    for (unsigned i = 1; i <= 4; ++i) {
        reboot();
        uint32_t first, limit;
        struct ec34_pair result;
        assert(ec34_load(&result, &first) == 0 && first == i * EXPECTED_BLOCK);
        assert(ec34_reserve(&result, first, &limit) == 0 && limit == first + EXPECTED_BLOCK);
        expect_load(limit);
    }
    assert(saves == 5);
}

static void test_integrity(void) {
    start_fresh();
    assert(crc32_ieee((const uint8_t *)"123456789", 9) == 0xcbf43926u);
    for (size_t i = 0; i < RECORD_LEN; ++i) {
        slot->bytes[i] ^= 1;
        expect_load_failure(-EBADMSG);
        slot->bytes[i] ^= 1;
    }
    for (size_t n = 1; n <= RECORD_LEN + 1; ++n) {
        if (n == RECORD_LEN) continue;
        slot->size = n;
        expect_load_failure(-EBADMSG);
    }
    slot->size = RECORD_LEN;
    fault = SHORT_READ;
    expect_load_failure(-EBADMSG);
    fault = READ_ERROR;
    expect_load_failure(-EBADMSG);
    fault = LOAD_ERROR;
    expect_load_failure(-EIO);
    reboot();
    expect_load(EXPECTED_BLOCK);
    struct record incompatible;
    memcpy(&incompatible, slot->bytes, RECORD_LEN);
    ++incompatible.version;
    incompatible.crc = crc32_ieee((const uint8_t *)&incompatible, offsetof(struct record, crc));
    memcpy(slot->bytes, &incompatible, RECORD_LEN);
    expect_load_failure(-EBADMSG);
    assert(saves == 1);
}

static void test_write_failures(void) {
    start_fresh();
    fault = NO_SPACE;
    expect_reserve_failure(&sample, EXPECTED_BLOCK, -ENOSPC);
    reboot();
    expect_load(EXPECTED_BLOCK);
    fault = DROP_WRITE;
    expect_reserve_failure(&sample, EXPECTED_BLOCK, -EIO);
    struct ec34_pair replacement = sample;
    replacement.key[15] = 1;
    expect_reserve_failure(&replacement, 0, -EIO);
    replacement = sample;
    replacement.address[4] = 7;
    expect_reserve_failure(&replacement, 0, -EIO);
    reboot();
    expect_load(EXPECTED_BLOCK);
    /* An ambiguous write or failed verification must not release a range.
       A committed record still advances the next boot's starting counter. */
    const enum fault cases[] = {FAIL_AFTER_WRITE, SHORT_READ, READ_ERROR, LOAD_ERROR};
    uint32_t first = EXPECTED_BLOCK;
    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        fault = cases[i];
        expect_reserve_failure(&sample, first, -EIO);
        reboot();
        first += EXPECTED_BLOCK;
        expect_load(first);
    }
    uint32_t limit;
    assert(ec34_reserve(&sample, first, &limit) == 0 && limit == first + EXPECTED_BLOCK);
    reboot();
    expect_load(limit);
    fault = PARTIAL_WRITE;
    expect_reserve_failure(&sample, limit, -EIO);
    reboot();
    expect_load_failure(-EBADMSG);
    /* A new owner-initiated association may replace an invalid record. */
    assert(ec34_reserve(&replacement, 1234, &limit) == 0);
    reboot();
    uint32_t restored;
    struct ec34_pair result;
    assert(ec34_load(&result, &restored) == 0 && restored == 1234 + EXPECTED_BLOCK);
    assert(!memcmp(&result, &replacement, sizeof(result)));
}

static void test_overflow(void) {
    start_fresh();
    uint32_t last = UINT32_MAX - EXPECTED_BLOCK;
    uint32_t limit;
    assert(ec34_reserve(&sample, last, &limit) == 0 && limit == UINT32_MAX);
    reboot();
    expect_load(UINT32_MAX);
    expect_reserve_failure(&sample, last + 1, -EOVERFLOW);
    expect_reserve_failure(&sample, UINT32_MAX, -EOVERFLOW);
    assert(saves == 2);
    expect_load(UINT32_MAX);
}

int main(void) {
    test_restart();
    test_integrity();
    test_write_failures();
    test_overflow();
    check_neighbors();
    puts("PASS: storage restart, integrity, write recovery, overflow and settings isolation");
    return 0;
}
