# 第十八版四模固件的 Windows 离线构建

在新的短路径目录中使用完整仓库。建议关闭 Git 自动换行转换，保留 LF。构建目录的路径不能包含空格、分号或美元符号。请保留旧版构建目录，以便比对或回退。

### 准备本地环境

使用 Windows x64、Python 3.13 x64 和 Zephyr SDK 0.17.0。详细的版本、归档文件校验值和首次安装步骤见[基础构建说明](README-build.md)。只需要完成其中的环境准备，不必先生成第五版固件。

如果目标机离线，请把已按基础说明准备好的以下三个依赖目录复制到新仓库的相同位置。只带 SDK 压缩包还缺 ZMK、Zephyr 源码、模块和测试工具。

| 仓库相对路径 | 内容 |
| --- | --- |
| `ec34-review/build-env/` | SDK、指定的 ZMK 和 Zephyr 源码、六个模块、CMake、Ninja 及 Python 依赖 |
| `receiver-dev/bolt/testdeps/` | Unicorn 2.1.4 |
| `receiver-dev/tools/hostcc/` | Zig 0.13.0 主机测试工具 |

无需搬运其他电脑的 CMake 缓存、`build`、`generated` 或内部镜像。使用新 PowerShell 窗口，切到仓库根目录。请保留 Python 断言，勿加 `-O` 或 `-OO`。

### 检查与构建

以下命令全程离线，无需插入键盘或接收器。第一条命令单独检查依赖。第二条命令包含相同检查，可直接运行。

```powershell
$builder = '.\ec34-review\gatt-private\build18.py'
python -B $builder --check
if ($LASTEXITCODE -ne 0) { throw '请先补齐本地依赖' }
python -B $builder --require-match
if ($LASTEXITCODE -ne 0) { throw '构建、测试或固件哈希核对失败，请检查日志' }
```

离线检查调用仓库的 `setup_env.py --check`，脚本末尾显示的第五版构建命令无需另行执行。第十八版入口会复用第五版配置和源码准备过程，仅在 BLE 的 `bolt.conf` 后追加 `privacy.conf`。其中启用 `CONFIG_BT_PRIVACY=y`、`CONFIG_BT_ID_MAX=2`。脚本随后在 `generated` 中生成改动的源文件，分别编译 BLE 和优联，再复用原有的启动选择程序和打包检查。

若要在不强制哈希相同的情况下研究不同工具链的结果，可去掉 `--require-match`。此时脚本仍会执行完整离线测试，哈希不同会显示警告。不要将与参考哈希不符的镜像视为已经实测的固件。

### 核对结果

```powershell
$out = '.\ec34-review\gatt-private\generated'
Get-FileHash "$out\EC34-4in1\EC34-4in1.uf2" -Algorithm SHA256
Get-Content "$out\EC34-4in1\checks.json"
Get-Content "$out\tests.log"
```

第十八版参考合并固件为 1,041,920 字节，SHA-256 为 `fe97e072f23b8cfb46298542bae94e2ff2810ea6780604cce2869c1bfe3de8a0`。ZIP 中还含说明、脚本和许可证，文件日期也会影响 ZIP 哈希，请以内部 UF2 为比对对象。

| 相对 `generated/` 的文件 | 用途 |
| --- | --- |
| `EC34-4in1/EC34-4in1.uf2` | 唯一可用于刷机的合并固件 |
| `EC34-4in1.zip` | 合并固件、说明、检查工具和许可证 |
| `EC34-4in1/checks.json` | 各镜像大小、各自哈希、地址和离线验证状态 |
| `tests.log` | 启动选择、ARM 模拟、无线逻辑及存储测试记录 |
| `build.log`、`uni.log` | BLE 和优联最后一次增量编译日志 |

发生错误时请先看终端输出。初次配置或编译日志在 `receiver-dev/four/ble/` 和 `receiver-dev/four/uni/`。构建不会自动刷机。切勿刷入 `ble/build`、`uni/build` 里的中间 UF2，也不要使用失败前残留的旧输出。一个工作目录同一时间只运行一份构建。回到第五版时请另开干净目录，避免沿用隐私配置缓存。

### 版本差异与验证范围

- 普通蓝牙槽继续使用原身份。空的第四槽在主动配对时才可创建第二身份，已有旧版绑定继续走原身份。脚本检查第十八版所需的 Kconfig、GATT 布局、安全等级、两种身份的选用、按键报告和优联重试等逻辑。
- 此版本保留本地第四槽修复动作。USB 已就绪且当前处于 USB 模式时，开机前两分钟内开始长按 Fn + 小键盘 0，持续 6 至 12 秒后松开，在额外保护条件满足时会清除键盘本地第四槽绑定。正常切 USB 只需短按。已能连接时请勿长按，构建和测试都无需执行此动作。接收器中已有的记录不会被这个本地动作删除。
- 离线测试只覆盖构建和模拟行为。自动生成的 `checks.json` 保留离线测试的标记。接收器发现、实际配对、断电回连与输入结果请以对应硬件的实测记录为准。
