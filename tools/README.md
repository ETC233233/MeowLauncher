# MeowLauncher / tools

对使用者有价值、能独立跑的自检工具：

| 文件 | 用途 |
| --- | --- |
| `selfcheck_backend.py` | 后端联调自检：给一个版本号（如 `python tools/selfcheck_backend.py 26.3`），逐项检查版本解析、资源索引、库文件、启动参数，全 PASS 才算后端可用 |
| `dl_selftest.py` | 下载器自检：并发分块、断点续传、校验与失败重试的端到端验证 |
| `doctor_selftest.py` | 用临时目录、合成日志和 JAR 测试实例诊断、加载器兼容性与必需依赖，无需游戏或账户 |
| `horizon_selftest.py` | 离线测试 Horizon 下载回退、完整性校验、安装及启动参数 |
| `install_progress_selftest.py` | 安装进度与阶段切换 |
| `launch_cache_selftest.py` | 启动校验与版本名称缓存 |
| `running_selftest.py` | Windows 游戏进程身份与多目录隔离 |

## Meow Doctor

在「实例」页点击 **Meow Doctor** 检查当前实例。启动失败后也可以从「任务」中的失败记录打开，此时仅分析修改时间处于该次启动到失败之间的日志。两种入口都检查**当前**的 Mod 文件。重新检查不会安装、启用或删除 Mod。

从仓库根目录通过 PowerShell 复现检查（推荐 Python 3.11 以上，含读取 Forge 与 NeoForge 配置所需的 `tomllib`）：

```powershell
$env:MEOW_MC_DIR = 'D:\Games\.minecraft'
python -X utf8 MeowLauncher.WinUI/Backend/sidecar.py --doctor '我的实例'
```

- 遵循实例隔离设置。未隔离时多个实例共用游戏日志和 Mod。Horizon 按其实际启动目录检查。
- 从可用的游戏日志、启动日志、崩溃报告中选最近的一份，读最多 1 MiB。Java 启动日志需有匹配游戏目录的启动标记。复制的摘要包含 Mod 文件名、依赖和建议，不含原始日志。
- 识别 Fabric、Quilt、Forge、NeoForge 的常见必需依赖，以及 Fabric / Quilt 的 `breaks` 和 NeoForge 的 `incompatible` 声明。检查简单数字版本、末尾通配符和 Maven 单区间。复杂条件、兼容桥、动态注入、旧格式及过大或损坏的内嵌依赖可能导致漏报或误报。以加载器实际结果为准。
- 返回的 `total` 是线索总数，`findings` 最多列出 100 条。`skipped` 是未完整识别的已启用 JAR 数。没有命中规则也不能保证游戏能启动。

构建、截图、发版用的本机脚本（`guard.py`、`shot_page.py`、`meowlock.py`、`prefs_guard.py`、`promote.ps1` 等）写死了本机路径与流程，不随仓库发布，见 `.gitignore`。
