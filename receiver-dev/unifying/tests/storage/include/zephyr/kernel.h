#pragma once
#include <stdint.h>
#define ARG_UNUSED(x) ((void)(x))
#define BUILD_ASSERT(cond) _Static_assert(cond, #cond)
typedef int atomic_t;
static inline int atomic_get(const atomic_t *value) { return *value; }
static inline void atomic_set(atomic_t *value, int n) { *value = n; }
