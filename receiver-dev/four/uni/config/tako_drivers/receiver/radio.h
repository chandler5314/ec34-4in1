#pragma once

#include <stdbool.h>
#include <stdint.h>

struct unifying_interface;

/* One keyboard worker owns the interface and calls init once per boot. */
int ec34_radio_init(struct unifying_interface *interface);
void ec34_radio_idle(void);
int ec34_radio_wake(void);
bool ec34_radio_ok(void);
uint32_t ec34_radio_acks(void);
bool ec34_radio_hf_stale(void);
