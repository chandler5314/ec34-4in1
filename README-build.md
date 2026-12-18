# 构建 EC34 四模固件

V22.4 使用 Python 3.13.9 x64。初次执行 `python -B build.py --setup --require-match`，已有完整工具链时执行 `python -B build.py --require-match`。构建结束后整合包在 `dist/`，EC34 只需刷一次完整 UF2。构建脚本会逐字节比对生成的 UF2 和仓库里的发布文件。

## V22.4 排查入口

- 优联的按键报告、保活换频和断线重搜在 `ec34-review/uni-review-13/receiver.c`，ARM 回归用例在同目录的 `test_arm.py`。优联程序显示 `rev=224`，其余三种连接共用的程序仍为 `rev=222`。

- 电池采样在 `receiver-dev/four/common/battery22.h`。当前版本的 ZMK 分压驱动用 io-channel 数字选择实际 AIN。PCB 的 BATTERY_MONITOR 接 AIN5，分压电阻为 820 kΩ 与 2 MΩ。定时采样和 Fn + 7 都在系统工作队列执行，避开扫描中途插入电池转换。蓝牙上报仍用低优先级队列，优联仅按需采样。
- 闪灯在 `ec34-review/gatt-private/modes19.inc`，测试见 `receiver-dev/four/test_led19_elf.py`。更新背贴可使用 `tools/print_fn.py`，编译固件只需要已生成的 PDF。

- `ec34-review/gatt-private/arm22.py` 中的 `host221()` 在 ARM 模拟器中执行链接后的 Zephyr `deferred_work`。模拟连接和底层提交，核对 C548 的 `6 / 60 / 400`、相邻值、普通蓝牙三个槽、应用主动请求及调参计数。Zephyr 结构偏移或标志位变动会触发 `health22.py` 注入的编译期检查。

- `ec34-review/gatt-private/health22.py` 只在编译副本中接入监测、物理事件计时和 Zephyr 参数处理，原始依赖与优联不变。`health22.inc` 负责恢复和诊断命令，`event22.inc` 保留物理事件进入队列的时间。
- `tx21.inc` 和 `tx21_bridge.inc` 负责两类通知与慢速补发。`reconnect21.py` 包含初始广播窗口与 V22 的失败退避。重新编译会执行 `test_tx21.py`、`arm21.py`、`arm22.py` 等回归测试。可单独运行 `./receiver-dev/four/pnp-tests/test-read-status.ps1` 检验串口输出解析，不需要连接设备。
- 运行 `./firmware/read-status.ps1 -Mode Health -Port COM5` 只读查看连接状态。端口号以 `-List` 的结果为准。[指标和验证范围](RESULTS.md)。

完成构建后，可以在仓库根目录另跑优联短时干扰模拟。它使用本次编译生成的 ELF，无需连接实物或下载旧版固件。

```powershell
python -B tools/ab_recovery.py --new receiver-dev/four/uni/build/zephyr/zmk.elf
```

## 在 GitHub 上构建当前版或回退版

在仓库的 [Actions](https://github.com/chandler5314/ec34-4in1/actions/workflows/ec34.yml) 中选择 **Build EC34**，点击 **Run workflow**，按版本选择分支。

| 版本 | 分支 |
| --- | --- |
| V22.4 | `main` |
| V22.2 | [`backup-v22.2`](https://github.com/chandler5314/ec34-4in1/tree/backup-v22.2) |
| V22.1 | [`backup-v22.1`](https://github.com/chandler5314/ec34-4in1/tree/backup-v22.1) |
| V21.2 | `backup-v21.2` |
| V19 | `backup-v19` |

绿色通过后，在该次运行的 Artifacts 下载 **EC34-4in1**。解压后只刷完整的 `EC34-4in1.uf2`。构建不会写入键盘。V22.4 的 ZIP 已包含新的 A4 背贴、按键速查和离线键位图。

## 在 Windows 上构建

使用 Windows x64、Python 3.13 x64（带 pip）及 7-Zip。在新的短路径解压源码，路径不要含空格。首次运行需要访问 GitHub 和 PyPI。打开项目根目录执行

```powershell
python -B build.py --setup
```

脚本使用 [setup_env.py](setup_env.py) 指定的上游提交、工具版本和校验值，在当前目录准备依赖，依次编译、测试和合并固件。完成后取 `dist/EC34-4in1.uf2` 或 `dist/EC34-4in1.zip`。

以后在同一目录可直接执行 `python -B build.py`。若需比对当前分支的参考 UF2 的哈希，附加 `--require-match`。修改源码后文件哈希通常会变化。不要刷入单独的 BLE 或优联中间产物。

## 修改入口

- [USB、蓝牙与 Bolt 程序键位](receiver-dev/four/ble/config/boards/shields/tako/tako.keymap) 和 [优联程序键位](receiver-dev/four/uni/config/boards/shields/tako/tako.keymap) 需同步修改。
- [模式切换和分区](receiver-dev/four) 包含启动选择和存储代码。内部模式编号用于保留旧记录，不能直接当作 Fn 键号。
- [蓝牙和手势](ec34-review/gatt-private) 包含 Bolt 身份、按键报告、蓝灯、三键引导和普通蓝牙单槽清理。[优联](ec34-review/uni-review-13) 包含无线重试逻辑。
- [键位和合并检查](receiver-dev/four/package.py) 与 [切换测试](ec34-review/gatt-private/test_switch_v19.py) 应随键位同步更新。V21.2 在 `tx21.inc` 和 `tx21_bridge.inc` 实现 Bolt 队列，在 `reconnect21.py` 处理定向广播超时。故障测试见 `test_tx21.py`、`arm21.py` 和 `reconnect21.py`。主机模拟结果见构建控制台，详细集成测试输出位于 `dist/tests.log`。
