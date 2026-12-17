/* SPDX-License-Identifier: MIT
 * Appended to the Unifying receiver. Recovery stays available in retry,
 * offline and fault states, with no command or storage side effects. */
bool ec34_uni_pairing_busy(void);
bool ec34_uni_pairing_busy(void) {
    return atomic_get(&holding) || atomic_get(&command)==PAIR || atomic_get(&phase)==PAIRING;
}
