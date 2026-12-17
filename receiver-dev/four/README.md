# EC34 单文件四模固件

[试刷操作](../../firmware/README.md) · [单份 UF2](../../firmware/EC34-4in1.uf2) · [快捷键与测试页](../../firmware/EC34.html) · [模拟测试结果](tests.log) · [镜像地址和哈希](../../firmware/checks.json)

**刷写请选择本项目 firmware 目录中的 EC34-4in1.uf2。** 新版使用原 [tako34-config v2](https://github.com/chandler5314/tako34-config/tree/69303e8a17425d20771c2a4314725a12b778e9dd) 的默认层和静电容扫描，原始扫描文件与矩阵映射逐字节比对。仅在编译扫描模块时关闭原来的矩阵打印。未加入校准修改。试刷目标为用户现有 E73 nRF52840、原来的 Adafruit 系 UF2 引导程序和现有 PCB。两份 build 目录下的中间 UF2 起始地址不同，不能单独刷。

## 结构与可恢复性

一次刷写包含一个应用入口和两套独立链接的 ZMK 程序。原板引导程序不变。USB、普通蓝牙和 Bolt 使用同一套 ZMK 蓝牙控制器，切换时重选输出。优联使用原生 Nordic ESB 并独占 RADIO、TIMER2、SWI0 和相关 PPI 资源。进出优联时会短暂重启，释放无线电，不需要同时运行两个控制器。强制无线输出时仍能使用 CDC，USB 输入查询不会返回无线键值。

| Flash 范围，右端不含 | 作用 |
| --- | --- |
| 0x00000 – 0x26000 | 原系统保留区，不写入 |
| 0x26000 – 0x28000 | [应用选择程序](selector/selector.c)和两份镜像的长度、CRC32 |
| 0x28000 – 0x90000 | USB、普通蓝牙及 Bolt。保留原配对方式，第四槽独立执行 L4 认证 |
| 0x90000 – 0xE8000 | 优联程序的链接范围。封包另有限制，整份应用写入终点不得超过 0xAD000 |
| 0xE8000 – 0xEA000 | 两页[模式记录](common/journal.c)，由应用运行时写入，UF2 不覆盖 |
| 0xEA000 – 0xEC000 | 留空 |
| 0xEC000 – 0xF4000 | 原 ZMK settings 和蓝牙绑定。优联仅使用独立的 ec34u/slot |
| 0xF4000 – 0x100000 | 原 UF2 引导程序及保留空间，不写入 |

[模式控制](common/modes.c)由物理 Fn 组合键松开事件触发。变更时先确认键已释放，等待当前配对或无线事务结束，保存后回读。重复选择不会磨损 Flash。换页时保留最后一笔完整记录。若启动时蓝牙设置加载慢，先开放 USB，避免用尚未读取的槽建立新绑定。主应用入口依次检查栈指针、复位地址和 CRC，再转交 VTOR 和 MSP。若某一部分损坏，尝试另一份有效应用。CRC 用于误码检查。应用入口本身或两套程序都不可执行时，仍需要原板的硬件引导入口。

[合并工具](selector/merge.py)仅拼接同次构建的已链接二进制，在空隙填充 0xFF。[封包校验](package.py)生成统一连续的 256 字节 UF2 数据块，逐块回读，检查系列 ID、地址、启动向量、模式键、分区、已链接驱动和校验值。在最终 UF2 重建的内存中执行实际选择程序，覆盖首次启动、七种选择值和双向单镜像损坏回退。保守终点参考 [Adafruit 0.6.0](https://github.com/adafruit/Adafruit_nRF52_Bootloader/blob/0.6.0/src/usb/uf2/uf2cfg.h)。尚未读取板上实际引导版本。

## 无线端实现与边界

- [普通蓝牙和 Bolt](ble/prepare.py)只对固定版本的 ZMK 临时副本打补丁。分别使用[服务与状态](ble/pilot.inc)、[认证策略](ble/pair.inc)和[数字处理](ble/keys.inc)。普通槽保留原有安全协商，第四槽单连接注册密码输入回调，要求 LE Secure Connections、认证与 L4，绑定占用时拒绝覆盖。输入验证码时拦截数字，避免发往其他主机。HOG 队列记录原目标，禁止跨槽发送旧按键。
- [罗技键盘配对码说明](https://hub.sync.logitech.com/mx-anywhere-3/post/logi-bolt-mice-keyboards-and-combos-connection-and-security-information-JNL4B0y7w0M8TGV)和[接收器安全等级](https://hub.sync.logitech.com/receivers/post/what-security-manager-protocols-does-logi-bolt-use-for-pairing-bonding-AKUH4FEhxB5BNct)支持六位码和 L4 设置。[公开的鼠标接收器研究](https://github.com/valeronm/spare-dongle/blob/097efa5362015e3d26979f1f3b37ba9bb60214ff/docs/bolt.md#on-air)记录了 FD72 发现和模式写入。键盘广播筛选、专用服务或型号资格仍可能有差异。使用 EC34 名称和 ZMK 的原 USB VID/PID。设备信息服务的 PnP ID 来源标记为 USB-IF。未移植 XORLink 二进制。详见[配对复核](../../PAIRING.md)。
- [优联设备端](uni/config/tako_drivers/receiver/receiver.c)沿用上一版的[适配层](uni/config/tako_drivers/receiver/radio.c)与[独立配对记录](uni/config/tako_drivers/receiver/storage.c)。普通蓝牙和 Bolt 运行时不启用 ESB，优联模式下不启动 BLE。优联配对必须在此模式长按 Fn + 9。Fn + 0、1、2、3、4 或 8 会先让发送线程结束、发出松键报告并暂停，然后切换。无法得到接收器确认的报告不会排队到下一次连接。
- 公开来源包括 [decrazyo/unifying](https://github.com/decrazyo/unifying/tree/ca311537f115972cfb249c738f208d74ac4370d6) 和 [Nordic ESB](https://github.com/nrfconnect/sdk-nrf/tree/89ba1294ac9b624e28271a5c71e99193ed4d92a4/subsys/esb)。复用上一阶段本机依赖，保留 [GPLv3](../unifying/deps/unifying/LICENSE)及 [Nordic-5-Clause](../nordic-esb/LICENSE)许可。本项目的目标硬件为 Nordic nRF52840。第三方组件请分别查看各目录的许可证和声明。
- Windows 端只读检查确认了 `046D:C548` Bolt，13 个 USB/HID 节点状态均为 OK。未连接 EC34 或优联接收器，未查询绑定、未发配对命令。实机尚待验证的内容包括首次启动、射频时序、配对、切换重枚举、实际主机输入、断电重连和续航。不能根据接收器枚举或模拟结果声称四种模式均已可用。

## 复现本地编译

请先按[构建环境说明](../../README-build.md)准备环境。在独立仓库根目录运行以下命令。目标为 nice_nano//zmk + tako_left，ZMK 固定在 ed56d81db79cf3a6e5dc02697277c0fad880ad34，Zephyr 固定在 10ba6d0cb38bc3d258775d27982f707599320085。

```powershell
python -B receiver-dev/four/build.py
```
增量重建可加 `--resume`，仅复查本地编译结果用 `--verify-only`。所有测试成功后，生成 `receiver-dev/four/EC34-4in1/EC34-4in1.uf2` 及 `receiver-dev/four/EC34-4in1.zip`。仓库中 firmware 下的参考文件不会被本地构建覆盖。检查失败时不要使用之前遗留的固件。

## 测试入口

- [模式往返](test_switch.py)直接执行编译后的 Fn 绑定、事件回调、模式线程和写入代码。用模拟的闪存和暖重启执行 USB、BLE 1–3、Bolt、自动模式到优联的六组往返，覆盖忙碌、延迟初始化、回滚和失效恢复。
- [闪存记录](test_journal.py)分别执行两个 ELF，检查 769 次写入、切页、短写、丢写、损坏、无效模式和重复选择。[启动测试](selector/test_selector.py)覆盖复位向量、CRC 和中断状态。
- [蓝牙与 Bolt](ble/test_arm.py)覆盖所有十个小键盘数字、前导零、清除、取消、验证码位数、普通蓝牙的 L2 和 Bolt 的 L4、USB 隔离与队列切换。[优联](uni/test_arm.py)覆盖受控配对、计数器、掉线重连、合成应答、松键、ESB 初始化寄存器和射频暂停。模拟环境不通过无线电发包。
