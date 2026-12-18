"""V22.1 Bolt scheduling and diagnostics. Only the selector owns recovery."""
from pathlib import Path
from hashlib import sha256
from delivery21 import once


def host(s):
    if sha256(s.encode()).hexdigest() != 'af58f5371fa1a30b76538305e67e725f29626fab6995446d7d38189657dec08b':
        raise ValueError("Review the pinned Zephyr connection parameter handler")
    # Leave explicit changes, inbound controller requests, role handling and
    # the PERIPHERAL_PARAM_UPDATE bookkeeping at the end of the function intact.
    anchor = 'LOG_MODULE_REGISTER(bt_conn);'
    s = once(s, anchor, anchor + '\nextern bool ec34_keep22_schedule(struct bt_conn *, bool *);'
             '\nextern void ec34_auto22_result(int rc);')
    # The linked ARM test runs Zephyr's real deferred handler. Fail the build
    # if the synthetic connection in arm22.py no longer fits this Zephyr ABI.
    handler = 'static void deferred_work(struct k_work *work)\n{'
    s = once(s, handler, '''BUILD_ASSERT(offsetof(struct bt_conn, type)==2 && offsetof(struct bt_conn, role)==3);
BUILD_ASSERT(offsetof(struct bt_conn, flags)==4 && offsetof(struct bt_conn, state)==13);
BUILD_ASSERT(offsetof(struct bt_conn, deferred_work.work)==64 && BT_CONN_CONNECTED==7);
BUILD_ASSERT(offsetof(struct bt_conn, le.interval_min)==136 && offsetof(struct bt_conn, le.pending_latency)==144);
BUILD_ASSERT(BT_CONN_PERIPHERAL_PARAM_UPDATE==11 && BT_CONN_PERIPHERAL_PARAM_AUTO_UPDATE==12 &&
             BT_CONN_PERIPHERAL_PARAM_SET==13);
''' + handler)
    decl = 'const struct bt_le_conn_param *param;'
    s = once(s, decl, decl + '\n\tbool track_auto = false;')
    s = once(s, '} else if (IS_ENABLED(CONFIG_BT_GAP_AUTO_UPDATE_CONN_PARAMS)) {',
             '} else if (IS_ENABLED(CONFIG_BT_GAP_AUTO_UPDATE_CONN_PARAMS) &&\n'
             '\t\t   !ec34_keep22_schedule(conn, &track_auto)) {')
    # Only instrument the default submission, never the explicit request.
    anchor = 'CONFIG_BT_PERIPHERAL_PREF_TIMEOUT);\n\n\t\terr = send_conn_le_param_update(conn, param);'
    return once(s, anchor, anchor + '\n\t\tif (track_auto) {\n'
                '\t\t\tec34_auto22_result(err);\n\t\t}')


def ble(s):
    return s + '\n' + Path(__file__).with_name("health22.inc").read_text('utf8')


def layouts(s):
    """Carry the real scan edge through ZMK's message queue. Preserve the
    normal keymap, Fn actions and physical up events even for old messages."""
    if sha256(s.encode()).hexdigest() != 'eccce3df9ca6cba0cb70e85dfafe70baa3535f0d66a418fdbe59fac4d9ae8ed2':
        raise ValueError("Review ZMK physical event queue")
    marker = "struct zmk_kscan_event {"
    s = once(s, marker, Path(__file__).with_name('event22.inc').read_text('utf8')+
             '\n'+marker+'\n    uint32_t sample22;')
    for obj in ('pending_input_event','ev'):
        put = 'k_msgq_put(&physical_layouts_kscan_msgq, &'+obj+', K_NO_WAIT)'
        s = once(s,put+';',obj+'.sample22=(uint32_t)k_uptime_ticks();\n'
                 '        if ('+put+') atomic_inc(&event22_full);')
    marker='        raise_zmk_position_state_changed('
    s = once(s,marker,'        event22_begin(ev.sample22);\n'+marker)
    marker='.timestamp = k_uptime_get()});'
    return once(s,marker,marker+'\n        event22_end();')


def pair(s):
    marker = '    atomic_inc(&completions);'
    return once(s, marker, marker+'''
    atomic_clear(&pilot_limited);
    extern void ec34_notify22_paired(void);
    ec34_notify22_paired();''')


def worker(s):
    marker = 'static __attribute__((noinline)) void r21_dispatch(void) {'
    s = once(s, marker, '''#include <zmk/ble.h>
extern void ec34_health22_poll(void);
extern void ec34_health22_reset(void);
static bool watch22_selected(void) {
    return atomic_get(&ready) && atomic_get(&current_mode)==EC34_BOLT &&
           atomic_get(&route)==2 && !zmk_ble_profile_is_open(3);
}
void ec34_notify22_paired(void) {
    /* Re-evaluate the wait after first pairing, even with no key presses. */
    if (watch22_selected()) ec34_r21_signal();
}
bool ec34_watch22_allowed(void) {
    return watch22_selected() && !atomic_get(&switching);
}
''' + marker)
    marker = '        if (k_msgq_get(&change_queue,&mode,sys_timepoint_timeout(deadline))) {'
    return once(s, marker, '''        /* Preserve the full user-triggered discovery window on open slots.
         * A saved peer has no discovery deadline. A timeout wakes only the
         * selector; a physical selection always takes priority. */
        bool watch22 = watch22_selected();
        if (!watch22) ec34_health22_reset();
        k_timeout_t wait22 = watch22 ? K_SECONDS(1) : sys_timepoint_timeout(deadline);
        if (k_msgq_get(&change_queue,&mode,wait22)) {
            if (watch22) {
                if (!atomic_get(&switching) && watch22_selected())
                    ec34_health22_poll();
                continue;
            }''')
