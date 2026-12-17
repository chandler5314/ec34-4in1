/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host-only tests for the EC34 client. No packet is read, retained or emitted.
 * These mocks can acknowledge an operation but cannot complete a binding.
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "unifying.h"

#if !defined(EC34_PORT) || defined(NDEBUG)
#error "Build with -DEC34_PORT and assertions enabled"
#endif

enum { QUEUE_LEN = 8, FAILSAFE = 2000 };
static struct unifying_state client;
static struct unifying_interface transport;
static struct unifying_ring_buffer tx, rx;
static void *outbound[QUEUE_LEN], *inbound[QUEUE_LEN];
static uint8_t unused_addr[UNIFYING_ADDRESS_LEN], unused_key[UNIFYING_AES_BLOCK_LEN];
static uint32_t now, deadline;
static unsigned calls, iterations, time_reads, size_reads, input_reads;
static bool drop_ack, invalid_address;
static bool check_hidpp_error;

/* Test time advances only on calls into the wait hook or explicit test steps.
 * Bound unexpected loops even if a change accidentally removes the hook. */
static uint32_t fake_time(void) {
    ++time_reads;
    assert(time_reads < FAILSAFE);
    return now;
}

bool ec34_continue(void) {
    ++iterations;
    assert(iterations < FAILSAFE);
    if ((int32_t)(now - deadline) >= 0) return false;
    ++now;
    return true;
}

static uint8_t discard(const uint8_t *data, uint8_t len) {
    assert(data && len && len <= UNIFYING_MAX_PAYLOAD_LEN);
    if (check_hidpp_error) {
        struct unifying_hidpp_1_0_short reply;
        assert(len == UNIFYING_HIDPP_1_0_SHORT_LEN);
        assert(!unifying_checksum_verify(data, len));
        unifying_hidpp_1_0_short_unpack(&reply, data);
        assert(reply.sub_id == UNIFYING_HIDPP_1_0_SUB_ID_ERROR_MSG);
        assert(reply.params[0] == UNIFYING_HIDPP_1_0_SUB_ID_GET_REGISTER);
        assert(reply.params[2] == UNIFYING_HIDPP_1_0_ERROR_INVALID_SUBID);
    }
    ++calls;
    assert(calls < FAILSAFE);
    return drop_ack ? 1 : 0;
}
static bool no_input(void) { return false; }
static uint8_t no_size(void) { ++size_reads; return 0; }
static uint8_t no_read(uint8_t *dest, uint8_t n) {
    (void)dest;
    (void)n;
    ++input_reads;
    return 0;
}
static uint8_t address_result(const uint8_t *addr) {
    (void)addr;
    return invalid_address ? 1 : 0;
}
static uint8_t ignore_channel(uint8_t channel) { (void)channel; return 0; }

static void begin(uint32_t start, uint32_t duration) {
    now = start;
    deadline = start + duration;
    calls = iterations = time_reads = size_reads = input_reads = 0;
    drop_ack = invalid_address = false;
    assert(!unifying_interface_init(&transport, discard, no_read, no_input,
                                    no_size, address_result, ignore_channel, fake_time, NULL));
    assert(!unifying_ring_buffer_init(&tx, outbound, QUEUE_LEN));
    assert(!unifying_ring_buffer_init(&rx, inbound, QUEUE_LEN));
    unifying_state_init(&client, &transport, &tx, &rx, unused_addr, unused_key, 0,
                        UNIFYING_DEFAULT_TIMEOUT_KEYBOARD, 0);
}

static void end(void) {
    assert(!input_reads && !size_reads && !rx.count);
    assert(!client.aes_counter);
    unifying_state_buffers_clear(&client);
    assert(!tx.count && !rx.count);
}

static enum unifying_error try_bind(void) {
    /* Placeholder identity and no simulated receiver or secrets. */
    return unifying_pair(&client, 0, 0, 0, 0, 0, 0, "EC34", 4);
}

static void test_ring(void) {
    int values[QUEUE_LEN + 1] = {0};
    struct unifying_ring_buffer ring;
    void *entries[QUEUE_LEN];
    assert(unifying_ring_buffer_init(&ring, entries, 0) != UNIFYING_SUCCESS);
    assert(!unifying_ring_buffer_init(&ring, entries, QUEUE_LEN));
    for (unsigned rep = 0; rep < 20; ++rep) {
        for (unsigned i = 0; i < QUEUE_LEN; ++i)
            assert(!unifying_ring_buffer_push_back(&ring, &values[i]));
        assert(unifying_ring_buffer_full(&ring));
        assert(unifying_ring_buffer_push_back(&ring, &values[QUEUE_LEN]) ==
               UNIFYING_BUFFER_FULL_ERROR);
        for (unsigned i = 0; i < QUEUE_LEN; ++i) {
            assert(unifying_ring_buffer_peek_front(&ring) == &values[i]);
            assert(unifying_ring_buffer_pop_front(&ring) == &values[i]);
        }
        assert(unifying_ring_buffer_empty(&ring));
        assert(!unifying_ring_buffer_pop_front(&ring));
        assert(!unifying_ring_buffer_push_front(&ring, &values[0]));
        assert(unifying_ring_buffer_pop_back(&ring) == &values[0]);
    }
    puts("PASS ring capacity, order, front/back wrap, empty");
}

static void test_absence(void) {
    begin(0, 100);
    invalid_address = true;
    assert(try_bind() == UNIFYING_SET_ADDRESS_ERROR);
    assert(!calls && !tx.count);
    end();
    begin(100, 100);
    drop_ack = true;
    assert(try_bind() != UNIFYING_SUCCESS);
    assert(calls && calls <= UNIFYING_CHANNELS_LEN && !tx.count);
    end();
    puts("PASS address error and no-receiver pairing return cleanly");
}

static void test_deadline(uint32_t start, uint32_t window) {
    begin(start, window);
    /* A transport ACK without the corresponding response is not a pairing. */
    assert(try_bind() != UNIFYING_SUCCESS);
    assert(now == deadline && tx.count == 0);
    if (window) assert(calls >= 2);
    else assert(calls == 0);
    end();
}

static void test_drop_recover(void) {
    begin(200, 100);
    drop_ack = true;
    assert(unifying_tick(&client) == UNIFYING_TRANSMIT_ERROR);
    assert(tx.count == 1 && calls == 1);
    const void *pending = unifying_ring_buffer_peek_front(&tx);
    assert(pending);
    ++now;
    assert(unifying_tick(&client) == UNIFYING_TRANSMIT_ERROR);
    assert(tx.count == 1 && unifying_ring_buffer_peek_front(&tx) == pending);
    drop_ack = false;
    ++now;
    assert(!unifying_tick(&client));
    assert(tx.count == 0 && calls == 3);
    assert(client.previous_transmit == now);
    end();
    begin(300, 500);
    for (unsigned attempt = 0; attempt < 12; ++attempt) {
        drop_ack = true;
        assert(unifying_connect(&client) != UNIFYING_SUCCESS);
        /* The EC34 owner must discard stale wake attempts before reconnect. */
        unifying_state_buffers_clear(&client);
        assert(!tx.count && !rx.count);
    }
    drop_ack = false;
    assert(!unifying_connect(&client));
    assert(!tx.count && !rx.count);
    end();
    puts("PASS dropped ACK retains one retry, reconnect after clearing stale work");
}

static void test_queue_limit(void) {
    begin(100, 1000);
    const uint16_t requested = 40;
    for (unsigned i = 0; i < QUEUE_LEN; ++i) {
        assert(!unifying_set_timeout(&client, requested));
    }
    assert(unifying_set_timeout(&client, requested) == UNIFYING_BUFFER_FULL_ERROR);
    assert(calls == 0 && tx.count == QUEUE_LEN);
    drop_ack = true;
    assert(unifying_tick(&client) == UNIFYING_TRANSMIT_ERROR);
    assert(tx.count == QUEUE_LEN && client.timeout == UNIFYING_DEFAULT_TIMEOUT_KEYBOARD);
    drop_ack = false;
    assert(!unifying_tick(&client));
    assert(tx.count == QUEUE_LEN - 1 && client.timeout == requested);
    assert(client.next_transmit == now + requested * 7u / 8u);
    unifying_state_buffers_clear(&client);
    assert(!tx.count && !rx.count);
    end();
    puts("PASS full client queue, pending timeout only committed on ACK, buffer cleanup");
}

static void test_tick(uint32_t start) {
    begin(start, 300);
    const uint32_t period = (UNIFYING_DEFAULT_TIMEOUT_KEYBOARD * 7u) / 8u;
    assert(!unifying_tick(&client) && calls == 1);
    assert(client.previous_transmit == now && client.next_transmit == now + period);
    for (uint32_t delta = 0; delta < period; ++delta) {
        now = start + delta;
        assert(!unifying_tick(&client) && calls == 1);
    }
    now = start + period;
    assert(!unifying_tick(&client) && calls == 2);
    assert(client.previous_transmit == now);
    assert(client.next_transmit == start + 2u * period);
    end();
}

/* Regression for decrazyo/unifying#5. Exercise the public tick path using
 * an in-memory query. The response must remain an error, with a fresh checksum. */
static void test_hidpp_reply(void) {
    begin(200, 300);
    struct unifying_receive_entry *query =
        unifying_receive_entry_create(UNIFYING_HIDPP_1_0_SHORT_LEN);
    assert(query);
    struct unifying_hidpp_1_0_short request;
    uint8_t params[UNIFYING_HIDPP_1_0_SHORT_PARAMS_LEN] = {0};
    unifying_hidpp_1_0_short_init(&request, 1, UNIFYING_HIDPP_1_0_SUB_ID_GET_REGISTER, params);
    unifying_hidpp_1_0_short_pack(query->payload, &request);
    assert(!unifying_checksum_verify(query->payload, query->length));
    assert(!unifying_ring_buffer_push_back(&rx, query));
    check_hidpp_error = true;
    assert(!unifying_tick(&client));
    assert(calls == 1 && !rx.count && !tx.count);
    check_hidpp_error = false;
    end();
    puts("PASS unsupported HID++ request returns an error with a valid final checksum");
}

int main(void) {
    test_ring();
    test_absence();
    test_drop_recover();
    test_hidpp_reply();
    test_queue_limit();
    test_deadline(42, 0);
    test_deadline(0, 70);
    test_deadline(UINT32_MAX - 30u, 70);
    puts("PASS cancelled wait and ACK-without-response deadline, including wrap");
    test_tick(0);
    test_tick(0x80000001u);
    test_tick(UINT32_MAX - 5u);
    puts("PASS first tick at late uptime, deadline and 32-bit rollover");
    return 0;
}
