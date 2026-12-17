# EC34 四模应用

请使用[仓库根目录的构建入口](../../README-build.md)。此目录中的 build.py 负责中间步骤。

- [selector](selector) 在开机时检查两份应用的 CRC 并选择启动镜像。
- [common](common) 负责模式切换和断电记忆。USB、普通蓝牙和 Bolt 共用一个应用。切入或离开优联时会重启并切换应用。
- [ble](ble) 和 [uni](uni) 保存两套基础键位和板级配置。最终链接还使用[应用修改](../../ec34-review/gatt-private)及[优联逻辑](../../ec34-review/uni-review-13)。
- [package.py](package.py) 检查合并镜像、分区边界、扫描配置和键位。只有通过检查的合并 UF2 可供刷写。
