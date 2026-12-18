"""Bolt reconnect sequence, V22 stalled-advertiser recovery and linked ARM tests.

Keep every asynchronous fallback on the same selector thread as Fn changes.
No pairing window, persistent writes, or changes to ordinary BT advertising.
"""

def _one(s, key, replacement):
    if s.count(key) != 1:
        raise ValueError(("V21 reconnect anchor", key[:72], s.count(key)))
    return s.replace(key, replacement, 1)


_WINDOW = r'''
/* C548 can remain silent on a bound general advertisement after replug.
 * Always return to directed advertising. After two short compatibility
 * windows stay directed, with no further advertising transitions. */
enum r21_phase { R21_FIRST_D, R21_FIRST_G, R21_LONG_D, R21_LAST_G, R21_HOLD_D };
static bool r21_direct(enum r21_phase phase) {
    return phase==R21_FIRST_D || phase==R21_LONG_D || phase==R21_HOLD_D;
}
static uint32_t r21_ticks(enum r21_phase phase) {
    return k_ms_to_ticks_ceil32(phase==R21_FIRST_D ? 5000 :
                               phase==R21_LONG_D ? 24000 : 2000);
}
/* The physical selector sets prefer_general to 0 or 1. These one-use
 * values mean the current watchdog owns the budget for this start. */
enum { R21_NEXT_G=2, R21_NEXT_D=3 };
extern void ec34_r21_signal(void);
extern bool ec34_watch22_allowed(void);
void ec34_r21_due(bool switching);
void ec34_adv22_poll(void);
static atomic_t adv22_attempts, adv22_err, adv22_event;
static void r21_alarm(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(r21_timer, r21_alarm);
static struct k_spinlock r21_lock;
static struct r21_attempt {
    bt_addr_le_t peer;
    uint8_t local;
    uint8_t remaining;
    bool stopped;
    enum r21_phase phase;
    uint32_t deadline;
    uint32_t generation;
} r21_window;

static void r21_invalidate(void) {
    k_spinlock_key_t key=k_spin_lock(&r21_lock);
    r21_window.generation++;
    r21_window.remaining=0;
    atomic_clear(&adv22_event);
    k_spin_unlock(&r21_lock,key);
}

static void r21_alarm(struct k_work *work) {
    ARG_UNUSED(work);
    k_spinlock_key_t key=k_spin_lock(&r21_lock);
    bool active=r21_window.remaining!=0;
    k_spin_unlock(&r21_lock,key);
    if (active) ec34_r21_signal();
}

static void r21_arm(uint8_t local, const bt_addr_le_t *peer, enum r21_phase phase, bool stopped) {
    /* The saved peer can disconnect before the initial discovery window
     * has expired. This path is reachable only for a validated bond. */
    atomic_clear(&pilot_limited);
    const uint32_t delay=stopped ? k_ms_to_ticks_ceil32(500) : r21_ticks(phase);
    uint32_t deadline=(uint32_t)k_uptime_ticks()+delay;
    k_spinlock_key_t key=k_spin_lock(&r21_lock);
    r21_window=(struct r21_attempt){.peer=*peer, .local=local, .stopped=stopped,
                                    .phase=phase, .remaining=stopped ? 2 : 3,
                                    .generation=r21_window.generation+1, .deadline=deadline};
    k_spin_unlock(&r21_lock,key);
    if (k_work_reschedule(&r21_timer,K_TICKS(delay))<0) atomic_set(&adv_err,-EIO);
}
'''

_EXPIRE = r'''
/* Once a saved Bolt peer owns this profile, the selector is the only
 * thread that restarts its advertiser. A disconnect work item can run
 * before the old connection object is recycled or while the selector
 * is starting an ad. Hand off a hint, never a start/stop command. */
static void adv22_async_update(void) {
    if (active_profile!=PILOT_SLOT || zmk_ble_profile_is_open(PILOT_SLOT) ||
        atomic_get(&pilot_limited)) {
        update_advertising();
        return;
    }
    if (advertising_status==ZMK_ADV_NONE && !zmk_ble_active_profile_is_connected()) {
        atomic_set(&adv22_event,1);
        ec34_r21_signal();
    }
}

static bool adv22_permitted(void) {
    return active_profile==PILOT_SLOT && ec34_watch22_allowed() &&
           !atomic_get(&pilot_limited) && !ec34_pairing_busy() && !atomic_get(&waiting) &&
           !zmk_ble_profile_is_open(PILOT_SLOT) && pilot_available() &&
           directed_peer(&profiles[PILOT_SLOT].peer) && !zmk_ble_active_profile_is_connected();
}

/* Only a saved peer with a scheduled recovery gets to stay selected
 * when a transient controller error occurs at boot or on Fn+2. */
static bool adv22_deferred_start(int rc) {
    if (rc!=-ENOMEM && rc!=-EBUSY && rc!=-EAGAIN && rc!=-ENOBUFS && rc!=-EIO) return false;
    k_spinlock_key_t key=k_spin_lock(&r21_lock);
    struct r21_attempt plan=r21_window;
    k_spin_unlock(&r21_lock,key);
    if (!plan.stopped || !plan.remaining || advertising_status!=ZMK_ADV_NONE ||
        atomic_get(&pilot_limited) || zmk_ble_profile_is_open(PILOT_SLOT) ||
        !pilot_available() || ec34_local_id(PILOT_SLOT)!=plan.local ||
        bt_addr_le_cmp(&profiles[PILOT_SLOT].peer,&plan.peer) || !directed_peer(&plan.peer))
        return false;
    atomic_set(&adv22_err,rc);
    return true;
}

/* This backoff is selector-owned, with no timer of its own. Generation
 * changes on a new visit, a new normal advertising cycle or a connection. */
static struct {
    uint32_t generation, deadline;
    uint8_t step;
} adv22_retry;

static bool r21_matches(const struct r21_attempt *plan) {
    if (active_profile!=PILOT_SLOT || ec34_output_override()!=2 ||
        atomic_get(&pilot_limited) || zmk_ble_profile_is_open(PILOT_SLOT) ||
        !pilot_available() || ec34_local_id(PILOT_SLOT)!=plan->local ||
        bt_addr_le_cmp(&profiles[PILOT_SLOT].peer,&plan->peer) ||
        !directed_peer(&plan->peer) || zmk_ble_active_profile_is_connected()) return false;
    k_spinlock_key_t key=k_spin_lock(&r21_lock);
    bool valid=r21_window.generation==plan->generation && r21_window.remaining;
    k_spin_unlock(&r21_lock,key);
    return valid;
}

/* Called only by the BLE selector. A stale alarm may arrive after Fn+2,
 * another link or a slot change. Check the current deadline, generation,
 * identity and peer. Never restart a live link or enable limited discovery. */
void ec34_r21_due(bool switching) {
    k_spinlock_key_t key=k_spin_lock(&r21_lock);
    struct r21_attempt plan=r21_window;
    k_spin_unlock(&r21_lock,key);
    if (atomic_clear(&adv22_event) && !switching && !plan.remaining &&
        (!adv22_retry.step || adv22_retry.generation!=plan.generation) &&
        advertising_status==ZMK_ADV_NONE && adv22_permitted()) {
        int rc=update_advertising();
        atomic_set(&adv_err,rc);
        return;
    }
    if (!plan.remaining || plan.phase>=R21_HOLD_D) return;
    int32_t left=(int32_t)(plan.deadline-(uint32_t)k_uptime_ticks());
    if (left>0) {
        k_work_reschedule(&r21_timer,K_TICKS(left));
        return;
    }
    if (!r21_matches(&plan)) return;
    const enum r21_phase next=plan.phase+1;
    const bool directed=r21_direct(next);
    int rc=-EBUSY;
    if (!switching && !ec34_pairing_busy() && !atomic_get(&waiting)) {
        rc=0;
        if (!plan.stopped) {
            if (!!atomic_get(&direct_now)!=r21_direct(plan.phase) ||
                advertising_status!=ZMK_ADV_CONN) return;
            rc=bt_le_adv_stop();
            if (!rc) {
                if (!r21_matches(&plan)) return;
                advertising_status=ZMK_ADV_NONE;
                atomic_clear(&direct_now);
                plan.stopped=true;
            }
        }
        if (!rc) {
            if (advertising_status!=ZMK_ADV_NONE || !r21_matches(&plan)) return;
            atomic_set(&prefer_general,directed ? R21_NEXT_D : R21_NEXT_G);
            rc=update_advertising();
            atomic_clear(&prefer_general);
            if (!rc) {
                if (!r21_matches(&plan) || advertising_status!=ZMK_ADV_CONN) return;
                plan.stopped=false;
                /* A failed direct controller start can leave the existing
                 * safe general path active. Retry the same step, stopping
                 * that advertiser first. Do not grant a fresh window. */
                if (directed && !atomic_get(&direct_now))
                    rc=atomic_get(&direct_err) ? atomic_get(&direct_err) : -EIO;
            }
        }
        atomic_set(&adv_err,rc);
    }
    /* Never stop again if a controller start failed with no active ad.
     * Each transition gets at most three attempts. */
    uint32_t delay=k_ms_to_ticks_ceil32(500);
    if (rc) {
        plan.remaining--;
    } else {
        plan.phase=next;
        plan.remaining=next==R21_HOLD_D ? 0 : 3;
        delay=r21_ticks(next);
    }
    plan.deadline=(uint32_t)k_uptime_ticks()+delay;
    key=k_spin_lock(&r21_lock);
    bool current=r21_window.generation==plan.generation;
    if (current) r21_window=plan;
    k_spin_unlock(&r21_lock,key);
    if (current && plan.remaining && k_work_reschedule(&r21_timer,K_TICKS(delay))<0)
        atomic_set(&adv_err,-EIO);
}

/* Periodic selector safety net. Let the normal sequence run first,
 * including a missed/coalesced timer wake. Never recycle a healthy
 * directed advertiser, even if the receiver has been away for hours. */
void ec34_adv22_poll(void) {
    if (!ec34_watch22_allowed()) return;
    k_spinlock_key_t key=k_spin_lock(&r21_lock);
    struct r21_attempt plan=r21_window;
    k_spin_unlock(&r21_lock,key);
    uint32_t now=(uint32_t)k_uptime_ticks();
    if (plan.remaining) {
        if ((int32_t)(now-plan.deadline)<0) return;
        if ((plan.stopped && advertising_status==ZMK_ADV_NONE) ||
            (!plan.stopped && advertising_status==ZMK_ADV_CONN &&
             !!atomic_get(&direct_now)==r21_direct(plan.phase))) {
            ec34_r21_due(false);
            return;
        }
    }
    if (advertising_status!=ZMK_ADV_NONE &&
        (advertising_status!=ZMK_ADV_CONN || atomic_get(&direct_now))) return;
    if (!adv22_permitted()) return;
    if (!adv22_retry.step || adv22_retry.generation!=plan.generation) {
        adv22_retry.generation=plan.generation;
        adv22_retry.step=1;
        adv22_retry.deadline=now+k_ms_to_ticks_ceil32(1000);
        return;
    }
    if ((int32_t)(now-adv22_retry.deadline)<0) return;
    key=k_spin_lock(&r21_lock);
    bool current=r21_window.generation==plan.generation;
    if (current) r21_window.remaining=0;
    k_spin_unlock(&r21_lock,key);
    if (!current || !adv22_permitted()) return;
    atomic_inc(&adv22_attempts);
    int rc=0;
    if (advertising_status==ZMK_ADV_CONN) {
        if (atomic_get(&direct_now)) return;
        rc=bt_le_adv_stop();
        if (!rc) advertising_status=ZMK_ADV_NONE;
    }
    if (!rc) {
        key=k_spin_lock(&r21_lock);
        current=r21_window.generation==plan.generation;
        k_spin_unlock(&r21_lock,key);
        if (!current || advertising_status!=ZMK_ADV_NONE || !adv22_permitted()) return;
        /* The ordinary fallback remains eligible but never grants a
         * fresh high-rate retry budget when directed startup fails. */
        atomic_set(&prefer_general,R21_NEXT_D);
        rc=update_advertising();
        atomic_clear(&prefer_general);
        if (!rc && !atomic_get(&direct_now))
            rc=atomic_get(&direct_err) ? atomic_get(&direct_err) : -EIO;
    }
    atomic_set(&adv22_err,rc);
    atomic_set(&adv_err,rc);
    adv22_retry.deadline=(uint32_t)k_uptime_ticks()+
                         k_ms_to_ticks_ceil32(1000U<<adv22_retry.step);
    if (adv22_retry.step<5) adv22_retry.step++;
}
'''


def pilot(s):
    key = "static int pilot_advertise(void) {"
    s = _one(s, key, _WINDOW + "\n" + key)
    key = """    if (!atomic_set(&prefer_general,0) && !zmk_ble_profile_is_open(PILOT_SLOT) &&
        pilot_available() && directed_peer(peer)) {"""
    s = _one(s, key, """    int request=atomic_set(&prefer_general,0);
    bool automatic=request==R21_NEXT_D || request==R21_NEXT_G;
    bool known=!zmk_ble_profile_is_open(PILOT_SLOT) && pilot_available() && directed_peer(peer);
    if (automatic && !known) return -ENOENT;
    if (known && (!request || request==R21_NEXT_D)) {""")
    key = "            atomic_set(&direct_now,1);"
    s = _one(s, key, key + "\n            if (!automatic) r21_arm(local,peer,R21_FIRST_D,false);")
    key = "    int rc = bt_le_adv_start(&param, ad, ad_n, sd_n ? sd : NULL, sd_n);"
    s = _one(s, key, key + """
    /* Manual general and controller fallback both get a 2 s window.
     * If both starts failed, use two bounded retries after recycling. */
    if (known && !automatic)
        r21_arm(local,peer,rc ? R21_FIRST_D : R21_FIRST_G,rc!=0);""")
    return s + "\n" + _EXPIRE


def ble(s):
    # Invalidate ONLY after a successful explicit stop, preserving the
    # timer if the user's mode change fails before stopping advertising.
    key = "    atomic_clear(&direct_now);\n    active_profile = index;"
    s = _one(s, key, "    r21_invalidate();\n" + key)
    key = "    active_profile = index;\n    int rc = update_advertising();"
    s = _one(s, key, key + """
    if (rc && index==PILOT_SLOT && adv22_deferred_start(rc)) rc=0;""")
    key = "static void update_advertising_callback(struct k_work *work) { update_advertising(); }"
    s = _one(s, key, key.replace("update_advertising();", "adv22_async_update();"))
    key = "        update_advertising();\n        return;\n    }\n\n    if (!ec34_local_link"
    s = _one(s, key, key.replace("update_advertising();", "adv22_async_update();"))
    key = "    update_advertising();\n\n    if (is_conn_active_profile(conn))"
    s = _one(s, key, key.replace("update_advertising();", "adv22_async_update();"))
    key = "    advertising_status = ZMK_ADV_NONE;\n\n    if (err) {"
    return _one(s, key, "    r21_invalidate();\n" + key)


def mode_worker(s):
    key = "K_MSGQ_DEFINE(change_queue, sizeof(uint32_t), 1, 4);"
    s = _one(s, key, r'''#if defined(CONFIG_ZMK_BLE)
/* At most one coalesced wake and one physical request. Do not acquire the
 * switching flag for a wake, so the user can always enqueue a selection. */
K_MSGQ_DEFINE(change_queue, sizeof(uint32_t), 2, 4);
#define R21_WAKE 0x34210000u
static atomic_t r21_pending;
void ec34_r21_signal(void);
extern void ec34_r21_due(bool changing);
void ec34_r21_signal(void) {
    uint32_t wake=R21_WAKE;
    if (atomic_cas(&r21_pending,0,1) && k_msgq_put(&change_queue,&wake,K_NO_WAIT))
        atomic_clear(&r21_pending);
}
static __attribute__((noinline)) void r21_dispatch(void) {
    atomic_clear(&r21_pending);
    if (atomic_get(&ready) && atomic_get(&current_mode)==EC34_BOLT &&
        atomic_get(&route)==2)
        ec34_r21_due(atomic_get(&switching)!=0);
}
#else
''' + key + "\n#endif")
    key = "        if ((mode & 0xffffff00u)==FORGET19_TAG) {"
    return _one(s, key, """        if (mode==R21_WAKE) {
            r21_dispatch();
            continue;
        }
""" + key)

def tests(s):
    # This function runs after profile18.tests. Timers use actual 32768 Hz
    # kernel ticks and the queue transition is inspected before dispatch.
    s = _one(s, 'for function in ("bt_id_get","bt_id_create",',
             'for function in ("sys_clock_tick_get","bt_id_get","bt_id_create",')
    s = _one(s, '    if name=="bt_id_get":', '''    if name=="sys_clock_tick_get":
        result=data.get("ticks21",0)
        uc.reg_write(UC_ARM_REG_R1,0)
    elif name=="k_work_reschedule" and a==symbols["r21_timer"]:
        assert uc.reg_read(UC_ARM_REG_R3)==0
        data["r21_sleep"]=uc.reg_read(UC_ARM_REG_R2)
    elif name=="z_impl_k_msgq_put" and a==symbols["change_queue"]:
        assert uc.reg_read(UC_ARM_REG_R2)==uc.reg_read(UC_ARM_REG_R3)==0
        assert not data.get("r21_wake") and read("r21_pending")
        data["r21_wake"]=struct.unpack("<I",uc.mem_read(b,4))[0]
        assert data["r21_wake"]==0x34210000
    elif name=="bt_id_get":''')
    key = 'print("PASS: ID0 legacy static, ID1 private, independent directed and undirected advertising")'
    return _one(s, key, key + r'''
assert {"CONFIG_SYS_CLOCK_TICKS_PER_SEC=32768","CONFIG_TIMEOUT_64BIT=y"} <= cfg
def r21_set(name,value):
    cpu.mem_write(symbols[name],struct.pack("<I",value))
def r21_post():
    call("r21_alarm",0)
    call("r21_alarm",0)
    assert data.get("r21_wake") and read("r21_pending")
def r21_run():
    assert data.pop("r21_wake")==0x34210000
    call("r21_dispatch")
    assert not read("r21_pending")
def r21_tick(n):
    data["ticks21"]=(data["ticks21"]+n)&0xffffffff
    r21_post()
    r21_run()
def r21_counts():
    return data["stops"], len(data["starts"]), data["dir"]
def r21_new():
    assert call("apply_ble",2)==0
    assert call("apply_ble",4)==0
    assert read("direct_now")==1 and data["r21_sleep"]==5*32768
    return r21_counts()

data.update(ticks21=0xffff0000,bond=peer,connected=0)
r21_set("ready",1)
cpu.mem_write(symbols["profiles"]+66,newtag+peer)
a,b,d=r21_new()
r21_tick(5*32768-1)
assert r21_counts()==(a,b,d) and data["r21_sleep"]==1
r21_tick(1)
assert r21_counts()==(a+1,b+1,d) and not read("direct_now")
assert not read("pilot_limited") and not read("adv_err")
assert data["r21_sleep"]==2*32768
r21_tick(2*32768-1)
assert r21_counts()==(a+1,b+1,d) and data["r21_sleep"]==1
r21_tick(1)
assert r21_counts()==(a+2,b+2,d+1) and read("direct_now") and data["r21_sleep"]==24*32768
# At 8 seconds with no receiver present we must be directed again.
r21_tick(32768)
assert r21_counts()==(a+2,b+2,d+1) and data["r21_sleep"]==23*32768
r21_tick(23*32768)
assert r21_counts()==(a+3,b+3,d+1) and not read("direct_now") and data["r21_sleep"]==2*32768
r21_tick(2*32768)
assert r21_counts()==(a+4,b+4,d+2) and read("direct_now")
data["ticks21"]=(data["ticks21"]+57*32768)&0xffffffff
call("r21_alarm",0)
assert not read("r21_pending") and read("direct_now") and r21_counts()==(a+4,b+4,d+2)
assert not read("pilot_limited") and not read("adv_err")

# A stale wake cannot act on a new visit or on a manual retry.
r21_new()
r21_post()
a,b,d=r21_new()
r21_run()
assert r21_counts()==(a,b,d)
r21_post()
assert call("apply_ble",4)==0 and not read("direct_now")
before=r21_counts()
r21_run()
assert r21_counts()==before
assert data["r21_sleep"]==2*32768
a,b,d=before
r21_tick(2*32768)
assert r21_counts()==(a+1,b+1,d+1) and read("direct_now") and data["r21_sleep"]==24*32768
r21_new()
r21_post()
assert call("apply_ble",2)==0
before=r21_counts()
r21_run()
assert r21_counts()==before

for scenario in ("connected","lost","different","id","switch","busy","limited"):
    before=r21_new()
    if scenario=="connected":data["connected"]=1
    if scenario=="lost":data["bond"]=None
    if scenario=="different":cpu.mem_write(symbols["profiles"]+81,bytes(7))
    if scenario=="id":cpu.mem_write(symbols["profiles"]+66,oldtag+peer)
    if scenario=="switch":r21_set("switching",1)
    if scenario=="busy":r21_set("confirming",1)
    if scenario=="limited":r21_set("pilot_limited",1)
    r21_tick(5*32768)
    assert before==r21_counts(),scenario
    data.update(connected=0,bond=peer)
    cpu.mem_write(symbols["profiles"]+66,newtag+peer)
    for flag in ("switching","confirming","pilot_limited"):r21_set(flag,0)

# The controller can establish a link during general advertising. A stale
# timer must never stop it. The route and peer checks also apply in reverse.
for scenario in ("connected","changed","busy","switching","limited"):
    r21_new()
    r21_tick(5*32768)
    before=r21_counts()
    if scenario=="connected":data["connected"]=1
    if scenario=="changed":cpu.mem_write(symbols["profiles"]+66,oldtag+peer)
    if scenario=="busy":r21_set("confirming",1)
    if scenario=="switching":r21_set("switching",1)
    if scenario=="limited":r21_set("pilot_limited",1)
    r21_tick(2*32768)
    assert before==r21_counts() and not read("direct_now"),scenario
    data["connected"]=0
    cpu.mem_write(symbols["profiles"]+66,newtag+peer)
    for flag in ("switching","confirming","pilot_limited"):r21_set(flag,0)

# A direct-start error can leave a bound fallback on air. Retry it after
# one half-second and consume the same transition's budget on each failure.
a,b,d=r21_new()
r21_tick(5*32768)
data["dir_error"]=-12
r21_tick(2*32768)
assert r21_counts()==(a+2,b+3,d+1) and not read("direct_now") and data["r21_sleep"]==16384
r21_tick(16384)
assert r21_counts()==(a+3,b+4,d+2) and read("direct_now") and data["r21_sleep"]==24*32768
assert not read("adv_err") and not read("pilot_limited")

# A successful stop must not be repeated after a transient start failure.
a,b,d=r21_new()
data["stop_error"]=-5
r21_tick(5*32768)
assert r21_counts()==(a+1,b,d) and read("direct_now") and data["r21_sleep"]==16384
data.update(stop_error=0,start_error=-12)
r21_tick(16384)
assert r21_counts()==(a+2,b+1,d) and not read("direct_now") and read("adv_err")==0xfffffff4
r21_tick(16384)
assert r21_counts()==(a+2,b+2,d) and not read("adv_err") and not read("pilot_limited")
r21_tick(2*32768)
assert r21_counts()==(a+3,b+3,d+1) and read("direct_now")
# A disconnect callback may run before the controller recycles a connection.
# Neither start succeeds, then the existing slot recovers without another stop.
cpu.mem_write(symbols["advertising_status"],b"\0")
data.update(dir_error=-12,start_error=-12)
assert call("update_advertising")==0xfffffff4 and data["r21_sleep"]==16384
a,b,d=r21_counts()
r21_tick(16384)
assert r21_counts()==(a,b+1,d) and not read("adv_err") and not read("direct_now")
r21_tick(2*32768)
assert r21_counts()==(a+1,b+2,d+1) and read("direct_now")
a,b,d=r21_new()
data["stop_error"]=-5
for n in (5*32768,16384,16384):r21_tick(n)
assert r21_counts()==(a+3,b,d) and read("direct_now")
call("r21_alarm",0)
assert not read("r21_pending")
data["stop_error"]=0
assert call("apply_ble",4)==0 and not read("direct_now")

def adv22_poll(ticks=0):
    data["ticks21"]=(data["ticks21"]+ticks)&0xffffffff
    call("ec34_adv22_poll")

# A USB-ready keyboard can cold-start into a known Bolt profile before
# the controller frees a connection. Keep the intended route, even if
# both initial attempts and the two half-second retries return ENOMEM.
assert call("apply_ble",2)==0
data.update(dir_error=-12,start_error=-12)
assert call("apply_ble",4)==0 and read("current_mode")==4 and read("route")==2
assert read("adv22_err")==0xfffffff4 and not read("pilot_limited")
for _ in range(2):
    data["start_error"]=-12
    r21_tick(16384)
assert not read("direct_now") and not read("r21_pending")
a,b,d=r21_counts()
base22=read("adv22_attempts")
data.update(ticks21=0xffffc000)
adv22_poll()
# Retain a full grace period across wrap, then back off without any
# redundant stops. Simulate a receiver coming online much later.
for i,seconds in enumerate((1,2,4,8,16,32,32)):
    adv22_poll(seconds*32768-1)
    assert r21_counts()==(a,b+2*i,d+i)
    data.update(dir_error=-12,start_error=-12)
    adv22_poll(1)
    assert r21_counts()==(a,b+2*i+2,d+i+1)
    assert read("adv22_attempts")==base22+i+1 and read("adv22_err")==0xfffffff4
adv22_poll(32*32768)
assert r21_counts()==(a,b+15,d+8) and read("direct_now") and not read("adv22_err")
before=r21_counts()
for _ in range(6):adv22_poll(90*32768)
assert before==r21_counts() and not read("pilot_limited")

# Directed failures can leave a bound general advertiser. A failed stop
# must not issue a new start. Leave an existing directed advertiser alone.
r21_new()
adv22_poll(5*32768)  # no timer callback: watchdog must catch up
assert not read("direct_now")
for n in (2*32768,16384,16384):
    data.update(dir_error=-12)
    r21_tick(n)
assert not read("direct_now")
a,b,d=r21_counts()
adv22_poll()
data["stop_error"]=-5
adv22_poll(32768)
assert r21_counts()==(a+1,b,d) and read("adv22_err")==0xfffffffb
data.update(stop_error=0,dir_error=-12)
adv22_poll(2*32768)
assert r21_counts()==(a+2,b+2,d+1) and not read("direct_now")
adv22_poll(4*32768)
assert r21_counts()==(a+3,b+3,d+2) and read("direct_now") and not read("adv_err")

# A real disconnect work item is asynchronous. Exercise its selector
# handoff, coalescing and stale delivery with the actual linked functions.
def adv22_disconnect():
    data.update(connected=1,level=4)
    call("connected",CONN,0)
    data["connected"]=0
    call("disconnected",CONN,8)
    before=r21_counts()
    call("update_advertising_callback",0)
    call("update_advertising_callback",0)
    assert read("adv22_event") and read("r21_pending") and r21_counts()==before
    return before
a,b,d=adv22_disconnect()
r21_run()
assert r21_counts()==(a,b+1,d+1) and read("direct_now") and not read("adv22_event")
call("update_advertising_callback",0)
assert not read("r21_pending") and r21_counts()==(a,b+1,d+1)
adv22_disconnect()
assert call("apply_ble",2)==0
before=r21_counts()
r21_run()
adv22_poll(32*32768)
assert r21_counts()==before and not read("adv22_event")

# Even a lost work item must not require another physical Fn+2. No
# recovery may run during authentication, on another route, or without
# the selected identity's own bond. A live link cancels the pending retry.
r21_new()
data["connected"]=1
call("connected",CONN,0)
data["connected"]=0
call("disconnected",CONN,8)
before=r21_counts()
adv22_poll()
for guard in ("confirming","waiting","pilot_limited","switching","route","p18_ready","connected","unbound"):
    if guard=="unbound":data.update(bond=None)
    elif guard=="connected":data["connected"]=1
    else:r21_set(guard,0 if guard=="p18_ready" else 1)
    adv22_poll(2*32768)
    assert r21_counts()==before,guard
    if guard in ("confirming","waiting","pilot_limited","switching"):r21_set(guard,0)
    r21_set("route",2)
    ready18(1)
    data.update(connected=0,bond=peer)
adv22_poll()
assert r21_counts()==(before[0],before[1]+1,before[2]+1) and read("direct_now")
before=adv22_disconnect()
data["connected"]=1
call("connected",CONN,0)
r21_run()
adv22_poll(2*32768)
assert r21_counts()==before and not read("adv22_event")
data["connected"]=0
assert not read("pilot_limited") and not read("adv22_err")
print("PASS Bolt V22 ARM: deferred boot, 1-32 s capped retries, wrap, held direct, missed alarms, disconnect handoff, late link and slot guards")
assert call("apply_ble",2)==0
cpu.mem_write(symbols["profiles"]+66,oldtag+peer)
r21_set("ready",0)
data["ticks21"]=0
print("PASS linked Bolt reconnect: 5s D/2s G/24s D/2s G/hold D, 8s and 90s offline, Fn+2 return, wrap, stale alarms, guards and bounded retries")
''')


