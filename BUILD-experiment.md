# 第十九版四模构建

适用 Windows x64。按 [基础构建说明](README-build.md) 安装固定版本工具和依赖。在路径短且不含空格的独立克隆目录操作，保留 LF、Python 断言以及足够的磁盘空间。先执行依赖检查，然后从仓库根目录运行第十九版入口。

```powershell
python -B .\setup_env.py --check
if ($LASTEXITCODE) { throw '依赖检查失败' }
python -B .\ec34-review\gatt-private\build19.py --require-match
if ($LASTEXITCODE) { throw '构建或校验失败，勿刷入' }
Get-FileHash .\ec34-review\gatt-private\generated\EC34-4in1\EC34-4in1.uf2 -Algorithm SHA256
```

仅完整运行上述入口才会包含新手势、灯效、专属 Bolt 身份、按键报告和优联优化。单独运行 `receiver-dev/four/build.py` 只生成中间版本。不要使用 BLE、优联各自的 UF2。脚本不自动连接硬件或刷机。

- 首次构建会分别建立两套基础程序，然后在 `ec34-review/gatt-private` 生成修改过的源文件并重新链接。队列容量为 12，普通蓝牙和 Bolt 使用两个本地身份。各输出模式的内部编号保持不变。
- 在 ARM 模拟器上检查两个镜像的三键引导、Fn + 0 灯效、三秒清理及错误恢复。再对合并镜像运行启动选择、按键、模式、接收器和存储测试。已完成链接时，可在原构建目录加 `--verify-only` 复测。
- 最终文件位于 `ec34-review/gatt-private/generated` 下面，包括 `EC34-4in1/EC34-4in1.uf2`、`EC34-4in1.zip` 和 `tests.log`。打包时间可能导致 ZIP 哈希变化，核对 UF2。
- 参考固件 SHA-256 为 `a08b265b5f751cf5521c851dcd2727dcd468c584692befea669ed619148ff0a9`。不同编译目录与工具版本可能导致差异，遇到不一致请核实原因。已在本机分别编译、重新链接并测试，用入口的复测选项重新验证了合并后的哈希。没有在第二台全新机器上重建。
- `checks.json` 只记录构建过程能验证的信息。实机结果见 [RESULTS.md](RESULTS.md)。清槽流程使用模拟记录验证，未清用户真实配对。
