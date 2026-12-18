# 构建 EC34 四模固件

## 在 GitHub 上构建

在仓库的 [Actions](https://github.com/chandler5314/ec34-4in1/actions/workflows/ec34.yml) 中选择 **Build EC34**，点击 **Run workflow**，选择 `main` 编译 V21.2，或选择 `backup-v19` 复现原始 V19。绿色通过后，在该次运行的 Artifacts 下载 **EC34-4in1**。解压后只刷完整的 `EC34-4in1.uf2`。构建不会写入键盘。V21.2 的 ZIP 内含按键速查、离线键位图和 A4 背贴 PDF。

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
