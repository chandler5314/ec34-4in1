"""Route the existing status LED writes through the read-only Fn+0 indicator."""


def _one(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Unexpected status LED source near {old!r}")
    return source.replace(old, new)


def transform_ble(s):
    return _one(s, """static void bt_status_led_set(bool on) {
  gpio_pin_set_dt(&bt_status_led, on ? 1 : 0);
  led_on = on;
}""", """extern bool ec34_pairing_busy(void);
extern void ec34_led_normal(bool on);
void ec34_led_raw(bool on);
bool ec34_led_priority(void);
void ec34_led_raw(bool on) {
  gpio_pin_set_dt(&bt_status_led, on ? 1 : 0);
}
bool ec34_led_priority(void) {
  return ec34_waiting_digits() || ec34_pairing_busy() ||
         (current_pattern == BT_STATUS_LED_PAIRING && ec34_output_override() != 1);
}
static void bt_status_led_set(bool on) {
  ec34_led_normal(on);
  led_on = on;
}""")


def transform_uni(s):
    anchor = "static void indicate(struct k_work *work);"
    s = _one(s, anchor, """extern bool ec34_uni_pairing_busy(void);
extern void ec34_led_normal(bool on);
void ec34_led_raw(bool on);
bool ec34_led_priority(void);
void ec34_led_raw(bool on) {
    gpio_pin_set_dt(&led, on);
}
bool ec34_led_priority(void) {
    int s = atomic_get(&phase);
    return s == PAIRING || s == FAULT || ec34_uni_pairing_busy();
}
""" + anchor)
    return _one(s, "    gpio_pin_set_dt(&led, lit);", "    ec34_led_normal(lit);")
