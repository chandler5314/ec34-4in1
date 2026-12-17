/* Dedicated nRF52840 ESB transmitter for the EC34 keyboard worker. */
#include <errno.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/init.h>
#include <zephyr/drivers/clock_control.h>
#include <zephyr/drivers/clock_control/nrf_clock_control.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/onoff.h>
#include <esb.h>
#include <hal/nrf_clock.h>
#include <hal/nrf_radio.h>

#include "unifying.h"
#include "radio.h"

BUILD_ASSERT(CONFIG_ESB_MAX_PAYLOAD_LENGTH == 32);
BUILD_ASSERT(UNIFYING_ADDRESS_LEN == 5);

/* On this nRF52840 build the selector enters with NVIC IRQs disabled.
 * Before clk_init enables the shared POWER/CLOCK IRQ, discard a bootloader
 * HFCLKSTARTED latch. Otherwise nrfx's anomaly 201 filter can consume it
 * before Zephyr has a pending request, then ignore the real completion.
 * Never run this from radio init/wake. Do not stop or start any clock. */
#define EC34_HF_PREINIT_PRIORITY 29
BUILD_ASSERT(IS_ENABLED(CONFIG_SOC_NRF52840) && IS_ENABLED(CONFIG_CLOCK_CONTROL_NRF));
BUILD_ASSERT(EC34_HF_PREINIT_PRIORITY < CONFIG_CLOCK_CONTROL_INIT_PRIORITY);
static bool inherited_hf_event;
static int ec34_hf_preinit(void)
{
    nrf_clock_int_disable(NRF_CLOCK, NRF_CLOCK_INT_HF_STARTED_MASK);
    inherited_hf_event = nrf_clock_event_check(NRF_CLOCK, NRF_CLOCK_EVENT_HFCLKSTARTED);
    if (inherited_hf_event) {
        nrf_clock_event_clear(NRF_CLOCK, NRF_CLOCK_EVENT_HFCLKSTARTED);
    }
    return 0;
}
SYS_INIT(ec34_hf_preinit, PRE_KERNEL_1, EC34_HF_PREINIT_PRIORITY);

bool ec34_radio_hf_stale(void)
{
    return inherited_hf_event;
}

static struct onoff_manager *hfclk;
static struct onoff_client hf_client;
static atomic_t initialized;
static atomic_t healthy;
static atomic_t ack_count;
static atomic_t tx_success;
static K_SEM_DEFINE(tx_done, 0, 1);

/* Only the worker reads or changes the destination and ACK cache. */
static bool address_set;
static bool channel_set;
static bool suspended;
static struct esb_payload ack;

bool ec34_radio_ok(void)
{
    return atomic_get(&healthy) != 0;
}

uint32_t ec34_radio_acks(void)
{
    return (uint32_t)atomic_get(&ack_count);
}

static int request_hfclk(void)
{
    hfclk = z_nrf_clock_control_get_onoff(CLOCK_CONTROL_NRF_SUBSYS_HF);
    if (!hfclk) {
        return -ENODEV;
    }
    sys_notify_init_spinwait(&hf_client.notify);
    int rc = onoff_request(hfclk, &hf_client);
    if (rc < 0) {
        return rc;
    }

    /* Share the crystal with USB, taking a reference only during RF use. */
    uint32_t start = k_uptime_get_32();
    for (;;) {
        int result;
        rc = sys_notify_fetch_result(&hf_client.notify, &result);
        if (rc == 0) {
            return result;
        }
        if (rc != -EAGAIN || k_uptime_get_32() - start >= 150U) {
            (void)onoff_cancel_or_release(hfclk, &hf_client);
            return rc == -EAGAIN ? -ETIMEDOUT : rc;
        }
        k_sleep(K_MSEC(1));
    }
}

/* PTX only. No RX, timer or pending transaction during an idle interval.
 * Retain the ESB configuration to avoid reallocating PPI and IRQs. */
void ec34_radio_idle(void)
{
    if (!ec34_radio_ok() || !esb_is_idle()) return;
    if (onoff_release(hfclk) >= 0) {
        suspended = true;
        atomic_clear(&healthy);
    }
}

int ec34_radio_wake(void)
{
    if (!suspended) return ec34_radio_ok() ? 0 : -EIO;
    int rc = request_hfclk();
    if (rc) return rc;
    suspended = false;
    atomic_set(&healthy, 1);
    return 0;
}

static void radio_fault(void)
{
    /* A late IRQ must never complete a subsequent transaction. Stop until reboot. */
    atomic_clear(&healthy);
    ack.length = 0;
    unsigned int key = irq_lock();
    esb_disable();
    /* esb_disable tears down IRQs and PPI but does not stop an active RADIO. */
    nrf_radio_shorts_set(NRF_RADIO, 0);
    nrf_radio_task_trigger(NRF_RADIO, NRF_RADIO_TASK_DISABLE);
    irq_unlock(key);
    (void)onoff_release(hfclk);
}

static void esb_event(const struct esb_evt *event)
{
    if (event->evt_id == ESB_EVENT_TX_SUCCESS || event->evt_id == ESB_EVENT_TX_FAILED) {
        atomic_set(&tx_success, event->evt_id == ESB_EVENT_TX_SUCCESS);
        k_sem_give(&tx_done);
    }
}

static uint8_t set_address(const uint8_t address[UNIFYING_ADDRESS_LEN])
{
    address_set = false;
    if (!ec34_radio_ok() || !address) {
        return 1;
    }

    const uint8_t base[] = {address[3], address[2], address[1], address[0]};
    if (esb_set_base_address_0(base) || esb_set_prefixes(&address[4], 1) ||
        esb_enable_pipes(BIT(0))) {
        radio_fault();
        return 1;
    }
    address_set = true;
    return 0;
}

static uint8_t set_channel(uint8_t channel)
{
    channel_set = false;
    if (!ec34_radio_ok() || !memchr(unifying_channels, channel, UNIFYING_CHANNELS_LEN)) {
        return 1;
    }
    if (esb_set_rf_channel(channel)) {
        radio_fault();
        return 1;
    }
    channel_set = true;
    return 0;
}

static uint8_t transmit_payload(const uint8_t *data, uint8_t length)
{
    struct esb_payload tx = {.pipe = 0, .noack = false, .length = length};
    ack.length = 0;
    if (!ec34_radio_ok() || !address_set || !channel_set || !data ||
        !length || length > sizeof(tx.data)) {
        return 1;
    }

    memcpy(tx.data, data, length);
    if (esb_write_payload(&tx) || esb_start_tx() || k_sem_take(&tx_done, K_MSEC(12))) {
        radio_fault();
        return 1;
    }
    if (!atomic_get(&tx_success)) {
        /* ESB retains a failed packet. Remove it before the library changes channel. */
        if (esb_flush_tx()) {
            radio_fault();
        }
        return 1;
    }

    atomic_inc(&ack_count);
    /* The radio ISR queues the ACK before issuing TX_SUCCESS. At most one
     * reply is expected. Drain the FIFO here, never from the event ISR. */
    struct esb_payload reply;
    int rc;
    while ((rc = esb_read_rx_payload(&reply)) == 0) {
        if (!ack.length && reply.pipe == 0 && reply.length && reply.length <= sizeof(ack.data)) {
            ack = reply;
        }
    }
    if (rc != -ENODATA) {
        radio_fault();
        return 1;
    }
    return 0;
}

static bool payload_available(void)
{
    return ack.length != 0;
}

static uint8_t payload_size(void)
{
    return ack.length;
}

static uint8_t receive_payload(uint8_t *data, uint8_t capacity)
{
    uint8_t length = ack.length;
    ack.length = 0;
    if (!data || length > capacity || !length) {
        return 0;
    }
    memcpy(data, ack.data, length);
    return length;
}

int ec34_radio_init(struct unifying_interface *interface)
{
    if (!interface) {
        return -EINVAL;
    }
    if (!atomic_cas(&initialized, 0, 1)) {
        return -EALREADY;
    }

    int rc = request_hfclk();
    if (rc) {
        return rc;
    }

    struct esb_config cfg = ESB_DEFAULT_CONFIG;
    cfg.tx_mode = ESB_TXMODE_MANUAL;
    cfg.event_handler = esb_event;
    cfg.retransmit_delay = 600;
    cfg.retransmit_count = 3;
    rc = esb_init(&cfg);
    if (rc) {
        (void)onoff_release(hfclk);
        return rc;
    }
    rc = esb_set_address_length(UNIFYING_ADDRESS_LEN);
    if (rc) {
        radio_fault();
        return rc;
    }
    if (unifying_interface_init(interface, transmit_payload, receive_payload,
                                payload_available, payload_size, set_address, set_channel,
                                k_uptime_get_32, NULL) != UNIFYING_SUCCESS) {
        radio_fault();
        return -EINVAL;
    }
    atomic_set(&healthy, 1);
    return 0;
}
