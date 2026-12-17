/* Shared with the freestanding first-stage app. No Zephyr or libc dependency. */
#pragma once
#include <stdint.h>
#define EC34_LOG_START 0xe8000u
#define EC34_PAGE 4096u
#define EC34_LOG_BYTES (2u * EC34_PAGE)
#define EC34_MAGIC 0xec34a701u
#define EC34_AUTO 8u
#define EC34_USB 0u
#define EC34_BOLT 4u
#define EC34_UNI 6u
struct ec34_choice_record { uint32_t magic, seq, mode, check; };
static inline uint32_t ec34_choice_valid_mode(uint32_t x) {
    return x <= EC34_BOLT || x == EC34_UNI || x == EC34_AUTO;
}
static inline uint32_t ec34_choice_check(uint32_t seq, uint32_t mode) {
    return ~(EC34_MAGIC ^ (seq * 0x9e3779b1u) ^ (mode * 0x65a3bc27u));
}
static inline const volatile struct ec34_choice_record *ec34_choice_latest(void) {
    const volatile struct ec34_choice_record *best = 0;
    for (uint32_t i=0; i<EC34_LOG_BYTES; i+=sizeof(struct ec34_choice_record)) {
        const volatile struct ec34_choice_record *r =
            (const volatile struct ec34_choice_record *)(uintptr_t)(EC34_LOG_START+i);
        if (r->magic == EC34_MAGIC && ec34_choice_valid_mode(r->mode) &&
            r->check == ec34_choice_check(r->seq, r->mode) &&
            (!best || (int32_t)(r->seq - best->seq) > 0)) best = r;
    }
    return best;
}
static inline uint32_t ec34_choice_read(void) {
    const volatile struct ec34_choice_record *r = ec34_choice_latest();
    return r ? r->mode : EC34_AUTO;
}
