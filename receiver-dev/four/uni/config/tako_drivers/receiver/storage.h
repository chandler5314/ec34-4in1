/* EC34 owner-initiated receiver association. Private to the radio worker. */
#pragma once
#include <stdint.h>
#include <stdbool.h>

struct ec34_pair {
    uint8_t address[5];
    uint8_t key[16];
};

/* All functions run while the radio worker is idle. No printing of bond data. */
int ec34_load(struct ec34_pair *pair, uint32_t *first);
int ec34_reserve(const struct ec34_pair *pair, uint32_t first, uint32_t *limit);
bool ec34_storage_ready(void);
