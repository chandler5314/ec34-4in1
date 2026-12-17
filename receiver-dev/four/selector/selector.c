/* EC34 first application. Reads both payloads and the journal without writing flash. */
#include <stdint.h>
#include "../common/choice.h"

#define SELECTOR 0x26000u
#define BLE      0x28000u
#define UNI      0x90000u
#define REG(addr) (*(volatile uint32_t *)(uintptr_t)(addr))

struct slot { uint32_t length, crc; };
#define SLOTS ((const volatile struct slot *)(SELECTOR + 0x100u))

/* 16 exceptions and 48 nRF52840 IRQs. No mutable RAM data or C runtime. */
__asm__(
    ".section .vectors, \"a\", %progbits\n"
    ".word 0x20040000\n"
    ".word selector_reset\n"
    ".rept 62\n"
    ".word selector_park\n"
    ".endr\n"
    ".previous\n");

__attribute__((naked, noreturn, used)) void selector_park(void)
{
    /* Both images invalid or an unexpected fault. Leave the reset button working. */
    __asm__ volatile("cpsid i\n1: wfi\nb 1b");
}

static uint32_t crc32(const uint8_t *p, uint32_t n)
{
    /* IEEE CRC-32, reflected, two four-bit lookups per byte. */
    static const uint32_t table[16] = {
        0x00000000, 0x1db71064, 0x3b6e20c8, 0x26d930ac,
        0x76dc4190, 0x6b6b51f4, 0x4db26158, 0x5005713c,
        0xedb88320, 0xf00f9344, 0xd6d6a3e8, 0xcb61b38c,
        0x9b64c2b0, 0x86d3d2d4, 0xa00ae278, 0xbdbdf21c
    };
    uint32_t crc = UINT32_MAX;
    for (uint32_t i = 0; i < n; i++) {
        crc ^= p[i];
        crc = (crc >> 4) ^ table[crc & 15u];
        crc = (crc >> 4) ^ table[crc & 15u];
    }
    return ~crc;
}

__attribute__((naked, noreturn)) static void enter_image(uint32_t base __attribute__((unused)))
{
    /* No stack operations after changing MSP. Zephyr M4 reset.S uses BASEPRI,
     * so a PRIMASK inherited from the selector would keep IRQs disabled. */
    __asm__ volatile(
        "ldr r1, [r0]\n"
        "ldr r2, [r0, #4]\n"
        "ldr r3, =0xe000ed08\n"
        "str r0, [r3]\n"
        "dsb sy\n"
        "isb sy\n"
        "movs r3, #0\n"
        "msr control, r3\n"
        "isb sy\n"
        "msr basepri, r3\n"
        "msr faultmask, r3\n"
        "msr msp, r1\n"
        "isb sy\n"
        "cpsie i\n"
        "bx r2");
}

static void try_image(unsigned int index)
{
    uint32_t base = index ? UNI : BLE;
    uint32_t end = index ? EC34_LOG_START : UNI;
    uint32_t size = SLOTS[index].length;
    if (size < 0x102u || size > end - base) return;
    uint32_t msp = REG(base);
    uint32_t reset = REG(base + 4u);
    if (msp <= 0x20000000u || msp > 0x20040000u || (msp & 7u)) return;
    if (!(reset & 1u) || reset < base + 0x101u || reset >= base + size) return;
    if (crc32((const uint8_t *)(uintptr_t)base, size) == SLOTS[index].crc) {
        enter_image(base);
    }
}

__attribute__((noreturn, used)) static void select_image(void)
{
    REG(0xe000e010u) = 0;                    /* SysTick CTRL */
    REG(0xe000e180u) = UINT32_MAX;           /* NVIC ICER */
    REG(0xe000e184u) = UINT32_MAX;
    REG(0xe000e280u) = UINT32_MAX;           /* NVIC ICPR */
    REG(0xe000e284u) = UINT32_MAX;
    REG(0xe000ed04u) = (1u << 27) | (1u << 25); /* Clear PendSV and pending SysTick */
    REG(0xe000ed08u) = SELECTOR;              /* VTOR */
    __asm__ volatile("dsb sy\nisb sy" ::: "memory");
    unsigned int preferred = ec34_choice_read() == EC34_UNI;
    try_image(preferred);
    try_image(preferred ^ 1u);
    selector_park();
}

__attribute__((naked, noreturn, used)) void selector_reset(void)
{
    __asm__ volatile("cpsid i\nb select_image");
}
