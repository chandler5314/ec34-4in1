# EC34 四模实验版构建

适用 Windows x64 和仓库中固定的第五版源码。依照 [基础构建说明](README-build.md) 安装依赖，使用短且不含空格的路径，保留 LF 换行。从仓库根目录在 PowerShell 执行，使用普通 Python 模式并保留断言。

首次构建请先生成第五版并通过测试。若已在同一路径完成这一步，可直接运行下方实验版命令。

```powershell
python -B .\setup_env.py --check
if ($LASTEXITCODE -ne 0) { throw '基础环境检查失败' }
python -B .\receiver-dev\four\build.py
if ($LASTEXITCODE -ne 0) { throw '第五版构建或测试失败' }
```

实验版复用原有的 BLE 构建目录、优联镜像和选择程序。在同一目录中一次只构建一个版本。以下命令从 `gatt-reconnect` 构建，其他兼容版本可更换 `$trial` 的目录名。

```powershell
$trial = '.\ec34-review\gatt-reconnect'
foreach ($step in 'test_probe.py','build_probe.py','check.py','release_trial.py') {
    python -B (Join-Path $trial $step)
    if ($LASTEXITCODE -ne 0) { throw "$step 执行失败" }
}
Get-FileHash "$trial\generated\EC34-4in1\EC34-4in1.uf2" -Algorithm SHA256
Get-FileHash "$trial\generated\EC34-4in1.zip" -Algorithm SHA256
```

全部成功后，`generated` 目录中包含合并固件、ZIP、`tests.log` 和 `EC34-4in1/checks.json`。脚本会核对 ZIP 内的 `read-status.ps1` 与仓库根目录的 `firmware/read-status.ps1` 完全一致。如测试失败，不要使用上次遗留的输出。

实验版会更新 `receiver-dev/four/ble/build` 中的中间产物。若要恢复基础构建，执行 `python -B .\receiver-dev\four\build.py --resume`。构建不刷设备。刷机时仅使用合并后的 UF2。离线测试不能确认实际接收器的配对、回连和按键输入。
