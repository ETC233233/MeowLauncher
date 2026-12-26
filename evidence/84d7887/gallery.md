# MeowLauncher 1.0.0 Beta — 全量 Windows 实机验收图库

**当前候选 `1.0.0-01226-26`、精确产品提交 `84d7887846d6794e6198e4f1f55e842d14ca533c`。**  
[Actions run #26](https://github.com/ETC233233/MeowLauncher/actions/runs/51959583638) · [当前候选总体报告](README.md) · [Beta 原始报告](beta-public/report.json) · [源代码入口索引](beta-public/source-index.json) · [原图 SHA-256 校验清单](BETA-GALLERY-SHA256SUMS.txt) · [原始完整 Artifact](https://github.com/ETC233233/MeowLauncher/actions/runs/51959583638/artifacts/17917010797)

- 全部五个必需 CI job 通过，Windows Python 后端测试 115/115；可选启动探针跳过。
- 当前图库包含 Windows Server 2025 真实 WinUI Beta 发布候选实拍的 **全部 64 张原始 PNG**，按 UI 驱动执行顺序展示。67 条定义路线中 64 条捕获成功、3 条缺少前置条件、0 条失败；所有 PNG 均校验原始报告的 SHA-256 和尺寸，并通阅目视确认。
- 此次另有 Windows 2025 Review 公网 64/67、Windows 2022 Review 离线 59/67。三通道合计 187 次实拍、14 条前置缺失、0 条失败，[原始证据及限制](README.md)。
- 旧 [run #25 的全量图库](../4c90cb8/gallery.md) 保留作历史记录；不要将其中旧候选或 Java 后端失败状态与本次绿色候选混淆。

## 验收边界

本次为候选、非正式发布，未验证真实管理员 UAC 授权、外部 Java CDN 下载、微软正版账号及在线社交、真正安装/启动 Minecraft 或真实游戏世界、生产签名安装器及已安装版本升级、完整消费者 GPU/DPI/无障碍组合。Windows JDK 17 本地实际运行时自定义目录测试通过，不代表所有系统安装方法已通过真实 UAC。Doctor 延后提供，Beta 页面内无入口。图片仅含 CI 生成测试账号/临时路径、合成 fixture 与只读公开目录内容；测试截图与日志不是实际游戏记录。源代码索引中的额外动作不等于已经实测过。

## 67 条路线索引

| 路线 | 状态 | 原图或限制 |
|---|---|---|
| `oobe-welcome` | captured | [PNG](beta-public/images/oobe-welcome.png) |
| `oobe-appearance` | captured | [PNG](beta-public/images/oobe-appearance.png) |
| `oobe-account` | captured | [PNG](beta-public/images/oobe-account.png) |
| `oobe-directory` | captured | [PNG](beta-public/images/oobe-directory.png) |
| `oobe-updates` | captured | [PNG](beta-public/images/oobe-updates.png) |
| `oobe-summary` | captured | [PNG](beta-public/images/oobe-summary.png) |
| `home` | captured | [PNG](beta-public/images/home.png) |
| `home-clean` | captured | [PNG](beta-public/images/home-clean.png) |
| `home-widgets` | captured | [PNG](beta-public/images/home-widgets.png) |
| `home-edit` | captured | [PNG](beta-public/images/home-edit.png) — 通过真实物理指针进入和完成布局编辑；本次未证明每个尺寸和拖动组合。 |
| `home-widget-resize` | prerequisite-absent | Hosted work area has no room for an observable larger window |
| `home-widget-reentry` | captured | [PNG](beta-public/images/home-widget-reentry.png) |
| `get-download` | captured | [PNG](beta-public/images/get-download.png) — 真实 Mojang 公共版本目录。 |
| `get-snapshots` | captured | [PNG](beta-public/images/get-snapshots.png) |
| `get-historical` | captured | [PNG](beta-public/images/get-historical.png) |
| `version-detail` | captured | [PNG](beta-public/images/version-detail.png) |
| `version-detail-invalid-name` | captured | [PNG](beta-public/images/version-detail-invalid-name.png) |
| `get-online` | captured | [PNG](beta-public/images/get-online.png) |
| `online-source-menu` | captured | [PNG](beta-public/images/online-source-menu.png) — 应用所属独立菜单窗口的原始截图，不是全屏截图。 |
| `online-mods` | captured | [PNG](beta-public/images/online-mods.png) |
| `online-resourcepacks` | captured | [PNG](beta-public/images/online-resourcepacks.png) |
| `online-shaders` | captured | [PNG](beta-public/images/online-shaders.png) |
| `online-datapacks` | captured | [PNG](beta-public/images/online-datapacks.png) — 真实公开服务终态为空。 |
| `online-modpacks` | captured | [PNG](beta-public/images/online-modpacks.png) |
| `online-project-detail` | captured | [PNG](beta-public/images/online-project-detail.png) |
| `instance-mods` | captured | [PNG](beta-public/images/instance-mods.png) |
| `instance-enabled-mods` | prerequisite-absent | No installed enabled mod. |
| `instance-disabled-mods` | prerequisite-absent | No installed disabled mod. |
| `instance-resourcepacks` | captured | [PNG](beta-public/images/instance-resourcepacks.png) |
| `instance-shaders` | captured | [PNG](beta-public/images/instance-shaders.png) |
| `instance-worlds` | captured | [PNG](beta-public/images/instance-worlds.png) |
| `instance-screenshots` | captured | [PNG](beta-public/images/instance-screenshots.png) |
| `versions` | captured | [PNG](beta-public/images/versions.png) |
| `settings-general` | captured | [PNG](beta-public/images/settings-general.png) |
| `settings-appearance` | captured | [PNG](beta-public/images/settings-appearance.png) |
| `settings-game` | captured | [PNG](beta-public/images/settings-game.png) |
| `java-manager` | captured | [PNG](beta-public/images/java-manager.png) |
| `java-install-system-choice` | captured | [PNG](beta-public/images/java-install-system-choice.png) — 系统默认目录，需要管理员权限。只验证选择界面，未触发提权或下载。 |
| `java-install-custom-choice` | captured | [PNG](beta-public/images/java-install-custom-choice.png) — 用户自行选择可写目录。选择后主按钮变为「选择文件夹…」，本次取消，未触发下载。 |
| `settings-network` | captured | [PNG](beta-public/images/settings-network.png) |
| `settings-about` | captured | [PNG](beta-public/images/settings-about.png) |
| `fixture-versions` | captured | [PNG](beta-public/images/fixture-versions.png) |
| `fixture-nested-row` | captured | [PNG](beta-public/images/fixture-nested-row.png) — 嵌套结构被标记为错误实例：红色告警/「嵌套目录」，内层实例未导入。 |
| `fixture-nested-hint` | captured | [PNG](beta-public/images/fixture-nested-hint.png) — 点击只提示移动外层文件夹并在实例管理手动添加内层 .minecraft，不读取实例详情。 |
| `fixture-version-details` | captured | [PNG](beta-public/images/fixture-version-details.png) — 独立正常测试实例详情。 |
| `fixture-rename-dialog` | captured | [PNG](beta-public/images/fixture-rename-dialog.png) — 重命名确认框，测试中取消。 |
| `fixture-archive-dialog` | captured | [PNG](beta-public/images/fixture-archive-dialog.png) — 归档确认框，测试中取消。 |
| `fixture-game-log` | captured | [PNG](beta-public/images/fixture-game-log.png) — CI 合成测试日志，不是真实玩家日志。 |
| `fixture-mods` | captured | [PNG](beta-public/images/fixture-mods.png) |
| `fixture-enabled-mods` | captured | [PNG](beta-public/images/fixture-enabled-mods.png) |
| `fixture-disabled-mods` | captured | [PNG](beta-public/images/fixture-disabled-mods.png) |
| `fixture-resourcepacks` | captured | [PNG](beta-public/images/fixture-resourcepacks.png) |
| `fixture-shaders` | captured | [PNG](beta-public/images/fixture-shaders.png) |
| `fixture-worlds` | captured | [PNG](beta-public/images/fixture-worlds.png) |
| `fixture-screenshots` | captured | [PNG](beta-public/images/fixture-screenshots.png) — 标注为非游戏画面的测试占位文件。 |
| `public-failed-launch-doctor-absent` | captured | [PNG](beta-public/images/public-failed-launch-doctor-absent.png) — 未登录账户故意触发 ACCOUNT-SIGNIN 启动失败，Beta 中无 Doctor 入口；不是成功启动游戏。 |
| `account` | captured | [PNG](beta-public/images/account.png) |
| `account-menu` | captured | [PNG](beta-public/images/account-menu.png) — 应用所属菜单弹窗原图。 |
| `account-offline-dialog` | captured | [PNG](beta-public/images/account-offline-dialog.png) |
| `account-offline` | captured | [PNG](beta-public/images/account-offline.png) — 临时测试离线账户 MeowGuest，UUID 为生成的测试数据。 |
| `account-offline-skin` | captured | [PNG](beta-public/images/account-offline-skin.png) — WebView2 实际本地 3D 渲染已确认；不代表所有 GPU 或交互均认证。 |
| `global-search` | captured | [PNG](beta-public/images/global-search.png) |
| `task-island` | captured | [PNG](beta-public/images/task-island.png) |
| `tasks` | captured | [PNG](beta-public/images/tasks.png) |
| `notifications` | captured | [PNG](beta-public/images/notifications.png) |
| `settings-appearance-reset-dialog` | captured | [PNG](beta-public/images/settings-appearance-reset-dialog.png) — 仅打开并取消重置外观确认框。 |
| `settings-reset-dialog` | captured | [PNG](beta-public/images/settings-reset-dialog.png) — 仅打开并取消重置设置确认框。 |

## 全量图库（64 张）

### oobe-welcome

![oobe-welcome](beta-public/images/oobe-welcome.png)

### oobe-appearance

![oobe-appearance](beta-public/images/oobe-appearance.png)

### oobe-account

![oobe-account](beta-public/images/oobe-account.png)

### oobe-directory

![oobe-directory](beta-public/images/oobe-directory.png)

### oobe-updates

![oobe-updates](beta-public/images/oobe-updates.png)

### oobe-summary

![oobe-summary](beta-public/images/oobe-summary.png)

### home

![home](beta-public/images/home.png)

### home-clean

![home-clean](beta-public/images/home-clean.png)

### home-widgets

![home-widgets](beta-public/images/home-widgets.png)

### home-edit

通过真实物理指针进入和完成布局编辑；本次未证明每个尺寸和拖动组合。

![home-edit](beta-public/images/home-edit.png)

### home-widget-reentry

![home-widget-reentry](beta-public/images/home-widget-reentry.png)

### get-download

真实 Mojang 公共版本目录。

![get-download](beta-public/images/get-download.png)

### get-snapshots

![get-snapshots](beta-public/images/get-snapshots.png)

### get-historical

![get-historical](beta-public/images/get-historical.png)

### version-detail

![version-detail](beta-public/images/version-detail.png)

### version-detail-invalid-name

![version-detail-invalid-name](beta-public/images/version-detail-invalid-name.png)

### get-online

![get-online](beta-public/images/get-online.png)

### online-source-menu

应用所属独立菜单窗口的原始截图，不是全屏截图。

![online-source-menu](beta-public/images/online-source-menu.png)

### online-mods

![online-mods](beta-public/images/online-mods.png)

### online-resourcepacks

![online-resourcepacks](beta-public/images/online-resourcepacks.png)

### online-shaders

![online-shaders](beta-public/images/online-shaders.png)

### online-datapacks

真实公开服务终态为空。

![online-datapacks](beta-public/images/online-datapacks.png)

### online-modpacks

![online-modpacks](beta-public/images/online-modpacks.png)

### online-project-detail

![online-project-detail](beta-public/images/online-project-detail.png)

### instance-mods

![instance-mods](beta-public/images/instance-mods.png)

### instance-resourcepacks

![instance-resourcepacks](beta-public/images/instance-resourcepacks.png)

### instance-shaders

![instance-shaders](beta-public/images/instance-shaders.png)

### instance-worlds

![instance-worlds](beta-public/images/instance-worlds.png)

### instance-screenshots

![instance-screenshots](beta-public/images/instance-screenshots.png)

### versions

![versions](beta-public/images/versions.png)

### settings-general

![settings-general](beta-public/images/settings-general.png)

### settings-appearance

![settings-appearance](beta-public/images/settings-appearance.png)

### settings-game

![settings-game](beta-public/images/settings-game.png)

### java-manager

![java-manager](beta-public/images/java-manager.png)

### java-install-system-choice

系统默认目录，需要管理员权限。只验证选择界面，未触发提权或下载。

![java-install-system-choice](beta-public/images/java-install-system-choice.png)

### java-install-custom-choice

用户自行选择可写目录。选择后主按钮变为「选择文件夹…」，本次取消，未触发下载。

![java-install-custom-choice](beta-public/images/java-install-custom-choice.png)

### settings-network

![settings-network](beta-public/images/settings-network.png)

### settings-about

![settings-about](beta-public/images/settings-about.png)

### fixture-versions

![fixture-versions](beta-public/images/fixture-versions.png)

### fixture-nested-row

嵌套结构被标记为错误实例：红色告警/「嵌套目录」，内层实例未导入。

![fixture-nested-row](beta-public/images/fixture-nested-row.png)

### fixture-nested-hint

点击只提示移动外层文件夹并在实例管理手动添加内层 .minecraft，不读取实例详情。

![fixture-nested-hint](beta-public/images/fixture-nested-hint.png)

### fixture-version-details

独立正常测试实例详情。

![fixture-version-details](beta-public/images/fixture-version-details.png)

### fixture-rename-dialog

重命名确认框，测试中取消。

![fixture-rename-dialog](beta-public/images/fixture-rename-dialog.png)

### fixture-archive-dialog

归档确认框，测试中取消。

![fixture-archive-dialog](beta-public/images/fixture-archive-dialog.png)

### fixture-game-log

CI 合成测试日志，不是真实玩家日志。

![fixture-game-log](beta-public/images/fixture-game-log.png)

### fixture-mods

![fixture-mods](beta-public/images/fixture-mods.png)

### fixture-enabled-mods

![fixture-enabled-mods](beta-public/images/fixture-enabled-mods.png)

### fixture-disabled-mods

![fixture-disabled-mods](beta-public/images/fixture-disabled-mods.png)

### fixture-resourcepacks

![fixture-resourcepacks](beta-public/images/fixture-resourcepacks.png)

### fixture-shaders

![fixture-shaders](beta-public/images/fixture-shaders.png)

### fixture-worlds

![fixture-worlds](beta-public/images/fixture-worlds.png)

### fixture-screenshots

标注为非游戏画面的测试占位文件。

![fixture-screenshots](beta-public/images/fixture-screenshots.png)

### public-failed-launch-doctor-absent

未登录账户故意触发 ACCOUNT-SIGNIN 启动失败，Beta 中无 Doctor 入口；不是成功启动游戏。

![public-failed-launch-doctor-absent](beta-public/images/public-failed-launch-doctor-absent.png)

### account

![account](beta-public/images/account.png)

### account-menu

应用所属菜单弹窗原图。

![account-menu](beta-public/images/account-menu.png)

### account-offline-dialog

![account-offline-dialog](beta-public/images/account-offline-dialog.png)

### account-offline

临时测试离线账户 MeowGuest，UUID 为生成的测试数据。

![account-offline](beta-public/images/account-offline.png)

### account-offline-skin

WebView2 实际本地 3D 渲染已确认；不代表所有 GPU 或交互均认证。

![account-offline-skin](beta-public/images/account-offline-skin.png)

### global-search

![global-search](beta-public/images/global-search.png)

### task-island

![task-island](beta-public/images/task-island.png)

### tasks

![tasks](beta-public/images/tasks.png)

### notifications

![notifications](beta-public/images/notifications.png)

### settings-appearance-reset-dialog

仅打开并取消重置外观确认框。

![settings-appearance-reset-dialog](beta-public/images/settings-appearance-reset-dialog.png)

### settings-reset-dialog

仅打开并取消重置设置确认框。

![settings-reset-dialog](beta-public/images/settings-reset-dialog.png)
