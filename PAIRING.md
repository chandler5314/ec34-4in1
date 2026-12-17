# EC34 接收器配对复核

> 本文记录到第五版。第六至十二版的六位码、L4 认证与接收器状态请看[后续实测](RESULTS.md)。

[试刷和排查步骤](firmware/README.md) · [本次编译的离线测试记录](receiver-dev/four/tests.log) · [固件哈希及验证范围](firmware/checks.json)

目标是用自己的键盘和接收器进行正常配对及输入。当前版本使用 EC34 名称，普通蓝牙保留原来的 1–3 槽，Bolt 用第四槽，优联另存一份记录。没有实现 Craft 身份、Options+ 管理或 Flow。Web Connect 的设备名称、完成配对、真正能输入和断电能重连需要分别验证。

## 其他项目做到了哪一步

EC34 的目标是实体按键通过正常配对连到原厂 USB 接收器。检查时请区分接收器发现键盘、用户完成认证、主机收到按下和松开，以及管理软件显示型号这四件事。

### 优联

| 公开项目 | 硬件与实测范围 | 对 EC34 的意义 |
| --- | --- | --- |
| [ZHLHZHU 的 nRF52840 实机记录](https://www.zhlhzhu.com/2026/06/06/diy-unifying-kvm/)及[发射端工程](https://github.com/ZHLHZHU/nrf52-unifying) | 作者把实体键盘接到树莓派，通过 nRF52840 片上无线电分别连到 PC 和 Mac 的优联接收器，记录了实际打字和切换。 | 无线端最接近本项目。EC34 用自己的静电容矩阵提供按键。作者的 Rust 实现参考了同一个 C 库，[协议子模块](https://github.com/ZHLHZHU/nrf52-unifying/blob/master/.gitmodules)本次未能公开读取。 |
| [GoBoard 旧版源码](https://github.com/BerndGottschlag/goboard/tree/59bb7e6475d9e5f007e6ed9bba5a2c76e7c1f737) | 作者报告用 [Feather nRF52840 发送加密按键](https://github.com/bilogic/logitech-unifying-device/issues/1#issuecomment-781971695)，测试过接收器固件 [RQR12.03_B0025 和 RQR12.10_B0032](https://github.com/bilogic/logitech-unifying-device/issues/1#issuecomment-789452610)。 | [当时只测试一个按键，未实现保存与重连](https://github.com/bilogic/logitech-unifying-device/issues/1#issuecomment-781976429)。作者指定的[可用版本基于旧 nRF5 SDK](https://github.com/BerndGottschlag/goboard/issues/1#issuecomment-864531397)，另有[复现失败记录](https://github.com/BerndGottschlag/goboard/issues/1#issuecomment-907617707)。EC34 需要单独验证 ZMK 下的断电重连。 |
| [decrazyo/unifying](https://github.com/decrazyo/unifying) | 可移植的设备端 C 库，EC34 已经使用。作者和用户分别记录过[断电重连问题](https://github.com/decrazyo/unifying/issues/2)以及[不同接收器版本的配对差异](https://github.com/decrazyo/unifying/issues/4)。 | 测试要记录接收器型号和已知固件版本。单个 v024 的失败报告不足以判定整个系列都不支持。 |
| [bilogic 的独立实验](https://github.com/bilogic/logitech-unifying-device/issues/1#issuecomment-781317045) | 有参与者发出识别为键盘的截图，随后[补充说明普通键仍无效](https://github.com/bilogic/logitech-unifying-device/issues/1#issuecomment-782108224)。 | 看到名称后还要测普通键、松开和重连。 |
| [Unifying87](https://github.com/Charlesip/Unifying87) | 自绘矩阵配原厂 K375s 主控。 | 需要更换硬件，无法直接应用于现有 EC34。 |

ZHLHZHU 的[迁移记录](https://github.com/ZHLHZHU/nrf52-unifying/blob/f2da1b22bf900b0e2c4b7848c0c716a4174dfe3e/docs/MIGRATION.md#L94-L126)指出，等待新按键时暂停保活可能造成下一次输入失败。EC34 的[连接线程](receiver-dev/four/uni/config/tako_drivers/receiver/receiver.c)已有定时保活。本次用编译后的 ARM 代码模拟 6 秒无输入，确认保活持续、之后的空报告可处理且没有重新配对。模拟没有测到无线延迟。请按[指南](firmware/README.md)用实体键复测。

上游另有一条关于 [HID++ 错误回复校验和](https://github.com/decrazyo/unifying/issues/5)的报告。本项目已有重新计算的处理，现增加[离线回归测试](receiver-dev/unifying/tests/library/test_client.c)。正确回复“不支持”并不代表已实现 Options 管理功能。

### Bolt

目前在 XORLink 以外的公开项目中，尚未核实第二个能让自制键盘正常配对原厂 Bolt 接收器并实际输入的完整实例。两个常见参考的方向都与 EC34 相反。

- [SpareDongle](https://github.com/valeronm/spare-dongle/blob/main/docs/bolt.md)开发自制接收器，报告实测对象为 MX Master 3S 鼠标，明确标记 Bolt 键盘未测试。
- [kolezka 的接收器研究](https://github.com/kolezka/logi-bolt-receiver/blob/main/docs/mx-keys-mini-hardware.md)用 ESP32-S3 与原厂 MX Keys Mini 建立经过认证的蓝牙连接、读取 HID 报告描述符。其记录尚未确认完整 USB 按键输出。

[MX Keys S 的公开蓝牙记录](https://www.reddit.com/r/linuxmint/comments/1oguplj/unable_to_pair_logitech_mx_keys_s_keyboard_in/)同时有 FD72 服务标识和单独的服务数据。[BlueZ 文档](https://bluez.readthedocs.io/en/latest/device-api/)将二者列为不同属性。[EC34 的广播代码](receiver-dev/four/ble/pilot.inc)在第五版中加入了独立的扫描响应。测试使用 EC34 本机名称和产品号，保留原有配对安全等级。

### 为什么不按 Craft 字样判断连接

[原版 Craft 规格](https://support.logi.com/hc/en-us/articles/360023303814-Craft-Advanced-Keyboard-Technical-Specifications)列出优联和低功耗蓝牙。[XORLink 的 Flow 文档](https://hhkb.xorlink.com/logitech_flow)描述的是 Options 里的名称。[Solaar 的配对流程](https://github.com/pwr-Solaar/Solaar/blob/master/lib/solaar/cli/pair.py)显示主机先请求接收器发现设备，之后才有选择设备和验证码步骤。[罗技的 HID++ 文档](https://github.com/Logitech/cpg-docs/blob/master/hidpp20/README.rst)还描述了软件查询设备功能的机制。没有证据表明修改名称就能让 Bolt 接受配对。

## 能从 XORLink 确认什么

| 参考 | 已知行为 | EC34 的处理 |
| --- | --- | --- |
| [XORLink 优联说明](https://hhkb.xorlink.com/logitech_unifying) | 先让接收器搜索，再让键盘进入配对。超时可以靠近重试。 | Fn + 6 只切换模式。等待重启，电脑端开始搜索，再按住 Fn + 9 三秒。约 30 秒后超时，不会因超时清空已保存的优联记录。 |
| [XORLink Bolt 说明](https://hhkb.xorlink.com/logitech_bolt)及[罗技键盘配对说明](https://hub.sync.logitech.com/mx-anywhere-3/post/logi-bolt-mice-keyboards-and-combos-connection-and-security-information-JNL4B0y7w0M8TGV) | 键盘使用六位数字。XORLink 支持退格或 Delete 清空输入，回车确认。 | Fn + 4 后松开 Fn。等电脑显示验证码、键盘快闪后再输入。支持小键盘 0–9，保留前导零，按小键盘 Enter 提交。Esc 取消。 |
| [XORLink 多设备说明](https://hhkb.xorlink.com/mutil_bond) | 支持多个配对位置。 | 本项目只保留一个 Bolt 和一个优联接收器位置。若第四槽原有普通蓝牙绑定，固件拒绝覆盖。没有直接删除第四槽的快捷键。 |
| [XORLink 固件发布记录](https://github.com/XORLink-Labs/keyboard-firmware/releases/tag/v2.0.0) | 发布说明提到改进优联连接与稳定性。 | 说明没有提供内部射频参数或源码，不能据此推断具体改法。 |

本地核查了 HHKB BT、Hybrid 和 Pro 2 的 V1.6.1、V1.7.0、V2.0.0 更新包。九套包的应用和引导程序共 18 份载荷，都没有找到可信的 Cortex-M 初始栈指针与复位向量组合。BT V1.6.1 应用长 169,852 字节，字节熵约 7.999 bit/byte，符合存在额外封装的可能。无法由此确定封装算法或还原内部配对函数。第三方更新包不在本仓库内，也不适合直接刷到 EC34。

## V2.0.0 双来源核对

从 `firmware.xorlink.com` 下载的三份 ZIP 分别与 [Xavier1989 发布的同名资产](https://github.com/XORLink-Labs/keyboard-firmware/releases/tag/v2.0.0)逐字节一致，SHA-256 也与 [GitHub 的资产记录](https://api.github.com/repos/XORLink-Labs/keyboard-firmware/releases/tags/v2.0.0)一致。每包有一个清单、应用和引导程序各一份 BIN 和 DAT。三个 ZIP 的 CRC 校验均通过。[同版本源码树](https://github.com/XORLink-Labs/keyboard-firmware/tree/v2.0.0)只有 README、许可和忽略规则。

| 型号 | ZIP 字节数 | 应用 BIN 字节数 | ZIP SHA-256 |
| --- | ---: | ---: | --- |
| Pro 2 | 224444 | 178392 | `3a707ef2f930b6924000bd57f4bac52250d551b1ab66f40b242528a43125f93c` |
| BT | 223158 | 177144 | `8eeb42145051600425884056a40134f3c370870412d4823133ef4f70e55e37ca` |
| Classic / Hybrid | 223898 | 177728 | `65e8b259b992f8bc7520067aeb08a6487a19df390d5acb4c81898e09437acd1b` |

本次对 V2.0.0 的六个 BIN 逐字节移动检查位置，仍未发现符合 nRF52840 片内地址范围的初始栈指针与复位入口组合。作为对照，同一检查能在本项目 UF2 还原出的应用起点 `0x26000` 找到该组合。DAT 中声明的尺寸相符，内部摘要和相应原始 BIN 的 SHA-256 在正反两种字节序下均不匹配。下载一致性与设备端如何处理载荷是两件事。未验证发布者签名，也没有据此推断具体加密方式。

[作者的四模文章](https://mp.weixin.qq.com/s/k6NKtzV30cqJAIbi_X2l4Q)介绍的是 V1.5.0 新增 Bolt。当时作者将普通蓝牙和 Bolt 都改为六位码配对，并提示升级后旧绑定可能失效。[普通蓝牙操作说明](https://hhkb.xorlink.com/how_to_use)也要求六位码。因此，看到验证码不能单独证明键盘已连到 Bolt。请在接收器管理界面发起配对，并用下方拔插测试确认实际输入来源。EC34 保留原蓝牙槽的配对方式，只在第四槽要求六位码。不要照搬 HHKB 的清空绑定操作。

## Bolt 还有哪些不确定性

[公开的 Bolt 鼠标互操作记录](https://github.com/valeronm/spare-dongle/blob/097efa5362015e3d26979f1f3b37ba9bb60214ff/docs/bolt.md#on-air)描述了 FD72 广播以及配对前对模式特征的写入。这里把它作为键盘实验的起点。尚未确认 Bolt 接收器对键盘广播、设备信息和其他服务的筛选条件，也没有证明所有键盘都沿用鼠标的写入顺序。

EC34 当前只在第四槽广播 FD72。初次配对要求同一连接完成模式写入、六位码验证、绑定和 L4 安全连接。设备信息服务沿用 ZMK 的 VID/PID，PnP 来源与 USB 标识一致。已绑定重连时仅在保存的记录与蓝牙绑定匹配时主动请求恢复 L4。接收器单独接入电脑只可确认 USB 枚举。

若只有 `links` 增长，观察 `mode_reads`、`mode_writes` 和 `cause`。若 `cause=2`，说明本次配对请求到来时，这个连接尚未完成预期模式写入。先确认当前使用 Bolt 接收器添加设备，排除普通系统蓝牙误连。若重复出现，保留状态行供进一步核对键盘握手。无需反复输入验证码或清空绑定。

## 本次修复与测试

- **发现和切换**　模拟广播启动和停止失败，检查错误上报、回退以及再次按 Fn + 4 的重试。直接读取 ARM 程序传给 Zephyr 的广播字段，确认键盘外观、HID、电池、第四槽 FD72 和长度限制。普通蓝牙槽变更及时保存，相同选择不重复写。
- **认证和保存**　模拟不同设备、能力不符、未完成模式写入、验证码编辑和安全等级不足。第四槽配置写失败时不再计入成功。固件单独显示蓝牙绑定是否匹配。槽位写入成功不能证明底层蓝牙数据在断电后一定可恢复。
- **优联**　模拟第一次配对、已有记录重配超时、保存失败、接收器拔插和重连。搜索失败后的等待期间释放高频时钟，下一轮重连前重新申请。尚未测量真实电流和无线时序。
- **中途失败重试**　[优联测试](receiver-dev/four/uni/test_arm.py)分别让第一、二、三轮模拟回复缺失并推进到单次尝试超时。三种情况都没有提前保存，下一次尝试成功后只保存一次。[Bolt 测试](receiver-dev/four/ble/test_arm.py)覆盖已输入 0 到 6 位、尚未提交时的认证失败，检查旧输入清零、迟到的 Enter 无效、其他连接的错误不会中断当前输入，以及同一槽可重新配对。两项都只在模拟器中运行。
- **镜像和回退**　从最终 UF2 重建镜像，模拟七个模式值的启动选择、CRC 校验和单侧故障回退。实际引导程序、PCB 上电和无线电未纳入模拟。

## 候选版测试流程

本分支的 UF2 哈希以 [checks.json](firmware/checks.json) 为准。下方的实机记录按哈希区分版本。

1. 在 USB 模式短按 Fn + 4，检查 `slot=4 slot4=free fd72_adv=1` 和 `limited=1`。从优联切过来时，等重启完成再短按一次。开始一次接收器搜索，单独记录是否出现设备、是否有连接和是否进入验证码阶段。
2. 保持原位，等两分钟，检查 `limited=0` 后重新在接收器上搜索。两种模式使用相同的本机名称和键盘外观。最新版本在限时发现时列出完整的 16 位主服务，普通广播仍列出其中三项。[蓝牙 HOGP 第 5.1 节](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/HOGP_v1.0/out/en/index-en.html)建议初配使用限时发现。[GAP 第 9.2 节](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/host/generic-access-profile.html)说明了限时搜索和普通搜索的区别。C548 的实际筛选条件仍待验证。不同窗口的广播标志、间隔和服务列表都有变化。
3. 看到计算机蓝牙扫描结果只说明键盘发出了广播。接收器报告候选、键盘端 `links` 增长以及 `waiting=1` 是三个独立检查点。配对码只在键盘上操作。普通蓝牙已存名称可能与固件默认名不同。
4. 已有优联绑定时短按 Fn + 6。待在线后记录 `ec34u` 和 `ec34diag`。只拔掉优联接收器，等待 5 秒后插回，不操作键盘。记录恢复所需时间，确认不会自己打出离线期间的按键。主动拔插可用于验证诊断，不能当成自然断线样本。随后保持电池供电复测。

优联只对在线后的发射错误提前重连，保留失败退避和无线驱动故障时停止发送的策略。队列条目带连接编号，跨连接的旧报告直接丢弃。计数器只保存在运行内存，不记录按键内容。详细解释见[说明书](firmware/README.md)。

## 实机验收记录

### 第五版主动扫描与对照

本分支 [UF2](firmware/EC34-4in1.uf2) 的 SHA-256 为 `f06e350877466270849a712a6164c5f109bbc841e153c3aa71427a86b592aaf5`。已在 EC34 上刷入。优联镜像与第四版逐字节相同。共用的键盘扫描驱动未改动。

**本次发现的差异**　旧版只在广播列出 FD72，传给 Zephyr 的扫描响应长度为零。[Windows 扫描方式说明](https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.advertisement.bluetoothlescanningmode?view=winrt-26100)指出主动扫描会另外请求扫描响应。[M650 的公开记录](https://devzone.nordicsemi.com/f/nordic-q-a/92078/central-hids-example-can-t-connect-with-ble-hogp-mouse/387961)把名称、FD72 服务数据和发射功率放在扫描响应中。仅按主广播的名称做被动观察会漏掉这一部分。

在本机用 MX Master 3S 的空闲通道复核，Windows 收到 44 份可连接的限时主广播和 44 份扫描响应。主广播使用鼠标外观、HID 和 FD72、短名称及[微软 Swift Pair](https://learn.microsoft.com/en-us/windows-hardware/design/component-guidelines/bluetooth-swift-pair)字段。全部 44 份扫描响应含完整名称、FD72 服务数据和发射功率。原先关于未观察到 16 位服务数据的结论只适用于主广播。

以 [MX Keys Mini](https://github.com/pwr-Solaar/Solaar/issues/1307#issuecomment-952986672)、[MX Keys S](https://www.reddit.com/r/linuxmint/comments/1oguplj/unable_to_pair_logitech_mx_keys_s_keyboard_in/)与 [MX Master 3S](https://github.com/bluez/bluez/issues/752) 的公开记录作对照。UUID 后的八字节中，第 4、5 字节按小端序与产品号吻合。两款键盘第 6、7 字节相同，和鼠标样本不同。最后一个字节随样本变化，含义未确定。该推断无法证明接收器检查哪些字段。

**本版改动**　仅在未绑定的第四槽手动开启限时发现时，主广播把 HID 与 FD72 相邻排列，仍列出电池及设备信息服务。扫描响应返回本机蓝牙名称、使用 EC34 实际产品号的 FD72 数据和本机发射功率。八字节的最后一项试用零。为避免超长，名称超过 12 字节时只在响应里提供，超过 14 字节时省略功率字段。没有加入 Swift Pair 提示，没有替换设备身份，也没有降低配对安全等级。

从优联重启进入第四槽后，第一次读取到 `limited=0`。Windows 收到 30 份普通广播和 29 份空扫描响应，C548 搜索完成、无候选。这一轮可用于验证普通模式保持不变。

**限时发现通过。** 键盘启动完毕后再短按 Fn + 4，串口由 `limited=0` 切为 `limited=1`。Windows 收到 36 份可连接的限时广播，内容均带键盘外观和完整的 HID、FD72、BAS、DIS 列表。另收到 34 份扫描响应，全部具有预期的本机名称、FD72 服务数据和发射功率。同一轮 C548 收到 238 个发现分片，组成 119 组完整的 SSY34 键盘记录，都是同一设备的重复上报。这次没有选择设备，搜索到期结束，临时通知设置已恢复。此次同时改变了服务排列与扫描响应，不能确定两者中哪一项单独就足够。实测说明这只 C548 可以发现仍使用自有名称及产品号的 EC34。

**首次配对尚未通过。** 接收器管理接口在另外一次搜索中连续三次确认 SSY34 是使用键盘验证码的候选，正常选择空位后接收器接受了配对请求。状态先是阶段 0、错误 0，随后为阶段 2、错误 2。键盘 `links` 从 1 增为 2，断开原因 19，`mode_reads=0 mode_writes=0 mode_err=0 accept=0 reject=0 waiting=0 bond=0`。整个过程没有显示验证码。接收器仍只有原来的 MX Master 3S，原槽恢复应答。这些计数不覆盖所有蓝牙 GATT、SMP 和链路层事件，不能据此认定具体缺哪项服务。对照 [Solaar 设备选择流程](https://github.com/pwr-Solaar/Solaar/blob/master/lib/solaar/cli/pair.py)和[接收器通知处理](https://github.com/pwr-Solaar/Solaar/blob/master/lib/logitech_receiver/notifications.py)。

### 第四版连续掉线恢复

[第四版 UF2](https://github.com/chandler5314/ec34-4in1/raw/522e14295b561798699a017563371b2ca11f2662/firmware/EC34-4in1.uf2) 的 SHA-256 为 `57778d09c5d76823fbb754a605b9a74e86b2527086f6947e11ab7b9f57656da9`。USB、普通蓝牙和 Bolt 的镜像与第三版相同，C548 仍未发现键盘。第四版只调整了优联的恢复策略与诊断。

首次在线发射失败后可立即重试，五秒内至多一次。若期间已恢复在线又发射失败，第四版等待 20 毫秒再试，第三版会等待 500 毫秒。首次搜索失败、后续搜索失败或上线前的全松开报告失败仍会等待 500 毫秒。离线期间不补发旧按键。ARM 离线测试覆盖两种等待、五秒边界、计时回绕、切模式和累计封顶。实际耗时包含搜索与发送，可能远超 20 毫秒。

用 `ec34diag` 查询 `EC34D/4`。在同一次开机、两次都在线的读数之间，比较 `total_out_ms` 增量、`recoveries` 增量和 `offline` 增量。累计时长只包括已经恢复的中断。遇到中途重启或人为拔插，应单列记录。第三版未记录时长，不能直接比较实际耗时。

2026-12-17 刷入后直接进入模式 6，沿用 C52B 第 3 槽，未重新配对。优联程序启动前观察到遗留的时钟事件，`hf_latched=1`，本次无线初始化成功。接着 USB 数据线时 `engine=uni output=3`，实体数字键分两段输入成功。第 95 秒时 `losses=0 offline=0 overflow=0`，接收器的报告计数也有增加。这段时间没有触发短等待，不能由此断定重连调整降低了掉线次数。

随后只拔掉键盘数据线，主机约 51 秒未检测到诊断串口。电池供电时两段输入都正常。接回后运行计时连续，仍是首次上线的连接。第 398 秒时共记录 27,239 次首次空闲保活，最长间隔 15 毫秒，`sessions=1 losses=0 offline=0 short=0`。第三版在 393 秒内掉线 36 次。此次供电时段与射频环境不同，而且没有触发重试，不能据此认定掉线已经解决或估算重连耗时。更长时间的电池输入仍需观察。

### 空闲保活提前版

[第三版 UF2](https://github.com/chandler5314/ec34-4in1/raw/8330407a89ef4b903722d86c0f4c29048f4f154b/firmware/EC34-4in1.uf2) 的 SHA-256 为 `fab6e1c1bf18aa878de5c77af73c68c264a84930c5e2503e9559e2a18f1e2fd0`。2026-12-17 实机刷入后，先恢复到第四槽，随后短按 Fn + 6 进入优联，沿用原来的 C52B 第 3 槽，未重新配对。键盘报告 `output=3 saved=1 attempts=0 reports=8 overflow=0`，用户确认实体输入成功。此次启动 `hf_latched=0`，没有复现从刷机盘直接启动到优联的场景。

本版的 USB、蓝牙及 Bolt 中间镜像与第二版逐字节相同，SHA-256 为 `5eb1220322e9fc24f36676e825585bd770d0e9189db2b1bd05075d7f7d342fe1`。下方第二版的 Bolt 结果适用于这份代码。未将固件包里只记录打包阶段的硬件测试标记改成成功。

| 优联测试版 | 观察时长 | 断线 / 恢复 | 备注 |
| --- | ---: | ---: | --- |
| 1ca38819 | 395 秒 | 35 / 35 | 包含一次人为拔插。首次异常发生于拔插前 |
| 657fdb5f | 74 秒 | 31 / 31 | 20 次空闲补试均耗尽，已撤回额外三次补试 |
| fab6e1c1 | 393 秒 | 36 / 36 | 无人为拔插，首次掉线在第 80 秒，13 次跳过首次等待 |

第三版到第 411 秒时共记录 26,939 次首次保活，最大间隔 15 毫秒，没有一次达到 20 毫秒。最近一次首发失败时的间隔为 14 毫秒。按时调用发送仍可能收不到确认。记录为零的 `offline` 和 `overflow` 仅反映本轮没有观察到离线按键报告和队列溢出。各轮信道环境未受控，次数不能直接等同于用户感知的断线或丢键次数。尚无证据证明第三版优于第一版。

随后保留橙色接收器、拔下数据线约 138 秒。用户确认电池供电时前后均能输入，中间有中断和蓝灯慢闪。插回后运行计时连续，到第 628 秒累计 84 次掉线、84 次恢复、29 次立即重试，出现 4 份离线报告，无队列溢出。前后两次采样相隔约 217 秒，包含带线时间，不能将新增的 48 次全部归于电池。离线报告同时可能包含按下与松开。

这一版保留完整的 BLE 服务列表。第二版额外三次保活补试在实机观察中没有成功恢复，已移除。现在只在优联已上线、收发队列为空且协商超时为 20 毫秒时，提前到约 14 毫秒开始保活。协议里的超时、按键内容和发射功率均未改动。保活更频繁可能增加耗电，尚未测量。

优联程序还会在系统时钟驱动初始化前检查并清理遗留的高频时钟启动事件。离线回归在模拟的遗留事件下重现了旧程序等待 150 毫秒超时的情况，新的初始化顺序能完成时钟申请。这个测试不能确定实机上一次超时的根因。

### 测试版 657fdb5f

此版仅在空闲第四槽的两分钟限时发现窗口，按[蓝牙 CSS 第 1.1 节](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/CSS_v12/out/en/supplement-to-the-bluetooth-core-specification/data-types-specification.html)使用完整的 16 位主服务列表。实际 ELF 中除去 GAP 和 GATT 后有 HID、电池、FD72 和设备信息四项。保留本机名称、键盘外观和配对策略，没有复制厂商数据。

优联空闲保活补试为实验性改动。刷入后第一次直接启动到优联，出现 `state=fault saved=1 err=-116 acks=0`，无线初始化超时。保留数据线和接收器，按 Fn + 0 等待重启，再按 Fn + 6 后恢复原绑定，未重配。重新启动约 74 秒时记录到 31 次断线和恢复，20 次保活补试均耗尽，未在原连接内恢复。**这次测试没有证明补试能改善稳定性**。无线环境、时间和设备状态未严格控制，不能用两次观察直接换算性能差异。

切到 Bolt 后再次短按 Fn + 4。第一次观察 17 秒内，电脑被动扫描接收到 29 份可连接限时广播，全部含四项服务、完整列表标志和键盘外观，未带厂商数据。第二次电脑扫描未收到匹配的广播。两轮 C548 搜索均持续 30 秒，发现分片均为 0。搜索前后长报告可用，原鼠标保留并正常应答。键盘的 `links` 保持为 1，未发生模式写入，未进入六位码认证。**单独改成完整列表仍未解决 Bolt 发现问题。**

### 测试版 1ca38819

2026-12-17 在 EC34 实机刷入[上一轮测试版](https://github.com/chandler5314/ec34-4in1/blob/fcdfa8b6ca64d13903a259e4b3b0c2d4490cd483/firmware/EC34-4in1.uf2)，SHA-256 为 `1ca38819817a03b83af06bf0639ab8cfc0d1bdcf3208968acbcb1f6f0e4cfd7a`。原引导程序 0.9.2 自动退出，USB 诊断串口重新枚举，已保存的模式 4 恢复。没有清空设置或修改接收器固件。下表的扫描结果以本次环境为限。

| 条件 | 电脑蓝牙独立观察 | 绿色 Bolt C548 |
| --- | --- | --- |
| 上一版普通广播，已短按 Fn + 4 | 两轮共 34 份可连接广播，均为普通发现 | 两轮搜索均超时，无发现分片 |
| 测试版开机恢复第四槽，`limited=0` | 同步观察 12 秒，18 份可连接普通广播，均包含 HID、电池及 FD72 | 搜索 30 秒，超时，无发现分片 |
| 测试版短按 Fn + 4，`limited=1` | 第一次 17 秒内收到 21 份限时可连接广播，均带 HID、电池、FD72，无 16 位服务数据。第二次 16 秒观察未收到匹配广播 | 两次 30 秒搜索均超时，设备信息、名称和其余发现分片均为 0 |
| 限时窗口结束 | 串口记录到 `limited=1` 自动变为 `limited=0`。随后的扫描收到 45 份普通可连接广播 | 未执行配对，没有验证码 |

接收器搜索前后均能读到 20 字节长报告，临时通知位在搜索完毕后恢复，原有鼠标仍能应答。普通蓝牙同时连着电脑时，`links` 可能已经非零。这两轮中 `links` 保持为 1，未见新增连接或模式写入。实际广播标志已经改变，单靠限时发现和调整间隔未解决 C548 搜索超时。电脑某次未收到匹配广播不能证明键盘当时停发。

#### 同一只接收器的发现对照

让已绑定的 MX Master 3S 在另一个空闲通道进入发现模式。同一接收器和同一组管理端点分别收到 243、273 个发现分片。第二轮中，91 组报告的名称前缀与鼠标相符，代表同一设备重复上报。未发起新的绑定。结束后原通道恢复应答。

电脑被动观察到两者都有可连接的限时广播、HID、FD72 和外观字段，都没有观察到 16 位服务数据。鼠标广播使用完整服务列表，带厂商数据，未列出电池。EC34 广播使用不完整列表，带电池，未包含厂商数据。这些差异值得分开验证。鼠标不是原厂键盘，不能据此推断接收器的具体筛选规则。

#### 优联实机重连

短按 Fn + 6 后用已保存记录上线，`saved=1 attempts=0 output=3`。连接数据线并只拔插橙色接收器一次，拔插前后均能用 EC34 输入，键盘发送 8 份按下和释放报告，`overflow=0`。同一次开机约 177 秒时记录 `sessions=5 losses=4 recoveries=4 fast=3 offline=0`，其中包括人为拔插。首次中断发生于拔插测试之前，`cause=tick rc=5`。掉线后自动恢复和快速重试已经触发，短时中断仍存在。不能把恢复次数当作第一次快速重试的成功次数，也不能据此断定供电或射频环境是根因。本版电池运行和长时间稳定性仍待验证。

保持接收器插着继续观察，到第 395 秒累计记录 35 次掉线和 35 次恢复，包含此前的人工拔插。这个数字不能当作 35 次用户能感觉到的输入中断。

### 2026-12-17　EC34 与 Windows

测试对应[此前实测 UF2](https://github.com/chandler5314/ec34-4in1/blob/4dfa1b4336815e9efb52b28d5c162b57a50dfc01/firmware/EC34-4in1.uf2)，SHA-256 为 `6227475c359b9826435ac0f1bb71e40e9f203de826c1d80d45e1456c67d0d406`。下表记录一把键盘的实测结果。`checks.json` 由打包脚本在离线编译时生成，里面的硬件测试字段只反映打包阶段。

| 项目 | 本次结论 | 如何确认 |
| --- | --- | --- |
| 启动与 USB | 通过 | 通过原 UF2 引导程序刷入一次，键盘 HID 和 USB CDC 同时枚举。按 Fn + 0 后 `mode=0 output=1`，实体输入正常。 |
| 普通蓝牙 | 第 1 槽通过 | 保留原有绑定，按 Fn + 1 后 Windows 显示已连接。插着数据线也能经蓝牙输入，`mode=1 output=2`。 |
| 优联首次配对 | C52B 通过 | 先让接收器搜索，在优联模式长按 Fn + 9。接收器新增 EC34，键盘报告 `state=online saved=1 stage=6 pair_rc=0`，实体按键可输入。 |
| 优联来源与重连 | 通过 | 保留 USB 数据线和主机蓝牙，只拔掉优联接收器时输入停止，`output=0 state=retry`。插回后自动恢复，`output=3 state=online`，报告计数随按键增长。再按 Fn + 0、Fn + 6 往返，重启后 `saved=1 attempts=0`，无需重新配对。 |
| Bolt 发现 | C548 未通过 | Fn + 4 后 `fd72_adv=1 adv_err=0`。电脑独立扫描可见带 FD72、HID 和电池服务的可连接广播。接收器确认已启动搜索，最终超时，无候选。键盘 `links=0 mode_writes=0 waiting=0`，没有进入连接和六位码认证。 |
| 优联电池供电 | 能输入，出现过一次短暂中断 | 键盘数据线拔掉，主机普通蓝牙已断开，优联和另一个 Bolt 接收器同时插着。键盘与接收器一直距离很近，蓝灯闪烁后曾无法输入，随后在原位置恢复。中断时没有串口读数，原因未确定。 |

**Fn + 6 按一次即可。** 上线后蓝灯亮约 2.5 秒再熄灭属于正常行为。约每 1.2 秒闪一次代表搜索或重试，每两秒双闪代表尚未配对，每两秒快速三闪代表故障。若再次中断，先保留优联接收器，保持电池开关开启，接回数据线查询 `ec34u`，避免先切换模式或重新配对。接线可能改变供电和故障状态。

升级后设备可能继续广播旧蓝牙名称。请结合服务、槽位与接收器记录识别设备。仅凭广播名称或某一字段的差异，无法断定 Bolt 的筛选规则。普通蓝牙第 2、3 槽、完全断电重连和长时间电池运行仍待测试。

### 可重复的验收步骤

每次先松开普通按键。不要记录或分享验证码、密钥、设备地址及闪存转储。

| 验收项 | 通过条件 |
| --- | --- |
| USB 与普通蓝牙 | 新固件启动后 Fn + 0 有线可用。Fn + 1、2、3 各自只输出到选中的主机。 |
| Bolt | 接收器界面能发现键盘，六位码完成认证。状态同时显示匹配绑定、L4、HID 订阅和第四槽输出。 |
| 优联 | 首次配对能保存，出现 `state=online saved=1`，按键时 `reports` 增长。 |
| 输入来源 | 保持数据线连接，拔下当前接收器应停止输入，插回能恢复。断开数据线后使用电池复测。 |
| 重连和切换 | 分别断电重连三次，双向切换，测试按下与松开、无重复输入、无串到其他主机的按键。 |
