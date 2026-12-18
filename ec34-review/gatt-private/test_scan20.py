"""Compile the actual EC34 scheduler and threshold loop with a fake clock/ADC."""
from pathlib import Path
import os, subprocess, tempfile

root = Path(__file__).resolve().parents[2]
four = root / "receiver-dev/four"
files = [(four / name / "config/tako_drivers/kscan/kscan_gpio_ec.c").read_text("utf8")
         for name in ("ble", "uni")]
# package.examine checks exact insertion points. Require identical remaining
# code even when running this test separately from a full release build.
assert "".join(line for line in files[0].splitlines(keepends=True)
               if "scan22" not in line and line != "#include <zephyr/sys/atomic.h>\n") == files[1]
driver = files[0]
def block(a, b):
    assert driver.count(a) == driver.count(b) == 1
    return driver[driver.index(a):driver.index(b)]

source = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define __ASSERT(x,...) assert(x)
#define IS_ENABLED(x) (1)
#define MAX(a,b) ((a)>(b)?(a):(b))
#define K_TICKS(x) (x)
static uint64_t ticks_per_sec=1000;
#define k_ms_to_ticks_ceil64(x) (((uint64_t)(x)*ticks_per_sec+999)/1000)
#define k_ticks_to_ms_floor64(x) ((uint64_t)(x)*1000/ticks_per_sec)
typedef int32_t atomic_t;
#define atomic_inc(v) (*(v))++
#define atomic_get(v) (*(v))
#define atomic_set(v,n) (*(v)=(n))
enum zmk_activity_state { ZMK_ACTIVITY_ACTIVE, ZMK_ACTIVITY_IDLE, ZMK_ACTIVITY_SLEEP };
struct k_spinlock { int locked; };
typedef int k_spinlock_key_t;
static int k_spin_lock(struct k_spinlock *l) { assert(!l->locked); return ++l->locked; }
static void k_spin_unlock(struct k_spinlock *l, int k) { assert(l->locked && k==1); l->locked=0; }
static int64_t now, next_tick, period;
static bool usb;
static int64_t k_uptime_ticks(void) { return now; }
static bool zmk_usb_is_hid_ready(void) { return usb; }
static void k_timer_start(int *timer,int64_t delay,int64_t p){
    assert(delay>0 && delay<=p);
    ++*timer; period=p; next_tick=now+delay;
}
static void k_timer_stop(int *timer){ *timer=0; period=next_tick=0; }
struct kscan_ec_config { int rows,cols,poll_period_ms,idle_poll_period_ms,sleep_poll_period_ms; };
static const struct kscan_ec_config cfg={6,7,10,30,3000};
struct device {const struct kscan_ec_config *config;};
static const struct device dev={&cfg};
""" + block("#define KSCAN_EC_BASELINE_EMA_SHIFT", "struct kscan_ec_data {") + r"""
struct kscan_ec_data {
    struct ec34_scan_clock clock;
    const struct device *dev;
    int work_timer;
    bool matrix_state[42];
    uint16_t idle_baseline[42];
    uint8_t press_count[42],release_count[42];
    void (*callback)(const struct device*,int,int,bool);
};
#include "scan20.h"
#include "scan22.h"
""" + block("static int state_index_rc", "static int kscan_ec_configure") + r"""
static int presses, releases, slot;
static struct kscan_ec_data sensor;
static void event(const struct device *d,int r,int c,bool down) {
    assert(d==&dev && r*7+c==slot);
    if(down) ++presses; else ++releases;
}
static void sample(int raw){
    struct kscan_ec_data *data=&sensor;
    const struct kscan_ec_config *config=&cfg;
    int16_t matrix_read[42];
    for(int i=0;i<42;i++) matrix_read[i]=300;
    matrix_read[slot]=raw;
    int64_t started=next_tick;
    next_tick+=period;
    scan22_begin(data,started);
    now=started+5;
""" + block("  /* Handle matrix reads */", "  ec34_scan_finish(data, started);") + r"""
    ec34_scan_finish(data,started);
}
static void reset(void) {
    memset(&sensor,0,sizeof sensor);
    sensor.dev=&dev; sensor.callback=event;
    now=0; usb=false; presses=releases=0;
    ec34_scan_enable(&sensor,true);
    sample(300);
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_IDLE);
    assert(period==30);
}
static void diagnostics(void) {
    /* Test real 32768 Hz rounding and low-word wrap. Baseline can be
       exactly zero. USB plugged at boot must not count as a transition. */
    ticks_per_sec=32768;
    scan22_usb_changes=scan22_peak_ms=scan22_gaps=0;
    memset(&sensor,0,sizeof sensor);
    sensor.dev=&dev;
    usb=true;
    ec34_scan_enable(&sensor,true);
    scan22_begin(&sensor,0);
    assert(!scan22_peak_ms && !scan22_usb_changes && !scan22_gaps);
    scan22_begin(&sensor,328);
    assert(scan22_peak_ms==10);
    usb=false;
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_IDLE);
    int64_t idle=period;
    assert(idle==984);
    for (int i=1;i<=20;i++) scan22_begin(&sensor,328+idle*i);
    assert(scan22_peak_ms==30 && scan22_usb_changes==1 && !scan22_gaps);
    ec34_scan_enable(&sensor,false);
    scan22_pause(&sensor);
    usb=true;
    /* A final queued worker after stopping cannot poison the next baseline. */
    scan22_begin(&sensor,100000);
    ec34_scan_enable(&sensor,true);
    int64_t t=(int64_t)UINT32_MAX-15;
    scan22_begin(&sensor,t);
    scan22_begin(&sensor,t+=984);
    assert(scan22_peak_ms==30 && scan22_usb_changes==1 && !scan22_gaps);
    scan22_begin(&sensor,t+=2621);
    assert(scan22_peak_ms==79 && !scan22_gaps);
    scan22_begin(&sensor,t+=2622);
    assert(scan22_peak_ms==80 && scan22_gaps==1);
    usb=false;
    scan22_begin(&sensor,t+=65536);
    assert(scan22_peak_ms==2000 && scan22_usb_changes==2 && scan22_gaps==2);
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_SLEEP);
    scan22_pause(&sensor);
    usb=true;
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_ACTIVE);
    scan22_begin(&sensor,t+=327680);
    assert(scan22_peak_ms==2000 && scan22_usb_changes==2 && scan22_gaps==2);
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_SLEEP);
    scan22_pause(&sensor);
    scan22_begin(&sensor,t+=98304);
    scan22_begin(&sensor,t+=98304);
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_ACTIVE);
    scan22_begin(&sensor,t+=98304);
    usb=false;
    scan22_begin(&sensor,t+=328);
    assert(scan22_peak_ms==2000 && scan22_usb_changes==3 && scan22_gaps==2);
    assert(period==328 && !sensor.clock.lock.locked);
}
int main(void){
    for(slot=0;slot<42;slot++){
        reset();
        int64_t first=next_tick;
        sample(1000);
        assert(period==10 && next_tick==first+10 && !presses);
        sample(1000);
        assert(next_tick==first+20 && !presses);
        sample(1000);
        assert(presses==1 && releases==0);
        ec34_scan_activity(&sensor,ZMK_ACTIVITY_ACTIVE);
        assert(period==10);
        sample(1000);
        ec34_scan_activity(&sensor,ZMK_ACTIVITY_IDLE);
        sample(300);
        assert(period==10 && !releases);
        sample(300);
        assert(presses==1 && releases==1);
        reset();
        sample(1000);sample(300);
        assert(!presses && period==30);
        sample(1000);sample(1000);sample(300);
        assert(!presses && period==30);
    }
    slot=0;reset();
    usb=true;sample(300);assert(period==10);
    int starts=sensor.work_timer;
    sample(300);sample(300);assert(sensor.work_timer==starts);
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_IDLE);
    assert(period==10);
    usb=false;sample(300);assert(period==30);
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_SLEEP);
    usb=true;sample(1000);assert(period==3000);
    ec34_scan_enable(&sensor,false);
    ec34_scan_finish(&sensor,now-4);
    ec34_scan_activity(&sensor,ZMK_ACTIVITY_ACTIVE);
    assert(!sensor.work_timer && !period);
    ec34_scan_enable(&sensor,true);
    assert(period==10);
    reset();
    now=1000;
    sensor.press_count[0]=1;
    ec34_scan_finish(&sensor,now-12);
    assert(period==10 && next_tick==now+10);
    assert(!scan22_gaps);
    diagnostics();
    return 0;
}
"""
tools = root / "receiver-dev/tools"
env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(tools/"zig-cache"),
           ZIG_LOCAL_CACHE_DIR=str(tools/"zig-local"))
cc = tools / "hostcc/ziglang/zig.exe"
with tempfile.TemporaryDirectory() as t:
    path = Path(t) / "scan.c"
    path.write_text(source, "utf8")
    out = path.with_suffix(".exe")
    subprocess.run([str(cc),"cc","-std=c11","-Wall","-Werror","-I",str(four/"common"),
                    "-I",str(four/"ble/config/tako_drivers/kscan"),
                    str(path),"-o",str(out)],env=env,check=True,timeout=180)
    subprocess.run([str(out)],check=True,timeout=15)
print("PASS EC34 scan: 42 positions, 3/2 edges, candidate timing, noise, idle, USB, suspend, stop, overrun")
print("PASS EC34 V22: USB changes, 10/30 ms scans, 80 ms cutoff, 2 s stalls, pause/resume, 32768 Hz wrap")
