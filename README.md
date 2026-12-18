# EC34 四模静电容键盘 · V22.4

**[下载 V22.4 固件包 ZIP](https://github.com/chandler5314/ec34-4in1/raw/main/firmware/EC34-4in1.zip)**　[只下载 UF2](https://github.com/chandler5314/ec34-4in1/raw/main/firmware/EC34-4in1.uf2)　[按键速查](firmware/README.md)　[打印 Fn 背贴 PDF](https://github.com/chandler5314/ec34-4in1/raw/main/firmware/EC34-Fn-V22.4-A4.pdf)

适用于 EC34（E73 / nRF52840）。一个固件支持优联、Logi Bolt、USB 有线和普通蓝牙。两个接收器和数据线可以同时插着，切换模式无需重新刷机。

**V22.4 优联更新**　改善快速连打时相邻数字重叠造成的漏字。空闲保活得不到确认时，键盘会先重试原频道和邻近频道，再从最近成功的频道开始搜索。回连后先发出全松键状态，丢弃断线前积压的按键。[实测与验证范围](RESULTS.md)

从 V22.2 升级可直接刷入完整 UF2。Fn 键位、电量查询、静电容触发设置和配对记录均保留。USB、普通蓝牙和 Bolt 仍使用 V22.2 程序。[刷入与回退](#刷入与回退)

## 按键说明

按住顶行左起第二个 **Fn**，点按对应键，先松开功能键再松开 Fn。数字、Enter 和右下角的 `. / Del` 都指小键盘上的键。

| 组合键 | 功能 |
| --- | --- |
| Fn + 0 | 查当前模式。蓝灯闪几下就对应几号模式，闪 2 下表示已选择 Bolt |
| Fn + 1 | 优联，橙色接收器 |
| Fn + 2 | Bolt，绿色接收器 |
| Fn + 3 | USB 有线 |
| Fn + 4、5、6 | 分别选择普通蓝牙槽 1、2、3 |
| **Fn + 7** | **查询电量**。蓝灯短闪 1 至 5 次，每 20% 一档 |
| Fn + 8 | 自动选择 USB 或上次使用的普通蓝牙槽 |
| Fn + 9 | 仅优联模式下有效。让接收器开始搜索，再长按 3 秒启动配对 |
| **Fn + ↑** 或 **Fn + →** | **增加音量**，任选一个组合 |
| Fn + ↓ | 降低音量 |
| Fn + ← | 静音或取消静音 |

不按 Fn 时，四个方向键照常使用。切入或离开优联时键盘会重启，等几秒再输入。Fn + 0 只提示选中的模式，不能用来判断无线连接是否已建立。

**看蓝灯识别模式**　优联闪 1 下，Bolt 闪 2 下，USB 闪 3 下。三个普通蓝牙槽依次闪 4、5、6 下，自动模式闪 8 下。

**进入刷机盘**　接好 USB 数据线。先按住 Fn 和小键盘 Enter，再加右下角 `. / Del`，三键一起保持 **2 秒** 后松手。左侧独立 Delete 键不参与。

**清除单个普通蓝牙槽**　先用 Fn + 4、5 或 6 选槽，再按 Fn + 0 核对。松开所有键，重新只按住 **Fn + 右下角 . / Del** 满 **3 秒** 后松开，清除当前槽并切回 USB。此操作不可撤销，其他普通蓝牙槽、优联和 Bolt 均保留。左侧独立 Delete 键不参与。

## Fn + 7 查看电量

按住 Fn，轻点小键盘 7，先松 7 再松 Fn。蓝灯先短暂停顿，再按下表闪烁，结束后恢复连接指示。单按 7 仍是数字键。四种连接方式均可查询，无需切换模式。

| 蓝灯短闪 | 1 次 | 2 次 | 3 次 | 4 次 | 5 次 |
| --- | --- | --- | --- | --- | --- |
| 估算电量 | 0–20% | 21–40% | 41–60% | 61–80% | 81–100% |

- **长亮约 1.5 秒** 表示本次读数无效。打开电池开关后再查。配对、输入验证码或切换模式期间优先显示原有提示，等提示结束再查。
- 电量按电压估算，充电时读数可能偏高。建议打开电池开关、拔掉 USB 线后再查。5 次表示最高一档，不能据此判断充电是否结束。

## 保存和打印背贴

[下载 V22.4 一页 A4 背贴](https://github.com/chandler5314/ec34-4in1/raw/main/firmware/EC34-Fn-V22.4-A4.pdf)，或在固件包里打开 `EC34-Fn-V22.4-A4.pdf`。选择 **A4 纵向、实际大小（100%）**，关闭“适合页面”。先量页底的 50 mm 校准尺，再沿裁切标记剪下合适的一张。

| 标准贴 | 小号贴 | 窄条贴 |
| --- | --- | --- |
| 112 × 65 mm | 90 × 52.2 mm | 112 × 34 mm |

## 刷入与回退

| 版本 | 固件包 | 直接刷入 | 源码 |
| --- | --- | --- | --- |
| V22.4 当前版 | [ZIP](https://github.com/chandler5314/ec34-4in1/raw/main/firmware/EC34-4in1.zip) | [UF2](https://github.com/chandler5314/ec34-4in1/raw/main/firmware/EC34-4in1.uf2) | [main](https://github.com/chandler5314/ec34-4in1/tree/main) |
| **V22.2 回退版** | [ZIP](https://github.com/chandler5314/ec34-4in1/raw/eb20abbb443984b02b948d8502d9778cb33a9f5a/firmware/EC34-4in1.zip) | [UF2](https://github.com/chandler5314/ec34-4in1/raw/eb20abbb443984b02b948d8502d9778cb33a9f5a/firmware/EC34-4in1.uf2) | [backup-v22.2](https://github.com/chandler5314/ec34-4in1/tree/backup-v22.2) |
| V22.1 历史版 | [ZIP](https://github.com/chandler5314/ec34-4in1/raw/cc0d82afe865ee54a90b4e69c5b36b59539b3f83/firmware/EC34-4in1.zip) | [UF2](https://github.com/chandler5314/ec34-4in1/raw/cc0d82afe865ee54a90b4e69c5b36b59539b3f83/firmware/EC34-4in1.uf2) | [backup-v22.1](https://github.com/chandler5314/ec34-4in1/tree/backup-v22.1) |
| V21.2 历史版 | [ZIP](https://github.com/chandler5314/ec34-4in1/raw/fa978d8070992d8ddd8529483a33e976944db3d2/firmware/EC34-4in1.zip) | [UF2](https://github.com/chandler5314/ec34-4in1/raw/fa978d8070992d8ddd8529483a33e976944db3d2/firmware/EC34-4in1.uf2) | [backup-v21.2](https://github.com/chandler5314/ec34-4in1/tree/backup-v21.2) |
| V19 历史版 | [ZIP](https://github.com/chandler5314/ec34-4in1/raw/dfa02243b2e7ae26ab85f09bfef3524d83299dbd/firmware/EC34-4in1.zip) | [UF2](https://github.com/chandler5314/ec34-4in1/raw/dfa02243b2e7ae26ab85f09bfef3524d83299dbd/firmware/EC34-4in1.uf2) | [backup-v19](https://github.com/chandler5314/ec34-4in1/tree/backup-v19) |

1. 选定版本，下载并解压 ZIP，或只下载 UF2。各版文件同名，建议按版本分目录存放。
2. 接好数据线，用 **Fn + 小键盘 Enter + 右下角 . / Del** 保持 2 秒进入引导盘。仅从 V18 升级时用旧版 Fn + 5。
3. 只复制该版本的 `EC34-4in1.uf2` 到引导盘，等待键盘自动重启。升级和回退都无需先清槽。
4. 用 Fn + 0 查看模式，切到目标连接后试输入。首次连接请看[配对说明](PAIRING.md)，包内的 `EC34.html` 可离线查看键位图和检查输入。

V21.2 和 V22.1 中 Fn + 7 仍为原键。回退到 V19 后，Fn + ↑ 为方向上，Fn + → 加音量。

## 连接与输入

- **优联**　连接恢复后蓝灯常亮约 2.5 秒，亮灯时可以输入。音量组合与其他模式相同。接数据线时可用[按键速查中的诊断命令](firmware/README.md#优联回连检查)核对掉线与恢复次数。
- **Bolt** 保留原绑定。接收器拔出后，键盘会短暂尝试普通广播，再自动回到定向广播。等待时蓝灯慢闪，首次连接亮 5 秒，同一模式内回连短亮约 0.2 秒。
- 无线中断时先暂停输入。固件会丢弃积压的过期按键，松键提交失败时优先补发全松开。恢复后请核对中断期间的输入。
- 静电容扫描在 USB 就绪时保持 10 ms 间隔，电池空闲时为 30 ms。检测到可能的动作后按 10 ms 间隔确认。按下仍需连续 3 次，松开仍需 2 次。

[从源码构建](README-build.md) · [实机与离线验证](RESULTS.md) · [源码与许可](NOTICE.md)
