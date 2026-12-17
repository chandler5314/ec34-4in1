# Windows 本地构建 EC34 四模固件

适用 Windows x64。参考环境为 Python 3.13.9 x64，带 pip，以及 7-Zip。将源码解压到短路径，例如 `D:\EC34`。项目根目录应同时包含 `setup_env.py`、`receiver-dev\four\build.py`、`ec34-review\v2-source\config` 和 `firmware`。保留源码原始换行，使用 Git 时建议关闭自动转 CRLF。

### 1. 准备 SDK

从 [Zephyr SDK 0.17.0 发布页](https://github.com/zephyrproject-rtos/sdk-ng/releases/tag/v0.17.0) 下载以下两个文件，保持原名放进同一目录，例如 `D:\sdk017`。脚本先对照官方 [sha256.sum](https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v0.17.0/sha256.sum) 中的固定值验证两个完整压缩包，再通过 7-Zip 解压。

| 下载 | SHA-256 |
| --- | --- |
| [Windows x64 minimal](https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v0.17.0/zephyr-sdk-0.17.0_windows-x86_64_minimal.7z) | `a2a308dc98c1c688a8e1eee44418ff67a55f920d5f61b6f8348a37feec330a9a` |
| [ARM Zephyr EABI](https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v0.17.0/toolchain_windows-x86_64_arm-zephyr-eabi.7z) | `828e7361164cbc2f1711c891d88aa0d7d0073b294287422543b0711b4a513174` |

### 2. 安装并检查

从项目根目录在新的 PowerShell 会话执行下列命令。确保没有指向其他工程的 `ZEPHYR_SDK_INSTALL_DIR`、`EC34_BUILD_ENV`、`EC34_TOOLS` 或 `PYTHONPATH`。如 7-Zip 安装在自定义位置，在第一条命令结尾增加 `--sevenzip 'D:\Tools\7-Zip\7z.exe'`。

```powershell
python -B .\setup_env.py --install --sdk-archives D:\sdk017
if ($LASTEXITCODE -ne 0) { throw '依赖准备失败' }
python -B .\setup_env.py --check
if ($LASTEXITCODE -ne 0) { throw '依赖校验失败' }
```

安装步骤需要访问 GitHub codeload 和 PyPI。脚本只添加缺失的依赖目录，不覆盖已有目录，不全局注册 SDK。ZMK `ed56d81d`、Zephyr `10ba6d0c`、六个模块、交叉编译工具和 Python 依赖位于 `ec34-review/build-env`。模拟器 Unicorn 2.1.4 放在 `receiver-dev/bolt/testdeps`，主机 C 测试用的 Zig 0.13.0 放在 `receiver-dev/tools/hostcc`。

无参数或 `--check` 仅离线检查。上游源码按完整提交固定，检查关键文件哈希、模块集合、工具版本和关键可执行文件。此检查不覆盖每一个源码文件或所有 PyPI 压缩包。已有依赖不匹配时请在新的短路径重新展开项目，保留原目录供比对。

### 3. 构建并测试

```powershell
python -B .\receiver-dev\four\build.py
if ($LASTEXITCODE -ne 0) { throw '构建或测试失败' }
Get-FileHash .\receiver-dev\four\EC34-4in1\EC34-4in1.uf2 -Algorithm SHA256
```

构建会执行选择程序、键盘、存储和切换测试。查看 `receiver-dev/four/tests.log` 及输出目录的 `checks.json`。仅合并后的 `EC34-4in1.uf2` 可作为测试固件，禁止单独刷入 `ble/build` 或 `uni/build` 里的内部镜像。步骤不会自动刷写设备。模拟结果不能替代真机配对、重连和按键验证。

已对原工作区运行离线环境检查。尚未在全新 Windows 机器上完成联网安装到构建的完整复测，无法保证不同路径或工具环境会产生逐字节相同的固件。
