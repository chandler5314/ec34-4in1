# 组件来源与许可

本仓库用于搭载 Nordic nRF52840 的 EC34 键盘。各组件的版权及许可声明随对应源码保留。

| 组件 | 来源及改动 |
| --- | --- |
| EC34 配置 | [tako34-config v2](https://github.com/chandler5314/tako34-config/tree/69303e8a17425d20771c2a4314725a12b778e9dd)。基线文件仅用于比对。保留原有电容采样和触发判定，调整扫描间隔与 Fn 层并增加两种接收器模式。 |
| ZMK | [固定版本](https://github.com/zmkfirmware/zmk/tree/ed56d81db79cf3a6e5dc02697277c0fad880ad34)，[MIT](https://github.com/zmkfirmware/zmk/blob/ed56d81db79cf3a6e5dc02697277c0fad880ad34/LICENSE)。构建时在临时副本中应用 BLE、HID 及输出补丁。 |
| Zephyr | [ZMK 使用的 Zephyr 版本](https://github.com/zmkfirmware/zephyr/tree/10ba6d0cb38bc3d258775d27982f707599320085)。Zephyr 主体采用 Apache-2.0，独立模块保留各自声明。 |
| Unifying 库 | [decrazyo/unifying](https://github.com/decrazyo/unifying/tree/ca311537f115972cfb249c738f208d74ac4370d6)，[GPLv3 原文](receiver-dev/unifying/deps/unifying/LICENSE)。EC34 移植于 2026-12-17 修改了等待上限、计时回绕、结构字段下标、回复长度及校验、错误处理和状态记录。保留[上游文件标识](receiver-dev/unifying/deps/upstream.json)。 |
| Nordic ESB | [sdk-nrf v3.0.2](https://github.com/nrfconnect/sdk-nrf/tree/89ba1294ac9b624e28271a5c71e99193ed4d92a4/subsys/esb)，[Nordic 五条款原文](receiver-dev/nordic-esb/LICENSE)。适配 nRF52840 的独占式 ESB 使用、前导码和 PPI 资源回收，详见[模块说明](receiver-dev/nordic-esb/README.md)。仅针对 Nordic 芯片使用。 |

本项目为独立开发的 EC34 固件。罗技、Logi Bolt、Unifying 等名称用于标识目标接收器。Bolt 发现和模式选择参考[公开的鼠标互操作记录](https://github.com/valeronm/spare-dongle/blob/097efa5362015e3d26979f1f3b37ba9bb60214ff/docs/bolt.md)。键盘的实测范围见[验证说明](RESULTS.md)。未包含 XORLink 的固件或密钥。
