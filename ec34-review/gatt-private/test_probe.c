/* A mock-only unit test. No peripheral drivers, radio, GATT database or keys. */
#define EC34_TEST_PRE_ONLY
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#define BUILD_ASSERT(x) _Static_assert((x), #x)
#define ARRAY_SIZE(x) (sizeof(x)/sizeof((x)[0]))
#define IS_ENABLED(x) (x)
#define CONFIG_BT_MAX_CONN 5
#define CONFIG_BT_GATT_DYNAMIC_DB 0
#define PILOT_SLOT 3
#define BT_SECURITY_L1 1
#define ARG_UNUSED(x) (void)(x)
#define SHELL_CMD_REGISTER(a,b,c,d)
struct shell { int a; };
#define shell_print(sh,...) (void)(sh)
typedef uint32_t atomic_t;
#define atomic_get(p) (*(p))
#define atomic_set(p,v) (*(p)=(v))
#define atomic_clear(p) (*(p)=0U)
#define atomic_inc(p) ((*(p))++)
#define atomic_clear_bit(p,i) (*(p)&=~(1U<<(i)))
#define atomic_set_bit(p,i) (*(p)|=(1U<<(i)))
#define atomic_test_bit(p,i) (*(p)&(1U<<(i)))
struct bt_conn { unsigned idx, level; bool target; };
static volatile unsigned active_profile, route, slot_free;
static atomic_t pilot_limited, confirming, normal_peer;
static unsigned ec34_output_override(void){return route;}
static bool zmk_ble_profile_is_open(int index){return index == 3 && slot_free;}
static unsigned bt_conn_get_security(struct bt_conn *c){return c->level;}
static unsigned bt_conn_index(struct bt_conn *c){return c->idx;}
static bool pilot_target(struct bt_conn *c){return c->target;}
#include "audit.inc"

#define TEST(x) do { if (!(x)) return __LINE__; } while (0)

static void observe(struct bt_conn *c) {
    ec34_audit_method(c, 10, 0);
    ec34_audit_local(c, 27);
}

int run_audit(void) {
    struct bt_conn unknown={1,1,true}, ordinary={0,1,false};
    active_profile=3; route=2; slot_free=1;
    audit_opened(&unknown); /* not yet explicitly armed */
    pilot_limited=1;
    observe(&unknown);
    audit_opened(&ordinary);
    observe(&ordinary);
    TEST(!audit_ops[4] && !audit_services[3]);
    audit_opened(&unknown);
    observe(&unknown);
    TEST(audit_ops[4]==1 && audit_services[3]==1 && audit_last_h==27);
    observe(&ordinary);
    audit_closed(&unknown);
    observe(&unknown);
    audit_opened(&unknown);
    audit_disarm();
    observe(&unknown);
    audit_opened(&unknown);
    confirming=1; observe(&unknown); confirming=0;
    normal_peer=1; observe(&unknown); normal_peer=0;
    unknown.level=4; observe(&unknown); unknown.level=1;
    active_profile=0; observe(&unknown); active_profile=3;
    pilot_limited=0; observe(&unknown); pilot_limited=1;
    route=1; observe(&unknown); route=2;
    slot_free=0; observe(&unknown); slot_free=1;
    unknown.target=false; observe(&unknown); unknown.target=true;
    TEST(audit_ops[4]==1 && audit_services[3]==1);
    ec34_audit_method(&unknown,0xff,0);
    ec34_audit_method(&unknown,0x0a,0x80);
    ec34_audit_local(&unknown,0);
    ec34_audit_local(&unknown,56);
    TEST(audit_last_op==10 && audit_last_h==27 && !audit_errors);
    for(unsigned i=0;i<ARRAY_SIZE(audit_whitelist);i++) {
        ec34_audit_method(&unknown,audit_whitelist[i],0);
        TEST(audit_ops[i]==(i==4 ? 2U:1U));
        TEST(!audit_last_h);
    }
    for(unsigned i=1;i<=55;i++)ec34_audit_local(&unknown,i);
    TEST(audit_services[0]==8 && audit_services[1]==7 && audit_services[2]==5);
    TEST(audit_services[3]==8 && audit_services[4]==15 && audit_services[5]==13);
    TEST(audit_last_h==55 && audit_seen==63);
    TEST(audit_pnp==1 && audit_fd==1 && audit_open>0);
    ec34_audit_method(&unknown,0x10,0x0a);
    TEST(audit_endings==1 && !audit_errors);
    ec34_audit_method(&unknown,0x0a,0x0f);
    TEST(audit_errors==1 && audit_error==15 && audit_error_op==10);
    return 0;
}
