# 优联配对存储离线测试

从 `receiver-dev/unifying` 目录运行以下命令。

```powershell
python -B tests/storage/run.py
```

Windows 默认使用 `../tools/hostcc/ziglang/zig.exe`。其他环境可使用系统的 `cc`，也可以传入编译器，例如 `python3 -B tests/storage/run.py clang` 或 `python3 -B tests/storage/run.py zig cc`。测试在临时目录编译可执行文件，使用 Python 3 和 C11 编译器，无需连接键盘或接收器。

测试直接包含固件中的 `../four/uni/config/tako_drivers/receiver/storage.c`，仅将 Zephyr Settings、原子操作和 CRC 接口替换为本地实现。所有配对数据均为内存中的测试值。

- 检查启动完成标志、空记录、连续重启以及每次预留 8192 个计数值后从下一个区间开始的行为。
- 检查 36 字节记录中每个字节单独翻转一位、长度错误、CRC 正确但版本不符、短读和读取失败。加载失败时，调用方原有的输出值必须保持不变。
- 模拟空间不足、写入未生效、只写入一半、写完后报错、回读失败。未通过回读的写入不得返回可用区间。重启时如果记录完整则跳过已保存的区间，若记录损坏则拒绝加载，之后可通过重新配对替换。
- 检查最后一个完整区间以及超出 32 位范围的请求。溢出必须在写入前被拒绝。
- 只允许写入 `ec34u/slot`，检查蓝牙配对、蓝牙配置、静电容和其他设置的模拟记录保持原样。

成功时会输出 `PASS: storage restart, integrity, write recovery, overflow and settings isolation`。测试覆盖应用层读写和错误处理。实际闪存的掉电一致性、存储分区布局、Zephyr 后端行为、设备配对和重连仍需实机验证。
