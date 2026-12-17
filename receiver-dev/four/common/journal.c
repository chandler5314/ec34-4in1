/* Append one 16-byte choice on a changed Fn selection. Separate from ZMK NVS. */
#include <errno.h>
#include <stdint.h>
#include <zephyr/kernel.h>
#include <zephyr/storage/flash_map.h>
#include "choice.h"
BUILD_ASSERT(sizeof(struct ec34_choice_record)==16);
BUILD_ASSERT(FIXED_PARTITION_OFFSET(ec34_choice)==EC34_LOG_START);
BUILD_ASSERT(FIXED_PARTITION_SIZE(ec34_choice)==EC34_LOG_BYTES);
BUILD_ASSERT(FIXED_PARTITION_OFFSET(storage_partition)==0xec000);
BUILD_ASSERT(FIXED_PARTITION_OFFSET(boot_partition)==0xf4000);
BUILD_ASSERT(EC34_LOG_START+EC34_LOG_BYTES<=FIXED_PARTITION_OFFSET(storage_partition));

uint32_t ec34_selected(void) { return ec34_choice_read(); }

static bool empty_at(uint32_t off) {
    const volatile uint32_t *p = (const volatile uint32_t *)(uintptr_t)(EC34_LOG_START+off);
    return (p[0] & p[1] & p[2] & p[3]) == UINT32_MAX;
}
int ec34_choice_save(uint32_t mode) {
    if (!ec34_choice_valid_mode(mode)) return -EINVAL;
    const volatile struct ec34_choice_record *prev = ec34_choice_latest();
    if (mode == (prev ? prev->mode : EC34_AUTO)) return 0;
    const struct flash_area *fa;
    int rc = flash_area_open(FIXED_PARTITION_ID(ec34_choice),&fa);
    if (rc) return rc;
    if (fa->fa_off != EC34_LOG_START || fa->fa_size != EC34_LOG_BYTES) {
        flash_area_close(fa);
        return -EINVAL;
    }
    uint32_t last = prev ? ((uintptr_t)prev - EC34_LOG_START) : 0u;
    uint32_t page = last & ~(EC34_PAGE - 1u);
    uint32_t off = prev ? last + sizeof(*prev) : 0;
    while (off < page + EC34_PAGE && !empty_at(off)) off += sizeof(*prev);
    if (off >= page + EC34_PAGE) {
        /* Only erase the page that does not contain the newest committed record. */
        off = page ^ EC34_PAGE;
        rc = flash_area_erase(fa,off,EC34_PAGE);
        if (rc) goto done;
    }
    uint32_t seq = prev ? prev->seq + 1u : 1u;
    const struct ec34_choice_record next = {EC34_MAGIC, seq, mode, ec34_choice_check(seq,mode)};
    rc = flash_area_write(fa,off,&next,sizeof(next));
    if (!rc && ec34_choice_read()!=mode) rc = -EIO;
done:
    flash_area_close(fa);
    return rc;
}
