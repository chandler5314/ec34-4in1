/* Fn + keypad decimal for 3 seconds, ordinary BT only. No timer can
 * delete a record. On first release we check the entire Fn session,
 * so adding Enter invalidates the gesture even if the boot attempt fails.
 * The independent UF2 chord still has its full two seconds. */
#if defined(CONFIG_ZMK_BLE)
extern bool ec34_ble_can_forget(uint32_t mode);
extern int ec34_ble_forget_selected(uint32_t mode);
#define FORGET19_TAG 0x34190000u
#define FORGET19_DEL BIT64(33)
#define FORGET19_FN BIT64(1)
static bool forget19_clean;
static uint32_t forget19_mode, forget19_since;
static bool forget19_allowed(uint32_t mode) {
    return mode>=1 && mode<=3 && atomic_get(&ready) && !atomic_get(&switching) &&
           atomic_get(&current_mode)==mode && atomic_get(&route)==2;
}
static __attribute__((noinline)) void forget19_event(uint64_t before,uint32_t pos,
                                                    bool down,uint32_t now) {
    if (down && pos==1) {
        forget19_clean=!before;
        forget19_mode=0;
        return;
    }
    if (!forget19_clean) return;
    if (down && pos==33 && before==FORGET19_FN) {
        uint32_t mode=(uint32_t)atomic_get(&current_mode);
        if (forget19_allowed(mode) && ec34_ble_can_forget(mode)) {
            forget19_mode=mode;
            forget19_since=now;
            return;
        }
    }
    /* Consume this session even on an early release or an extra key. */
    forget19_clean=false;
    uint32_t mode=forget19_mode;
    forget19_mode=0;
    if (down || (pos!=1 && pos!=33) || before!=(FORGET19_FN|FORGET19_DEL) ||
        (uint32_t)(now-forget19_since)<3000u || !forget19_allowed(mode)) return;
    if (!atomic_cas(&switching,0,1)) return;
    uint32_t msg=FORGET19_TAG|mode;
    if (k_msgq_put(&change_queue,&msg,K_NO_WAIT)) atomic_clear(&switching);
}

/* Selector worker only. Do not touch a bond until the USB fallback is
 * committed. Keep the original slot selected until its snapshot was
 * checked. Restart after the host operation to discard transient state. */
static __attribute__((noinline)) int forget19_run(uint32_t mode) {
    if (mode<1 || mode>3 || !atomic_get(&switching) || !atomic_get(&ready) ||
        atomic_get(&current_mode)!=mode || atomic_get(&route)!=2 ||
        zmk_ble_active_profile_index()!=mode-1 || ec34_pairing_busy() || !keys_up())
        return -EBUSY;
    atomic_set(&route,3);
    ec34_refresh_endpoint();
    k_sleep(K_MSEC(CONFIG_BT_SETTINGS_DELAYED_STORE_MS + 100));
    int rc=-EBUSY;
    if (atomic_get(&current_mode)==mode && zmk_ble_active_profile_index()==mode-1 &&
        !ec34_pairing_busy() && keys_up()) rc=ec34_choice_save(EC34_USB);
    if (rc) {
        atomic_set(&route,2);
        ec34_refresh_endpoint();
        return rc;
    }
    rc=ec34_ble_forget_selected(mode);
    atomic_set(&last_rc,rc);
    k_sleep(K_MSEC(CONFIG_BT_SETTINGS_DELAYED_STORE_MS + 100));
    sys_reboot(SYS_REBOOT_WARM);
    return rc;
}
#endif
