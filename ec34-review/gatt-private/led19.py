"""Overlay Fn+0 and shorten the Bolt recovery signal on an already selected slot."""


def _one(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Unexpected status LED source near {old!r}")
    return source.replace(old, new)


def transform_ble(s):
    s = _one(s, "#define CONNECTED_SOLID_MS 5000",
             "#define CONNECTED_SOLID_MS 5000\n#define BOLT_REJOIN_MS 200")
    s = _one(s, "  BT_STATUS_LED_RECONNECTING,\n};",
             "  BT_STATUS_LED_RECONNECTING,\n  BT_STATUS_LED_BOLT_REJOIN,\n};")
    s = _one(s, "  case BT_STATUS_LED_CONNECTED_SOLID:",
             "  case BT_STATUS_LED_BOLT_REJOIN:\n  case BT_STATUS_LED_CONNECTED_SOLID:")
    s = _one(s, "      k_work_schedule(&bt_status_led_work, K_MSEC(CONNECTED_SOLID_MS));",
             """      k_work_schedule(&bt_status_led_work, current_pattern == BT_STATUS_LED_BOLT_REJOIN
                          ? K_MSEC(BOLT_REJOIN_MS) : K_MSEC(CONNECTED_SOLID_MS));""")
    anchor = "  const bool open_profile = zmk_ble_active_profile_is_open();"
    s = _one(s, anchor, anchor + """

  /* Remember only this visit to a bound Bolt slot. The self-test may cover
   * the first link. A USB cable alone does not deselect forced wireless.
   * This records a profile connection, not authentication or HID readiness. */
  static bool bolt_seen;
  const bool bolt = !usb_connected && !open_profile && zmk_ble_active_profile_index() == 3;
  const bool rejoined = bolt && bolt_seen;
  if (!bolt) {
    bolt_seen = false;
  } else if (connected) {
    bolt_seen = true;
  }
""")
    s = _one(s, """      bt_status_led_start_pattern(BT_STATUS_LED_CONNECTED_SOLID, 0);
    } else if (current_pattern != BT_STATUS_LED_CONNECTED_SOLID) {""",
             """      bt_status_led_start_pattern(rejoined ? BT_STATUS_LED_BOLT_REJOIN
                                           : BT_STATUS_LED_CONNECTED_SOLID, 0);
    } else if (current_pattern != BT_STATUS_LED_CONNECTED_SOLID &&
               current_pattern != BT_STATUS_LED_BOLT_REJOIN) {""")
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
