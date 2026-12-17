# EC34 四模键盘 · 第十九版

[四模固件包](firmware/EC34-4in1.zip) · [合并 UF2](firmware/EC34-4in1.uf2) · [按键速查](firmware/README.md) · [构建步骤](BUILD-experiment.md)

Fn + 0 查询模式，1 优联，2 Bolt，3 USB，4–6 普通蓝牙。切入或离开优联时会重启。日常切换只需短按。首次刷入前请按原固件的方式进入引导盘。

第十九版进入引导盘时，接好数据线，先按住 Fn 和小键盘 Enter，再加右下角小数点。三键持续 2 秒。请勿单独长按 Fn + 小数点，后者是普通蓝牙单槽清除手势。

请使用完整构建入口 `ec34-review/gatt-private/build19.py`，仅刷入合并四模镜像。解压固件包后可以打开 EC34.html 打印键位图。

[离线测试](TESTS-19.txt) · [验证范围](RESULTS.md)
