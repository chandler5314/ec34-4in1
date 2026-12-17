# EC34 的 Nordic ESB 模块

这个独立 Zephyr 模块用于 E73 的 nRF52840。它负责 Enhanced ShockBurst 收发。键盘的配对、保存和按键报告由上层负责。

## 来源和改动

基于 Nordic [sdk-nrf v3.0.2 的 subsys/esb](https://github.com/nrfconnect/sdk-nrf/tree/89ba1294ac9b624e28271a5c71e99193ed4d92a4/subsys/esb) 及其 [include/esb.h](https://github.com/nrfconnect/sdk-nrf/blob/89ba1294ac9b624e28271a5c71e99193ed4d92a4/include/esb.h)。保留 Nordic 的版权声明和 [Nordic-5-Clause 许可](LICENSE)，只用于 Nordic 芯片。发布完整工程前还应检查所链接的其他依赖的许可。

- 增加 Zephyr 模块入口，并将配置限定为 nRF52840、PPI 和 TIMER2。禁止同时启用蓝牙控制器、MPSL 或 IEEE 802.15.4。
- E73 使用芯片内置功放。去掉外接射频前端的 MPSL 依赖，保留 ACK 窗口和自动重试所需的定时器和 PPI 逻辑。
- 根据 [nRF52840 RADIO 规格](https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/radio.html)，为专有 2 Mbps 模式使用 8 位前导码。保留 BLE 2 Mbps 分支自身的 16 位设置。
- 修正 `esb_ppi_disable_all()` 的掩码，使其和 `esb_ppi_init()` 实际分配的资源一致，停用时关闭重试通道并跳过未分配的可选通道。

## 在 ZMK 中启用

把本目录添加到 `ZMK_EXTRA_MODULES`，同时保留原有扫描驱动模块。当前 EC34 专用构建采用以下配置。

```ini
CONFIG_ZMK_USB=y
CONFIG_ZMK_BLE=n
CONFIG_BT=n
CONFIG_ESB=y
CONFIG_ESB_MAX_PAYLOAD_LENGTH=32
```

模块独占 RADIO、TIMER2、SWI0 和 EGU0 的相关触发通道，并由 nrfx 分配 6 个 PPI 通道和 1 个组。USB 和原 EC34 扫描驱动可以一起链接。应用在线程中请求并等待高频晶振启动，然后调用 `esb_init()`。切回 USB 或无配对待机且发射机空闲时，适配层释放自己的晶振引用。重试期间仍然耗电，实际续航尚未测量。

## 接口约定和验证边界

- 键盘以 PTX 模式工作。采用手动发送、动态载荷、16 位 CRC、关闭白化和接收器自动应答。32 字节上限会使 ESB 使用 6 位长度字段。
- 上层按空中发送顺序提供 5 字节地址。调用 `esb_set_base_address_0()` 时需反转前 4 个字节，最后一个字节用作 pipe 0 的前缀。驱动自身负责每字节的位序转换。参见 [Nordic ESB 地址说明](https://nrfconnectdocs.nordicsemi.com/ncs/latest/nrf/ug_esb.html)。
- 发送完成中断只通知等待的键盘线程。成功时，线程从 ESB FIFO 读取可选的 ACK 载荷。若接收器没有应答，线程先清空失败的发送项，再由协议库决定换频。
- 编译和链接检查核对 RADIO、TIMER2、SWI0 三个中断向量。它们不能证明接收器已应答、配对已完成或主机已收到按键。实机还需在连续按键和 USB 插拔时检查连接稳定性。
