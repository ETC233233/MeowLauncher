# 下载与安装流程

点击安装后，启动器先检查目录和版本信息，再并行下载游戏文件和所需组件。基础文件就绪后才运行安装器。Java 版保存实例后还要检查文件，Horizon 则在保存前准备好资源。只有任务成功才显示 100%。

版本列表、下载源选择和缓存有效期见 [下载源策略](docs/DOWNLOAD-SOURCES.md)。

涉及文件：`ml2/install_progress.py`、`ml2/net.py`、`ml2/loaders.py`、`ml2/horizon.py`、`ml2/modpack.py`、`MeowLauncher.WinUI/Backend/sidecar.py`，以及界面侧 `Services/TaskCenter.cs`、`Services/BackendClient.cs`、`Controls/TaskIsland.xaml.cs`、`Views/DownloadPage.xaml.cs`、`Views/OnlineDetailPage.xaml.cs`。

## 1. 一次安装任务从头到尾

1. 界面在 `DownloadPage.InstallAsync` 里建任务：标题「安装 {实例名}」，初始详情「检查安装目录」。
2. 后端 `sidecar.py --install-version`（或整合包走的 `--install-modpack` / `--install-online`）在 `--progress` 下逐行输出进度协议。每行是一个 JSON `{"stage": "..."}`，`stage` 的内容决定界面怎么显示。
3. 安装结束时输出最终结果 JSON（`ok` / `message` / `version`）。`message` 原样写进任务结果，例如「已安装 26.3」。
4. 任务中心把任务标为完成，未失败的步骤补到 100%，任务卡收起。

### 1.1 进度协议

| 行格式 | 谁发 | 含义 | 界面处理 |
| --- | --- | --- | --- |
| `@steps\|名字1;名字2;…` | `InstallProgress.__init__` | 本次安装实际会经过的步骤，按顺序 | `TaskCenter` 用 `BuildSteps` 重建步骤列表，之后按序号更新 |
| `@step\|序号\|状态\|百分比\|详情` | `InstallProgress.step` | 状态 1 进行中、2 完成、3 失败；百分比 0–100；详情为这一行的小字 | `TaskCenter.Step` 更新对应步骤；失败步骤保持失败 |
| `@stat\|总进度\|速度\|0\|` | `InstallProgress.download` | 总进度 0–100、当前速度（字节/秒，0 表示不显示） | `TaskCenter.Stats` 设右侧速度，`TaskCenter.Progress` 设总进度并把 `task.Detail` 写成主阶段文案 |
| `85\|下载资源文件` 这类 `数字\|标题` | `InstallProgress.stage` | 主阶段切换（数字是该阶段总进度） | `TaskCenter.Report` 更新任务卡当前阶段 |
| `@phase\|标题` | 整合包安装器、在线整合包 | 整合包外层阶段切换 | 同上，作为任务卡当前阶段 |
| `@progress\|…`、`@target\|…` | 整合包 / 下载器 | 字节进度、目标目录 | 原有逻辑 |
| `@log\|文本` | `InstallProgress.log`、`emit_import` | 只进操作日志的原始输出 | `BackendClient.RunCoreAsync` 不转发给页面；日志构建器仍按原文记录 |
| `@live\|…` | 下载器 | 兼容用的实时行 | `BackendClient` 不转发给页面 |

任务卡的活动任务标题区显示 `task.Detail`，也就是最近一条主阶段文案；不再取"第一个正在转圈的步骤"。并行子步骤可以同时转圈，主阶段文字以 `InstallProgress.stage` 为准。

### 1.2 每一步的详情是什么

- 下载类步骤（依赖库、游戏主文件、资源文件、安装包、API、服务端文件）的详情是完成数量，如 `210 / 752`，不显示当前文件名，也不把文件名刷进主阶段。
- 资源文件在索引尚未取到时显示「获取资源索引」，不估算百分比。
- 游戏主文件在总进度里按字节推进，但步骤详情保持如 `1 / 1`，不把 jar 的文件名当标题。
- 速度快照走 `@stat` 的第二栏，0 不显示。
- `InstallProgress` 对 `@step` / `@stat` 的刷新做 0.15 秒节流；`stage` 只在标题变化或进度变大时才发。

## 2. 步骤列表按什么生成

`InstallProgress` 先收集"这次真正会做的事"，再一次性发 `@steps|`。步骤名固定为：

| 步骤 key | 显示名 | 何时出现 |
| --- | --- | --- |
| `check` | 检查安装目录 | 总是 |
| `metadata` | 获取版本信息 | 总是 |
| `client`、`libraries`、`assets` | 下载游戏主文件 / 下载依赖库 / 下载资源文件 | 总是 |
| `package` | 下载 {加载器} 安装包 | Forge、NeoForge、Horizon |
| `dependencies` | 准备 {加载器} 依赖 | Forge、NeoForge |
| `server` | 下载服务端文件 | Horizon |
| `api`、`copy` | 下载 {API 名} / 安装 {API 名} | 勾了前置 API；Quilt 的 Quilted Fabric API 显示为「QFAPI / QSL」 |
| `install` | 安装 {加载器} | 加载器非空且不是原版；Horizon 的安装在此完成构建 |
| `resources` | 准备 Horizon 资源 | Horizon |
| `instance` | 保存实例 | 总是 |
| `verify` | 检查游戏文件 | 原版、Fabric、Quilt、Forge、NeoForge |

不在这条路径上的步骤不会先摆出来再标成等待，例如原版安装没有 `package`、`install` 这些行。

## 3. 原版安装

入口 `net.install_vanilla(mc, metadata, on_log, on_progress, preserve_profile)`。

### 3.1 顺序

1. **检查安装目录**：确认目标实例不重名、名称合法（Horizon 不允许直接用原版版本号作实例名）、启动器对 `versions/` 有写权限。出错直接返回 `ok: false`，不再往下。
2. **获取版本信息**：普通版本从 `net.mojang_versions()` 找到对应条目再取它的版本 JSON；Horizon 用 `loaders.horizon_manifest()`。校验版本 JSON 里的 `id` 与所选版本一致，不一致就提示刷新版本列表。
3. **检查本地文件并下载缺少的内容**。依赖库、游戏主文件和资源文件分三路并行。资源线程先确认索引，再统计缺少的资源。
4. **等待并行任务**：加载器安装包 / API / Forge 依赖的准备工作与基础文件下载同时进行，最后一起收口。
5. **安装加载器 / Horizon 构建**（有加载器时）：基础文件完成、主 jar 校验通过以后才开始，因为安装器要读 `versions/<版本>/<版本>.json` 和 jar。
6. **准备 Horizon 资源**（Horizon）：构建完成后再跑资源提取，总进度区间 85–97。
7. **保存实例**。Horizon 写入实例配置，自定义名称的原版实例在这里改名。所有类型都会检查配置文件是否存在。
8. **检查游戏文件**。Java 版按启动时的规则检查客户端、依赖库、索引和资源对象。索引损坏时先修复索引，再重新计算缺失项。其余文件最多同时补全 8 个，完成后复查。没有下载地址或复查仍有缺失时，任务会标记失败。

### 3.2 三个并发下载各自做什么

- **依赖库**：先用 `libraries_missing` 算出缺哪些，只下缺的；每条库文件写 `.part` 再 `os.replace`，按需回退镜像。
- **游戏主文件**：
  - 客户端 jar 已存在且通过校验就不下载，对应的字节数也不计入分母。
  - 下载地址默认官方，失败回退 BMCLAPI。回退时版本 id 用 `version_json.get("clientVersion") or vid`：安装在临时目录里的自定义原版实例，其配置文件 `id` 是临时目录名，但 jar 仍要从原版版本的地址取。
  - 完成后 jar 必须存在且长度等于 `metadata.downloads.client.size`，否则抛「游戏主文件不完整，请重试安装」。
- **资源文件**：
  - 版本的资源索引是 `assets/indexes/<assetIndex.id>.json`，先看本地索引。
  - 索引是否存在按 `valid_file` 判断（SHA-1 + 大小），不能只看大小；而且还要检查其中确实有 `objects`。同名索引内容可以不同（见第 6 节）。
  - 本地没有可用索引时在资源线程里单独下载，同样是 `.part` 落盘再替换；临时用到独立位置的情况见第 6 节。
  - 索引就绪后 `assets_missing` 一次算出缺失资源列表，同样的列表直接交给 `ensure_assets(..., missing=...)`，不重复扫描磁盘。

### 3.3 分母未知时

依赖库、客户端 jar 的字节数在下载前就能算出，资源文件的总字节数却依赖资源索引。索引还没拿到时：

- `total_box = 0`，表示总分母未知；不会拿"已知的那部分"当分母算出虚假的 100%。
- 分项步骤照常各自推进：依赖库显示 `完成 / 总数`，游戏主文件按自身字节推进。
- 索引到手后重新计算资源缺失集合，`total_box` 改为 `max(依赖库字节 + 客户端字节 + 资源字节, 1)`，从此总进度按 `done / total` 走。
- 如果本地原本就有可用索引，开始时盘一次资源后分母就已完整。

### 3.4 总进度映射

- 0–6：检查目录、取版本信息。
- 6–75：`6 + 69 × min(1, 已完成基础字节 / 总字节)`。`@stat` 的百分比来自这里，前端取整显示。
- 75 起：并行准备任务（安装包 / API）如果还没完成，主阶段切到「准备 … 安装文件」并等待它收口。
- 80–85：加载器安装（Horizon 的构建也在 80）。
- 85–97：Horizon 资源。
- 94% 时安装可选 API。98% 时保存实例，Java 版继续检查游戏文件。如需修复索引或补全文件，进度升至 99%。任务成功后才显示 100%。

`@stat` 第三栏固定为 0，界面不再显示"当前文件数"。

## 4. 加载器

### 4.1 Fabric / Quilt

- Fabric 和 Quilt 不单独预取安装器。勾选前置 API 时，启动器会在下载基础文件的同时获取 API。

- 基础文件齐备后进入 `install`：交给 `_install_new_loader` 写入加载器版本 JSON 和库文件，生成最终实例。
- 下载 API 时，启动器从 Modrinth 选取适配当前游戏版本的文件，校验后缓存到 `cache/loader-api/<项目>/<版本>/<文件名>`。下载失败时仍继续安装加载器，结果中提示补装 API。

### 4.2 Forge / NeoForge

- `package` 阶段预取安装包（首次失败同样重试一次）；成功后 `dependencies` 阶段把安装器声明的依赖库预置到游戏库目录，避免安装器运行时自己再下一遍。
- 随后基础文件完成校验、进入 `install`，调用安装器的 Java 流程生成实例。

### 4.3 前置 API 的落位与降级

- API 下载被当作可降级的附加项：实例本体安好以后，在 `copy` 阶段把缓存的 jar 复制到 `versions/<结果实例>/mods/`。
- API 下载失败：写日志，不抛错，安装结果仍为成功，消息后半句提示「但未能下载 {API 名}，请在实例中补装。」
- API 下载成功但复制失败：同样保留已装好的实例，消息提示「但未能安装 {API 名}，请在实例中补装。」
- 下载 API 时如果找不到所选版本、没有主文件或文件不是合法的 `.jar` 文件名，均在该附加项内部按失败处理，不影响主安装。
- 旧调用方没传 `prereq_project` 时，允许按版本号（`version_number`）匹配；传了项目就只按版本 id 匹配。

## 5. Horizon（仅 26.3）

- `metadata` 取 Horizon 自己的版本清单，不是 Mojang 原版 JSON。
- 与基础文件并发：`package` 阶段预取 Horizon 安装包，`server` 阶段预取服务端文件；`prefetch_installer` 对 Horizon 不重试。
- 基础文件就绪且主文件大小正确后：
  - `install`：`horizon.install_build(package, on_log)` 生成 Horizon 构建；
  - `resources`：`horizon.prepare(build, mc, manifest, server, on_log, on_progress)`，`on_progress` 把资源进度换算到 85–97；
  - `instance`：`horizon.write_instance(mc, expected, build)`，结果实例名默认 `<版本>-Horizon`（除非自定义了别的名称；不允许等于原版版本 id）。
- 整个资源安装过程包在 `net.preserve_asset_index` 里，见下一节。

## 6. 同名资源索引：原版与 Horizon 的 34.json

原版和 Horizon 都会用 `assets/indexes/34.json` 这个文件名，但两者要求的 SHA-1 和大小不同，文件内容不能共用。原来的处理只按"索引文件存在"判断，导致本地明明有原版 34.json，Horizon 还会重新下载索引甚至覆盖它；反过来也一样。现在的规则：

1. 索引是否可用只认完整校验（SHA-1 + 大小）并且 JSON 里有 `objects`；只有文件名或大小对不算可用。
2. 安装 Horizon 时 `preserve_asset_index(mc, metadata)` 包住从基础文件下载、构建到资源准备为止的 `with guard:` 段：
   - 目标 `assets/indexes/34.json` 已经符合 Horizon 清单的校验值：直接使用，不备份也不改。
   - 目标不存在：让安装器把 Horizon 的索引正常写进去，结束后不清理。
   - 已有索引与 Horizon 要求不同，启动器先按 SHA-1 备份原文件，再临时使用 Horizon 索引。无论准备成功还是抛出异常，只要工作路径上的文件仍匹配 Horizon 的 SHA-1，就原子恢复备份。若其他任务已写入不同内容，保留该内容。进程被强制结束时无法保证执行恢复。
   - `assets/.meow-indexes/` 按 SHA-1 存放副本。再次安装 Horizon 时可以复用匹配的固定索引。
3. 恢复写在 guard 的 `finally` 里：Horizon 资源准备结束、或这段期间抛出异常时离开 `with guard:` 都会执行。`instance` 保存阶段在 guard 之外，那时索引已经恢复完毕。
4. 资源文件本身仍按对象的 SHA-1 存到 `assets/objects/`，两种清单引用同一批对象时复用，不重复下载。

## 7. 整合包安装

入口 `ml2/modpack.py` 与 `sidecar.py --install-modpack / --install-online`，外层阶段由整合包安装器发 `@phase|`，步骤条不走 `InstallProgress`（整合包本身没有固定步骤列表）。

### 7.1 外层顺序

| 阶段文案 | 做的事 |
| --- | --- |
| `读取整合包清单` | 打开压缩包，读 `modrinth.index.json` / `manifest.json` 等，决定父版本、加载器和要下的文件 |
| `准备安装目录` | 查重名、准备实例目录，必要时准备父版本（原版 / 加载器） |
| `下载整合包文件` | 仅当清单里确实有需要联网下载的条目时才出现；Modrinth 的 `required` 构建或 CurseForge 的文件列表。逐条「正在下载整合包文件 i/n」已删，避免刷屏 |
| `解压整合包配置` | 覆盖文件写进实例目录，处理 overrides |
| `保存实例` | 写入整合包实例配置 |

在线整合包（`--install-online`）先有两步与整合包本体分离的阶段：

1. `获取整合包版本`：调用 Modrinth 或 CurseForge 接口确定版本和文件。
2. `下载整合包`：把整合包压缩包拉到本地缓存，之后转为离线整合包流程，阶段文案重名为「读取整合包清单」。

### 7.2 内层安装与日志隔离

整合包准备好目录后，会用同一套原版 / 加载器安装器安装父版本。`emit_import` 决定了这些内层输出怎么显示：

- 以 `@phase|` 开头：仍作为整合包任务的主阶段切换（例如 `@phase|安装 Minecraft 26.3`、`@phase|安装 Fabric 0.19.1`），并更新失败阶段记录。
- 以 `@target|`、`@progress|` 开头：不包装，原样透传。
- 其他普通文本：包装成 `@log|文本`。界面层看到 `@log|` 不转发给任务卡，也不写入步骤，只写操作日志。这样安装器的普通输出就不会被任务中心误当成新阶段，把当前阶段冲掉。

在线整合包在 `--progress` 下，阶段行由 `emit_import` 写成 `@log|` 或 `@phase|` 之前先调用 `track_phase`，所以失败时能指出卡在哪个阶段。最终结果 JSON 仍走独立通道输出。

## 8. 自定义名称的原版安装

以前安装自定义名称的原版实例会先把同版本的原版实例目录挪到一边，装完再改回来。现在不动已有实例：

1. 在 `versions/` 下用 `tempfile.mkdtemp(prefix=".meow-vanilla-", dir=versions_dir)` 建一个临时版本目录。
2. 用临时目录名作为版本 id 和配置文件名安装，配置里的 `id` 改为临时名，`clientVersion` 保留原版版本 id，客户端下载回退时读它。
3. 基础文件校验通过后，把配置写成最终名称 `<名称>.json`、jar 改名为 `<名称>.jar`，再把整个临时目录重命名为 `versions/<名称>`。
4. 改名前失败时，`finally` 将残留临时目录移到 `.meow-archive/vanilla-install/`，并在其中的 `MOVES.csv` 记录时间、原路径和新路径。改名后若最终文件检查失败，实例目录仍会保留，任务会报告失败。
5. 加载器安装过程中如果改写过同版本原版配置，`finally` 负责恢复原来的配置内容。

## 9. 校验、落盘与失败

- 游戏文件下载先写 `.part`，按上游提供的大小和哈希校验，通过后用 `os.replace` 替换目标文件。
- 已通过校验的文件直接复用；可下载可校验的游戏文件、依赖库、资源按 SHA-1 核对，版本清单里的索引按 SHA-1 + 大小 + 可解析核对。
- 同名索引的备份按原内容的摘要校验，这只能确认备份内容一致。使用固定索引时另按 Horizon 的清单校验。
- 可选 API 安装失败会给出补装提示。Forge 或 NeoForge 安装包重试一次后仍失败、Horizon 安装或资源准备失败、主文件大小不符或最终文件检查失败，都会使任务失败。
- 最终文件检查失败时，步骤列表将「检查游戏文件」标为失败。原始错误保留在日志中。

## 10. 界面侧的几个状态规则

- 任务步骤里只有没失败的步骤会在任务完成时补成 100%；失败的那一行保持失败状态。
- 任务完成时 `TaskCenter.Complete` 调 `ResetDownloadStats` 把速度清零。
- `OnlineDetailPage` 的安装状态只在任务活跃时跟随 `task.Detail`，任务结束后不被回调覆盖。
- 旧格式的 `数字|标题` 行仍然只用于更新进度和阶段，`@steps` / `@step` / `@stat` 行有各自独立处理，不再走通用兜底。

## 11. 验证记录

- `python -B tools/install_progress_selftest.py` 通过 13 项，包含最终检查失败、同名索引恢复、异常恢复、缓存复用和保留其他写入者的索引。
- `python -B tools/test_pack_install_status.py`：9 项全过（在线整合包两个阶段、离线整合包四个阶段）。
- `python -B tools/test_download_rules.py` 19 项、`tools/test_launch_hardening.py` 45 项、`tools/test_nov19_regressions.py` 15 项、`tools/horizon_selftest.py` 6 项、`tools/dl_selftest.py` 全部通过。
- x64 Debug 构建通过，0 个错误，1 条 PRI263 警告。图标 `Square44x44Logo.png` 缺少默认资源。
- `python tools/selfcheck_backend.py 26.3` 通过 10 项。
- 隔离目录实测通过自定义名称原版 26.3 安装，主文件 SHA-1 匹配，原实例配置未变。模拟下载不可用时，Horizon 26.3 用已缓存的安装包和资源生成实例，安装前后原版 `34.json` 内容一致。
- 尚未逐项点击 WinUI 安装界面，也未启动这些新实例进入游戏。

## 手动检查实例

从「全部实例」进入实例详情，在「实例操作」中点击「校验游戏文件」。校验阶段仅检查本地文件，关闭窗口会停止检查。发现问题后显示摘要和最多五个示例，点击「下载并修复」才会开始补全。修复后会重新校验。运行中的游戏需要先结束。

## Horizon 实例的目录与修复

Horizon 启动时把 `versions/<实例名>` 同时传给 `--game-dir` 和 `--home`。资源管理、存档列表与诊断使用同一路径，即使还没有启动过游戏或全局关闭了隔离。实例设置会显示固定隔离，不自动搬迁共享目录中已有的文件。

安装后，Horizon 配置中的 `inheritsFrom` 用来标注游戏版本。运行时按 `buildKey` 定位已经准备好的构建。后端 `--verify-version` 通过该构建的 `horizon-prepare --check` 检查资源。手动调用 `--repair-version` 时，如果本机构建仍在但资源不完整，会按固定版本清单准备基础文件、重新生成并校验资源。此过程可能联网下载，保留原实例配置。如果指定的构建已丢失，会报告需要重新安装，不会自动换成最新 nightly。
