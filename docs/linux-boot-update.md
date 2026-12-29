在本 fork 推送 `linux` 后，[Linux checks](https://github.com/wu5bocheng/AhabAssistantLimbusCompany/actions/workflows/linux-checks.yaml) 会检查代码，并运行 Linux 桌面、云机控制和 Discord 面板的测试。只有通过全部检查的推送才会快进 `deploy/linux`。Pull Request 和手动运行只做测试。测试不访问实际 AWS 或 Discord，也不会启动云机。上游的 **CI Build** 是单独的 Windows 打包流程。

已接入的 Linux 主机每次开机、AALC 启动前读取 `deploy/linux`。正在运行的任务和单独重启 AALC 都不会触发更新。部署分支不可达时使用本机已验证的版本。工作区有编辑、提交不是快进或 Python 依赖有变化时保留当前版本，并在日志中记录原因。

为新主机接入时，将 [脚本](../scripts/update_linux_release.sh) 安装到 `/usr/local/libexec/aalc-update-linux-release`，将 [一次性服务](../scripts/systemd/aalc-lab-release.service) 安装到 `/etc/systemd/system/`，将 [启动依赖](../scripts/systemd/15-tested-linux-release.conf) 安装到 `/etc/systemd/system/aalc-lab-app.service.d/`。安装到运行中的主机时，在重载 systemd 配置之前，在 `/etc/aalc-lab-release/skip-boot-id` 记录当前系统 boot ID。可在 `/etc/aalc-lab-release/queued-sha` 放入已经审核且存在于本机 Git 的提交 SHA，供下次开机或离线启动使用。

Free Trial 2 上可以用 `journalctl -u aalc-lab-release.service -b` 查看本次启动选择的提交。正常回退通过在 `linux` 上提交 revert，经测试后在下一次启动生效。

空闲时可在云机 AALC 目录执行 `.venv/bin/python main.py xp-only 10`（只刷 10 次经验本）
或 `.venv/bin/python main.py thread-only 3`（只刷 3 次纽本）。次数为 1–99；
使用日常选队设置，不改变日常次数、不换体、不扫荡。确认胜利后才进入下一次，
遇到失败或未核实的结算会保留现场。每次日志含副本、关卡等级、队伍、结果与截图路径，
截图保存在配置旁的 `lux-evidence/`。旧版日常计数保留占用次数，作为未核实显示。

「日常任务 → 常规 → 沿用镜牢编队和出战顺序」同时适用于日常和单独刷本。
开启后，从镜牢队列里读取当前难度第一个可用的队伍，沿用其游戏内编队编号与出战顺序。
修改镜牢队伍设置后会同步生效；刷本不会轮转镜牢队列。如果关卡限制人数，只选出战顺序靠前的成员。

## 镜牢 Boss 退出诊断

镜牢退出、战败、识别耗尽与战斗超时会记录原因和楼层，触发画面保存在
`logs/mirror-failures/`（最多保留最近 40 张）。战斗硬超时保持不变。
云机个人配置由 `deploy/limbus-remote/host/task-profile.json` 管理。修改其中的字段路径和值，推送 `linux`，通过 Linux checks 后自动进入 `deploy/linux`，下次云机开机、AALC 启动前应用。仅管理已接入启动更新服务的 `/opt/aalc-lab/source` 云机，其他 Linux/Windows 用户不受影响。

配置只更新清单中已存在且类型一致的标量字段（列表索引从 0 开始），不覆盖完整 `config.yaml`，不上传本机配置、账密、队伍历史或日常次数记录。当前补丁只包含「战斗直至全灭」和 Team 1 第五层商店。周加成、换体次数和其他楼层不变。

每个配置补丁内容只应用一次，成功后将 SHA-256 写入本机忽略文件 `config.yaml.managed-profile.sha256`。手动修改不被同一补丁重复覆盖；再次更改补丁内容后才会应用。路径/类型不匹配时不写配置且启动报告错误。开机时 GitHub 不可达仍按已下载并验证的版本运行。云机关机期间无需开机或调用 SSM，CI 不持有 AWS 凭据。
