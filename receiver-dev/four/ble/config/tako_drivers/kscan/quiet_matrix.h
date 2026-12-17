/* Preserve the stock EC34 scan routine, omit its matrix dumps in this build only. */
#include <zephyr/sys/printk.h>
#undef printk
#define printk(...) do { if (0) { printk(__VA_ARGS__); } } while (0)
