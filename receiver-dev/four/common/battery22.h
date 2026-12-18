/* EC34, P0.29 / AIN5. Included once by the selector in each image.
 * Matrix scans and all battery ADC transactions run on the system workqueue.
 * Never read the ADC from a key callback, an ISR or the indicator spinlock. */
#pragma once
#include <zephyr/drivers/sensor.h>

BUILD_ASSERT(DT_IO_CHANNELS_INPUT(DT_CHOSEN(zmk_battery)) == 5, "Use E73 AI5");
BUILD_ASSERT(DT_PROP(DT_CHOSEN(zmk_battery), full_ohms) == 2820000 &&
             DT_PROP(DT_CHOSEN(zmk_battery), output_ohms) == 2000000);

/* Atomic snapshot for the read-only USB diagnostic. Errors replace old values. */
static atomic_t battery22_last = ATOMIC_INIT(-ENODATA);
static atomic_t battery22_queries;
int ec34_battery_percent(void);

static int __attribute__((noinline)) battery22_sample(void) {
    const struct device *dev = DEVICE_DT_GET(DT_CHOSEN(zmk_battery));
    struct sensor_value voltage, level;
    if (!device_is_ready(dev)) return -ENODEV;
    int rc = sensor_sample_fetch_chan(dev, SENSOR_CHAN_GAUGE_STATE_OF_CHARGE);
    if (rc) return -EIO;
    if (sensor_channel_get(dev, SENSOR_CHAN_GAUGE_VOLTAGE, &voltage) ||
        sensor_channel_get(dev, SENSOR_CHAN_GAUGE_STATE_OF_CHARGE, &level)) return -EIO;
    if (voltage.val1 < 2 || voltage.val1 > 4 ||
        voltage.val2 < 0 || voltage.val2 >= 1000000 ||
        level.val1 < 0 || level.val1 > 100 || level.val2 != 0) return -ERANGE;
    int mv = voltage.val1 * 1000 + voltage.val2 / 1000;
    /* Reject a disconnected input and readings outside a plausible cell range.
     * The ZMK driver can legitimately return 0% with a valid cell attached. */
    if (mv < 2500 || mv > 4400) return -ERANGE;
    return (mv << 8) | level.val1;
}

int __attribute__((noinline)) ec34_battery_percent(void) {
    int result = battery22_sample();
    atomic_set(&battery22_last, result);
    return result < 0 ? result : result & 255;
}

static int battery22_status(const struct shell *sh, size_t argc, char **argv) {
    ARG_UNUSED(argc);
    ARG_UNUSED(argv);
    int v = atomic_get(&battery22_last);
#if IS_ENABLED(CONFIG_ESB)
    shell_print(sh, "EC34V/1 rev=224 mv=%d pct=%d err=%d queries=%u",
#else
    shell_print(sh, "EC34V/1 rev=222 mv=%d pct=%d err=%d queries=%u",
#endif
                v < 0 ? -1 : v >> 8, v < 0 ? -1 : v & 255, v < 0 ? v : 0,
                (unsigned)atomic_get(&battery22_queries));
    return 0;
}
SHELL_CMD_REGISTER(ec34battery, NULL, "Last EC34 battery sample (read only)", battery22_status);
