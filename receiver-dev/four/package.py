"""Build, parse and execute the selector from the actual single EC34 UF2."""
from pathlib import Path
import hashlib, json, re, struct, subprocess, sys, zlib, zipfile
ROOT=Path(__file__).resolve().parent
OUT=ROOT/"EC34-4in1"
sys.path.insert(0,str(ROOT/"selector"))
from merge import BASE, BLE, UNI, META, END, merge
from test_selector import exercise, record
SHA=lambda raw:hashlib.sha256(raw).hexdigest()
FAMILY=0xada52840
if not __debug__: raise RuntimeError("Do not disable assertions")

def examine(kind):
    ble=kind=="ble"
    base=BLE if ble else UNI
    upper=UNI if ble else END
    home=ROOT/kind
    fw=home/"build/zephyr"
    conf=set((fw/".config").read_text("utf8").splitlines())
    for flag in ("ZMK_USB","ZMK_KSCAN","USB_CDC_ACM","SHELL_BACKEND_SERIAL","SETTINGS","SETTINGS_NVS",
                 "NVS","REBOOT","ARM_MPU","USE_DT_CODE_PARTITION","RETENTION_BOOT_MODE",
                 "ZMK_BOOTMODE_TO_MAGIC_VALUE_MAPPER"):
        assert "CONFIG_"+flag+"=y" in conf,flag
    for flag in ("TAKO_REGOUT0_3V","ZMK_BLE_CLEAR_BONDS_ON_START","ZMK_SETTINGS_RESET_ON_START",
                 "BT_KEYS_OVERWRITE_OLDEST","ZMK_USB_BOOT","LOG","CONSOLE","BT_SMP_SC_ONLY","SHELL_CMDS"):
        assert "CONFIG_"+flag+"=y" not in conf,flag
    assert ("CONFIG_BT=y" in conf)==ble
    assert ("CONFIG_ZMK_BLE=y" in conf)==ble
    assert ("CONFIG_ESB=y" in conf)!=ble
    assert {"CONFIG_SENSOR=y","CONFIG_ZMK_BATTERY_VOLTAGE_DIVIDER=y"} <= conf
    assert ("CONFIG_ZMK_BATTERY_REPORTING=y" in conf)==ble
    if ble:
        assert "CONFIG_ZMK_BATTERY_REPORTING_FETCH_MODE_STATE_OF_CHARGE=y" in conf
        assert "CONFIG_BT_BAS=y" in conf
    choices=(["BT_SMP_SC_PAIR_ONLY=y","BT_SMP_ENFORCE_MITM=y","BT_SMP_APP_PAIRING_ACCEPT=y",
              "BT_SETTINGS=y","ZMK_BLE_PASSKEY_ENTRY=y","BT_PASSKEY_KEYPRESS=y","BT_MAX_PAIRED=5",
              "BT_DIS_PNP_VID_SRC=2", "BT_DEVICE_APPEARANCE=961", "ZMK_HID_KEYBOARD_REPORT_SIZE=6"]
             if ble else ["CSPRNG_ENABLED=y","ESB_MAX_PAYLOAD_LENGTH=32","ESB_SYS_TIMER_INSTANCE=2"])
    for assignment in choices+["USB_DEVICE_VID=0x1D50","USB_DEVICE_PID=0x615E",'USB_DEVICE_PRODUCT="EC34"',
        "ZMK_BOOTMODE_BOOTLOADER_MAGIC_VALUE=0x57","SETTINGS_NVS_SECTOR_COUNT=8",
        f"FLASH_LOAD_OFFSET={base:#x}",f"FLASH_LOAD_SIZE={upper-base:#x}"]:
        assert "CONFIG_"+assignment in conf,assignment
    dts=(fw/"zephyr.dts").read_text("utf8")
    assert 'zmk,battery = &vbatt;' in dts
    assert re.search(r'vbatt: vbatt\s*\{[^}]*io-channels = < &adc 0x5 >;',dts)
    assert re.search(r'channel@5\s*\{[^}]*zephyr,input-positive = < 0x6 >;',dts)
    assert re.search(r'channel@1\s*\{[^}]*zephyr,input-positive = < 0x5 >;',dts)
    assert f"zephyr,code-partition = &ec34_{kind};" in dts
    for name,start,size in (("sd_partition",0,BASE),("code_partition",BASE,BLE-BASE),("ec34_ble",BLE,UNI-BLE),
                            ("ec34_uni",UNI,END-UNI),("ec34_choice",END,8192),
                            ("storage_partition",0xec000,0x8000),("boot_partition",0xf4000,0xc000)):
        assert re.search(rf"{name}: partition@{start:x}\s*\{{\s*reg = < 0x{start:x} 0x{size:x} >;",dts),name
    assert "zephyr,shell-uart = &ec34_" in dts
    fn=re.search(r'FN_layer\s*\{\s*bindings = < (.*?) >;',dts).group(1)
    bindings=[s.strip() for s in fn.split("&")[1:]]
    assert len(bindings)==34
    # 0..9 on the physical keypad, independent of current transport.
    # The boot chord uses position events. Neither secondary key may
    # emit a report on the Fn layer or invoke a one-key bootloader.
    expected=["trans"] * 34
    for index,command in {
        17:"ec_mode 0x14", 18:"ec_mode 0x8", 19:"none" if ble else "ecu 0x1",
        21:"ec_mode 0x1", 22:"ec_mode 0x2", 23:"ec_mode 0x3",
        24:"kp 0xc00e9", 25:"ec_mode 0x6", 26:"ec_mode 0x4", 27:"ec_mode 0x0",
        28:"none", 29:"kp 0xc00e2", 30:"kp 0xc00ea", 31:"kp 0xc00e9",
        32:"ec_mode 0x13", 33:"none",
    }.items():
        expected[index]=command
    for index,(actual,want) in enumerate(zip(bindings,expected)):
        assert actual==want,(kind,index,actual,want)
    original=ROOT.parents[1]/"ec34-review/v2-source/config"
    scanner="tako_drivers/kscan/kscan_gpio_ec.c"
    # The BLE driver differs only by passive V22 diagnostics. Require identical
    # physical matrix, ADC readout, timing code and exact V19 decisions.
    matrix="boards/shields/tako/tako.dtsi"
    assert (home/"config"/matrix).read_bytes()==(original/matrix).read_bytes()
    driver=(home/"config"/scanner).read_bytes()
    other=(ROOT/("uni" if ble else "ble")/"config"/scanner).read_bytes()
    measured,plain=(driver,other) if ble else (other,driver)
    for anchor,hook in (
        (b"    enum zmk_activity_state state;\n",
         b"    bool scan22_valid, scan22_usb;\n    uint64_t scan22_last;\n"),
        (b'#include "../../../../common/scan20.h"\n',
         b'#include <zephyr/sys/atomic.h>\n#include "scan22.h"\n'),
        (b"  ec34_scan_enable(data, false);\n", b"  scan22_pause(data);\n"),
        (b"  const int64_t started = k_uptime_ticks();\n", b"  scan22_begin(data, started);\n"),
        (b"  ec34_scan_activity(data, ev->state);\n",
         b"  if (ev->state == ZMK_ACTIVITY_SLEEP) scan22_pause(data);\n"),
    ):
        assert plain.count(anchor)==1
        plain=plain.replace(anchor,anchor+hook)
    assert measured==plain
    stock=(original/scanner).read_text("utf8")
    current=driver.decode("utf8")
    for first,last in (("#define WAIT_DISCHARGE", "// clang-format on"),
                       ("static int state_index_rc", "static int kscan_ec_configure"),
                       ("  /* Power on */", "  ec34_scan_finish(data, started);")):
        previous_end="\n}\n\nstatic int kscan_ec_init" if first.startswith("  /*") else last
        old=stock[stock.index(first):stock.index(previous_end)]
        new=current[current.index(first):current.index(last)]
        assert old.rstrip()==new.rstrip(), (kind,first)
    assert "ec34_scan_activity(data, ev->state)" in current
    def layer(d):
        return (d/"boards/shields/tako/tako.keymap").read_text("utf8").split("default_layer {")[1].split("FN_layer {")[0].split()
    assert layer(home/"config")==layer(original)
    assert all("KP_N"+str(n) in layer(original) for n in range(10)) and "KP_ENTER" in layer(original)
    link=(fw/"zmk.map").read_text("utf8",errors="replace")
    bin=(fw/"zmk.bin").read_bytes()
    assert len(bin)+base<=upper and b'EC34F/1' in bin and b"%6d\0" not in bin
    # This release deliberately keeps the USB/BLE/Bolt application byte-identical.
    assert (b"EC34V/1 rev=222" if ble else b"EC34V/1 rev=224") in bin and b"ec34battery" in bin
    for marker in (b"EC34Q/1 rev=224", b"EC34Q/2 extra=%u saved=%u scan=%u quick=%u neutral_fail=%u"):
        assert (marker in bin) == (not ble), marker
    for symbol in ("ec34_choice_save","_k_thread_data_ec34_selector_thread",
                   "shell_cmd_ec34_","kscan_gpio_ec.c.obj"):
        assert symbol in link,symbol
    if ble:
        assert b"fd72_adv=" in bin and b"route4=" in bin and b"EC34U/1" not in bin
        assert b"EC34B/2 adv_err=" in bin and b"save_err=" in bin
        assert bytes.fromhex("6d0400201f01008000100000030072fd") in bin
        for symbol in ("bt_conn_auth_cb_overlay","ec34_consume_pairing_key","ec34_hid_subscribed",
                       "ec34_refresh_endpoint","ec34_output_override"):
            assert symbol in link,symbol
    else:
        assert b"EC34U/1" in bin and b"ec34u/slot" in bin and b"fd72_adv=" not in bin
        for idx,name in [(1,"esb_radio_direct_irq_handler"),(10,"nrfx_timer_2_irq_handler"),(20,"esb_evt_direct_irq_handler")]:
            addr=int(re.search(r'^\s*(0x[0-9a-f]+)\s+'+name+'$',link,re.M).group(1),16)|1
            assert struct.unpack_from("<I",bin,4*(16+idx))[0]==addr
        for symbol in ("unifying_encrypted_keystroke","unifying_pair","unifying_connect",
                       "__wrap_zmk_endpoint_send_report","ec34_uni_pause"):
            assert symbol in link,symbol
    return bin,dict(offset=hex(base),size=len(bin),sha256=SHA(bin),scanner_sha256=SHA(driver),
                    scheduler_sha256=SHA((ROOT/"common/scan20.h").read_bytes()))

def encode(data):
    pages=(len(data)+255)//256
    assert BASE+256*pages<=0xad000,"Conservative Adafruit app size exceeded"
    out=bytearray()
    for i in range(pages):
        b=bytearray(512)
        struct.pack_into("<8I",b,0,0x0a324655,0x9e5d5157,0x2000,BASE+256*i,256,i,pages,FAMILY)
        b[32:288]=data[256*i:256*i+256].ljust(256,b'\xff')
        struct.pack_into("<I",b,508,0x0ab16f30)
        out+=b
    return bytes(out)

def parse(uf2):
    assert uf2 and not len(uf2)%512
    app=bytearray()
    for i in range(len(uf2)//512):
        b=uf2[i*512:i*512+512]
        assert struct.unpack_from("<8I",b)==(0x0a324655,0x9e5d5157,0x2000,BASE+len(app),256,i,len(uf2)//512,FAMILY)
        assert struct.unpack_from("<I",b,508)[0]==0x0ab16f30
        assert BASE+len(app)+256<=0xad000
        app.extend(b[32:288])
    assert struct.unpack_from("<I",app,0x200)[0]!=0x87eeb07c
    for i,(base,end) in enumerate(((BLE,UNI),(UNI,END))):
        length,crc=struct.unpack_from("<II",app,META+i*8)
        assert 0x102<=length<=end-base and base+length<=BASE+len(app)
        assert zlib.crc32(app[base-BASE:base-BASE+length])==crc
    return bytes(app)

def simulate(tests):
    results=[]
    for script in tests:
        cmd=[sys.executable,"-B",*script.split()]
        result=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,encoding="utf8",errors="replace",timeout=180)
        if result.returncode:
            print(result.stdout,result.stderr)
            result.check_returncode()
        print("PASS",script,flush=True)
        results.append("### "+script+"\n"+result.stdout.rstrip())
    return "\n\n".join(results)+"\n"

def release():
    b,bi=examine("ble")
    u,ui=examine("uni")
    data=merge(b,u)
    uf2=encode(data)
    app=parse(uf2)
    assert app[:len(data)]==data
    assert app[BLE-BASE:BLE-BASE+len(b)]==b and app[UNI-BASE:UNI-BASE+len(u)]==u
    print("PASS merged image",len(uf2),"bytes",len(uf2)//512,"UF2 blocks",flush=True)
    for mode in (0,1,2,3,4,6,8):
        exercise(app,UNI if mode==6 else BLE,[(16,record(12,mode))])
    exercise(app,BLE)
    for mode,pos,other in ((0,BLE,UNI),(6,UNI,BLE)):
        corrupt=bytearray(uf2)
        corrupt[512*((pos-BASE)//256)+32+80]^=1
        try:
            parse(corrupt)
        except AssertionError:
            pass
        else:
            raise ValueError("corrupt payload accepted")
        damaged=bytearray(app)
        damaged[pos-BASE+80]^=1
        exercise(damaged,other,[(0,record(5,mode))])
    print("PASS actual UF2 boot: empty, 0/1/2/3/4/6/8, both CRC fallbacks",flush=True)
    tests=["selector/test_selector.py","ble/test_arm.py","ble/test_gatt_services.py","uni/test_arm.py","uni/test_hfclk.py","test_journal.py",
           "test_journal.py uni/build/zephyr/zmk.elf","test_switch.py",
           "../unifying/tests/library/run.py","../unifying/tests/storage/run.py"]
    log=simulate(tests)
    OUT.mkdir(exist_ok=True)
    report=dict(file="EC34-4in1.uf2",sha256=SHA(uf2),bytes=len(uf2),blocks=len(uf2)//512,
                flash_start=hex(BASE),flash_end_exclusive=hex(BASE+len(app)),family=hex(FAMILY),
                mode_journal="[0xe8000,0xea000)",zmk_storage="[0xec000,0xf4000)",ble=bi,unifying=ui,
                boot_selector_simulated=True,keyboard_hardware_tested=False,wireless_pairing_verified=False)
    (ROOT/"tests.log").write_text("Selector in UF2 checked with empty journal, modes 0/1/2/3/4/6/8 and both CRC fallbacks.\n"+log,"utf8")
    (OUT/report["file"]).write_bytes(uf2)
    (OUT/"checks.json").write_text(json.dumps(report,indent=2)+"\n","utf8")
    for f in ("read-status.ps1","check-dongles.ps1"):
        (OUT/f).write_bytes((ROOT/f).read_bytes())
    assert parse((OUT/report["file"]).read_bytes())==app
    print("PASS",OUT/report["file"],report["sha256"],flush=True)
    for name in ("README.md","EC34.html","EC34-Fn-V22.4-A4.pdf"):
        (OUT/name).write_bytes((ROOT.parents[1]/"firmware"/name).read_bytes())
    package_zip()

def package_zip():
    paths=[OUT/f for f in ("EC34-4in1.uf2","read-status.ps1","check-dongles.ps1","checks.json","README.md","EC34.html","EC34-Fn-V22.4-A4.pdf")]
    assert SHA((OUT/"EC34-4in1.uf2").read_bytes()) == json.loads((OUT/"checks.json").read_text("utf8"))["sha256"]
    for file,name in ((ROOT.parent/"nordic-esb/LICENSE","Nordic.txt"),
                      (ROOT.parent/"unifying/deps/unifying/LICENSE","Unifying-GPLv3.txt")):
        p=OUT/"licenses"/name
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(file.read_bytes())
        paths.append(p)
    for doc in sorted((ROOT.parents[1]/"firmware/licenses").glob("*.txt")):
        p=OUT/"licenses"/doc.name
        if p not in paths:
            p.write_bytes(doc.read_bytes())
            paths.append(p)
    archive=ROOT/"EC34-4in1.zip"
    with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as z:
        for f in paths:
            # Use the same timestamp and host metadata on every release build.
            info = zipfile.ZipInfo(f.relative_to(ROOT).as_posix(), (2026, 12, 18, 0, 0, 0))
            info.create_system = 0
            z.writestr(info, f.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None and sum(s.endswith(".uf2") for s in z.namelist())==1
        for f in paths: assert z.read(f.relative_to(ROOT).as_posix())==f.read_bytes()
    print("PASS verified ZIP",archive,flush=True)

if __name__=="__main__":
    release()
