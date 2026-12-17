# EC34 四模键盘 · Bolt 安全配对与回连实验

在 EC34 静电容键盘上，用一份 ZMK 固件切换 **USB、普通蓝牙、Logitech Unifying 优联和 Logi Bolt**。适配本项目 EC34 的 E73 nRF52840 主控、原有扫描电路和 UF2 引导程序。保留默认键位和原来的三个蓝牙槽。

> **第十二版实验固件，尚未实现 Bolt 输入。** 真机已验证发现、六位数字输入、键盘端 L4 认证与本地绑定。C548 的新槽位信息仍可能无法读取。优联可用但仍有间歇掉线。需稳定输入时请使用 USB 或普通蓝牙。详见[第六至十二版实测](RESULTS.md)。

本分支在[第五版基础](https://github.com/chandler5314/ec34-4in1/tree/7ec0b0ecfeab11d45c4a803a4fd772adfc8f2f5a)上加入[实验源码](ec34-review/gatt-reconnect)。构建本版请按[实验版构建说明](BUILD-experiment.md)完成两个阶段。直接运行基础构建脚本只会生成第五版。

第四槽未绑定时，短按 Fn + 4 可开启两分钟的限时发现。主广播列出本机的完整 16 位服务列表。主动扫描时，键盘还会返回本机名称与 FD72 服务数据。从优联切过来会重启一次，请等重启结束后再短按 Fn + 4 开始测试。按 Fn + 6 可回到保留的优联连接。用 `ec34diag` 可查看已恢复的优联中断时长。尚未测量对续航的影响。[测试流程](PAIRING.md#候选版测试流程)

## 下载

| 文件 | 用途 |
| --- | --- |
| **[下载四模测试版 ZIP](https://github.com/chandler5314/ec34-4in1/raw/refs/heads/test-bolt-l4-reconnect/firmware/EC34-4in1.zip)** | 解压后包含唯一一份可刷固件、中文说明、离线键位图和 Windows 检查工具 |
| [只下载测试版 UF2](https://github.com/chandler5314/ec34-4in1/raw/refs/heads/test-bolt-l4-reconnect/firmware/EC34-4in1.uf2) | 直接复制到 EC34 的 UF2 引导盘 |
| [完整中文指南](firmware/README.md) · [校验信息](firmware/checks.json) | 刷写顺序、配对、状态含义和故障回退 |

这是四模固件的独立仓库。原双模工程保留在 [tako34-config](https://github.com/chandler5314/tako34-config)。请从上表下载四模试刷包。

下载后可用 `Get-FileHash .\EC34-4in1.uf2 -Algorithm SHA256` 核对解压后的 UF2。当前版本文件大小为 1,041,408 字节，SHA-256 为 `a035a2c87101e3a2aec1372ddc6b6b684ac160ffca916403e1fa6c5a35d06f17`。

## 第一次使用

1. **旧固件下 Fn + 0 会清除当前蓝牙绑定，Fn + 小数点会清空所有绑定。请等刷完新版再测试四模快捷键。** 确认是本项目的 EC34，备份可用的旧 UF2，准备另一把键盘操作电脑。先熟悉原板的硬件复位引导方法。用 USB 数据线连接 EC34。
2. 按 **Fn + 小键盘 5** 进入原引导盘。只复制一次 `EC34-4in1.uf2`，等待自动重启。不要刷写罗技接收器，不要清空原配对或格式化引导盘。
3. 按 **Fn + 0** 验证有线输入。打开解压目录中的 `EC34.html`，按页面提示测试松键、漏键和重复输入。
4. 用下表切换。先松开其他键，按住 Fn，再按下并松开小键盘数字，最后松开 Fn。**进入或离开优联会暂时重启，等几秒即可。** 其他模式直接切换。成功选择后断电记忆。

## Fn 快捷键

Fn 在顶行左起第二个。这里的数字都是小键盘上的实体键。

| 组合键 | 作用 |
| --- | --- |
| **Fn + 0** | 仅 USB |
| **Fn + 1 / 2 / 3** | 普通蓝牙 1、2、3，空槽可在操作系统中配对 |
| **Fn + 4** | 选择 Bolt 实验槽 4。短按可在空槽重开两分钟限时发现 |
| **Fn + 5** | 进入 UF2 引导盘 |
| **Fn + 6** | 切到优联并查找已保存的接收器 |
| **Fn + 8** | 恢复原 ZMK 的 USB / 普通蓝牙自动选择 |
| **优联模式下长按 Fn + 9 三秒** | 启动首次优联配对，约 30 秒有效 |

为保护现有绑定，此版取消了原来的 Fn + 0 和 Fn + 小数点清除配对快捷键。第四槽如已有普通蓝牙绑定，固件会拒绝覆盖。

## 连接接收器

日常使用优联按 **Fn + 6** 即可。只有第一次配对或确实要更换接收器时才长按 Fn + 9。四模版下若切到 Bolt 后无法输入，按 Fn + 0 回到 USB，或按 Fn + 1 回到已绑定的普通蓝牙第 1 槽。无需删除其他配对。

**Bolt（绿色标志，仅限实验）**　请预留未使用的测试接收器。失败可能留下无法读取的新槽位。已绑定时不要重复配对。　打开 [Logi Web Connect](https://logiwebconnect.com/) 或 Logi Options+，选择对应接收器并添加设备。按 Fn + 4，松开 Fn。若搜索超时，在电脑端重新添加设备，再按一次 Fn + 4 重开广播。若界面发现 EC34 并显示六位码，等状态灯快闪或状态中出现 `waiting=1`，在 EC34 上直接按六个数字，再按小键盘 Enter。0–9 都能输入，前导零要保留，Num Lock 不影响配对。退格或 Delete 清空本轮数字，Esc 取消。[罗技配对码说明](https://hub.sync.logitech.com/mx-anywhere-3/post/logi-bolt-mice-keyboards-and-combos-connection-and-security-information-JNL4B0y7w0M8TGV)

**优联（橙色标志）**　先按 Fn + 6 并等重启完成。让接收器进入添加设备状态，再同时按住 Fn + 9 三秒，灯快闪后松开。已配对时只需 Fn + 6。重新配对成功会替换键盘保存的优联记录。

**确认输入来自接收器**　让数据线保持连接，打开离线测试页并试按按键。只拔掉接收器，输入应停止，重新插入后应恢复。再验证断电重连。强制无线模式会保留 USB 诊断串口，不向 USB 主机转发正常无线按键。

## 排查与回退

在解压后的试刷包目录打开 PowerShell。先运行前两行，通过拔插键盘确认串口号。示例中的 COM7 需换成实际值。Bolt 只在蓝牙程序下查询，Unifying 和 Diagnostics 只在优联程序下查询。

```powershell
.\check-dongles.ps1
.\read-status.ps1 -List
.\read-status.ps1 -Mode Four -Port COM7
.\read-status.ps1 -Mode Bolt -Port COM7
.\read-status.ps1 -Mode Unifying -Port COM7
.\read-status.ps1 -Mode Diagnostics -Port COM7
```

遇到异常先按 Fn + 0 回 USB。若要回退，按 Fn + 5 再复制保留的旧 UF2。应用无法启动时用板上原有硬件复位方式进入引导盘。报告问题时附接收器型号、当前模式及状态行即可，**请不要提交配对码、密钥或闪存转储**。

## 源码与测试

- [实验版构建步骤](BUILD-experiment.md) · [基础环境](README-build.md) · [构建脚本](receiver-dev/four/build.py) · [固件结构和测试细节](receiver-dev/four/README.md)
- [模式切换](receiver-dev/four/common/modes.c) · [启动入口](receiver-dev/four/selector/selector.c) · [蓝牙与 Bolt](receiver-dev/four/ble) · [优联](receiver-dev/four/uni)
- [第十二版离线检查](TESTS-12.txt) · [第五版离线测试记录](receiver-dev/four/tests.log) · [组件来源与许可](NOTICE.md)

四模固件不含校准改动。暂未验证软件管理、Flow 或 Craft 型号识别，不承诺这些功能。
