<div align="center">
  <img src="MeowLauncher.WinUI/Assets/Icons/png/AppIcon_256.png" alt="MeowLauncher Logo" width="96" />

  <h1>MeowLauncher</h1>
  <p>让 Minecraft 的管理像 Windows 原生应用一样。</p>
  <p>
    简体中文 · <a href="README_EN.md">English</a>
  </p>
  <p>
    <a href="https://github.com/ETC233233/MeowLauncher/releases">下载体验</a> ·
    <a href="https://status.ml.sadcgame.top">服务状态</a> ·
    <a href="https://github.com/ETC233233/MeowLauncher/issues">问题反馈</a> ·
    <a href="#community">QQ 交流群</a>
  </p>
  <p>WinUI 3 · .NET 8 · Windows x64 · GPL-3.0</p>
</div>

![MeowLauncher 首页](assets/readme/home.png)

> **开发预览阶段：** MeowLauncher 仍在持续迭代，目前公开发布的均为预览测试版本。联机功能暂处于开发者测试阶段，尚未对外开放。

## 关于 MeowLauncher

MeowLauncher 是一款面向 Windows 的开源 Minecraft: Java Edition 启动器。

我们希望借助 Windows 原生的 Fluent Design 设计语言，将 Minecraft 自然地融入 Windows：既有熟悉的系统交互与细腻的视觉体验，也有实用的实例管理、下载和资源工具。

## 特色功能

- **Windows 原生体验** — 基于 WinUI 3 与 Fluent Design，支持深浅主题、个性化壁纸、可自定义组件板及玩家皮肤立绘。
- **游戏实例管理** — 游戏版本安装、独立实例配置、多游戏目录管理与快速切换。
- **自适应下载系统** — 并发下载、动态选源、文件完整性校验、失败重试与备用源回退，并提供自建主备 Assets CDN。实际下载性能取决于网络环境与安装任务。
- **Mod 与整合包** — 集成 Modrinth、CurseForge 资源检索与下载，支持 Fabric、Forge、NeoForge、Quilt 等加载器。
- **Meow Doctor**（开发版）— 在「实例」页或启动失败的任务中检查本地日志和 Mod 依赖。支持复查和复制摘要，分享前请核对 Mod 文件名。
- **[Horizon](https://github.com/horizon-rust/horizon) Runtime 接入**（开发版）— 通过官方 Launch API 接入 Minecraft 26.3，沿用启动器的版本安装、下载校验和实例管理流程。尚未随公开预览版本发布。
- **Minecraft 玩家系统** — Microsoft 正版账户登录、皮肤与披风管理，并接入 Minecraft 官方玩家与好友系统。
- **无需额外第三方账号的联机**（开发者测试）— 基于 Minecraft 正版身份验证，实现房间、好友邀请等功能，结合 Cloudflare Workers、自建中继及 EasyTier 提供联机能力。
- **更新与任务管理** — 更新检查、通知与公告、下载任务进度，以及便携版更新回滚机制。

![MeowLauncher 获取页面](assets/readme/get.png)

*以上为仓库已有的真实界面截图，最新开发版本的界面可能有所变化。*

## 下载与安装

前往 [GitHub Releases](https://github.com/ETC233233/MeowLauncher/releases) 获取预览测试版本。

| 分发形式 | 使用方式 |
| --- | --- |
| 安装版 `MeowLauncher-Setup-…-Beta.exe` | 运行安装程序，按照提示完成安装。 |
| 便携版 `MeowLauncher-…-win-x64-portable.zip` | 完整解压至有写入权限的目录，再运行 `MeowLauncher.WinUI.exe`。 |

> **旧 Beta 便携版首次升级：** 较早版本的更新助手不识别新版 WinUI 界面资源（XBF），原地更新会在替换文件前停止。请从发行页下载完整的新便携包，解压到新的文件夹，不要覆盖或删除旧版本。先备份原游戏目录（包括旧启动器文件夹内可能存在的 `.minecraft`、存档及实例数据）和 `%APPDATA%\MeowLauncher` 中的设置；打开新版后，在游戏目录管理中确认或添加原目录。确认实例和存档都正常显示后，再考虑处理旧启动器文件。

### 系统要求

- Windows 10 1809（Build 17763）及以上，或 Windows 11；x64 架构。
- .NET 8 Desktop Runtime（x64）。
- Windows App Runtime 1.8。
- Microsoft Edge WebView2 Runtime（用于首次使用引导和 3D 皮肤渲染）。

安装程序会检测并安装所需运行环境；便携版用户可能需要手动补齐缺失的运行时。预览便携包包含后端所需的 Python。

由于项目仍处于测试阶段，建议在体验新版本前备份重要存档及实例数据。

## 服务状态

我们通过 [Meow Status](https://status.ml.sadcgame.top) 公开监控 MeowLauncher 核心服务、联机接口、下载加速以及部分第三方依赖的可用性。

监控结果反映相应探测接口的状态，不代表相关业务的全部功能均正常。

## 开发路线

| 方向 | 当前状态 |
| --- | --- |
| 原生启动器、实例管理与资源下载 | 已提供预览版本 |
| 下载性能、界面细节与更新稳定性 | 持续优化 |
| Horizon 26.3 接入 | 已接入开发版，待完整安装与启动验收 |
| Minecraft 官方玩家系统接入 | 开发与测试中 |
| 联机房间、邀请及中继连接 | 开发者测试，暂不公开 |
| Meow Doctor：游戏故障诊断与 Mod 依赖检查 | 开发版已接入本地检查，待实机验收 |

路线图代表项目的发展方向，并非具体发布时间承诺。

## 技术架构

| 模块 | 职责 |
| --- | --- |
| [MeowLauncher.WinUI](MeowLauncher.WinUI/) | C# / .NET 8 / WinUI 3 原生前端，包含页面、服务、控件及主题资源 |
| [ml2](ml2/) | Python 后端，负责游戏安装、下载、账户、加载器与启动逻辑 |
| [MeowLauncher.Updater](MeowLauncher.Updater/) | 便携版独立更新程序 |
| [meow-room-module](https://github.com/ETC233233/meow-room-module) | 独立维护、按需分发的联机模块 |
| [tools](tools/) | 公开的后端及下载器自检工具 |

## 从源码构建

准备 Windows x64 开发环境、.NET 8 SDK、Git、Python 3 和 Windows App Runtime 1.8。推荐安装 Visual Studio 2022 及 Windows 应用开发工具。

在 PowerShell 中执行：

```powershell
git clone --recurse-submodules https://github.com/ETC233233/MeowLauncher.git
cd MeowLauncher
git submodule update --init --recursive
dotnet build MeowLauncher.WinUI/MeowLauncher.WinUI.csproj -c Debug -p:Platform=x64
```

构建输出目录为 `MeowLauncher.WinUI/bin/x64/Debug/net8.0-windows10.0.19041.0/win-x64/`。重新构建前请关闭正在运行的启动器，以免输出文件被占用。

源码运行时需要本机 Python，必要时可通过 `MEOW_PYTHON` 环境变量指定解释器路径。

联机模块通过 Git 子模块引入。若需要使用自己的云端签名配置服务，可参考 [online.props.example](MeowLauncher.WinUI/online.props.example)。未配置该入口时仍可编译，但无法下载云端联机组件。

Debug 默认使用 Review 开发通道，版本及通道定义见 [version.props](version.props)。

### 开发自检

```powershell
python tools/selfcheck_backend.py 26.3
python tools/dl_selftest.py
python tools/doctor_selftest.py
```

更多说明见 [tools/README.md](tools/README.md)。内部打包、截图和发版脚本未随公开仓库分发。

## 从何而来

MeowLauncher 最初并不是一个正式的企划项目，只是作者和群友在群里戏弄大肥鱼时萌生的一个想法。经过大约半个月的 AI 辅助迭代，这个玩笑逐渐变成了一个真正的启动器。:P

*这你扯不扯.jpg*

直到现在，我们也希望保留这种愿意尝试、不断打磨的开发乐趣。

<a id="community"></a>

## 交流群

欢迎加入 MeowLauncher QQ 交流群：**492968900**，一起交流使用体验、参与测试并反馈问题。在 QQ 中搜索群号即可申请加入。

## 反馈与贡献

欢迎提交 Issue、功能建议或 Pull Request。

反馈问题时，建议附上启动器构建版本、Windows 版本、复现步骤及相关日志。提交前请移除访问令牌、个人信息及其他敏感内容。

[提交 Issue](https://github.com/ETC233233/MeowLauncher/issues) · [浏览源码](https://github.com/ETC233233/MeowLauncher)

## 致谢

- [BMCLAPI](https://bmclapidoc.bangbang93.com/) — Minecraft 与 Mod 加载器的下载镜像服务。
- [MCIM](https://www.mcimirror.top/) — Mod 资源检索加速服务。
- [EasyTier](https://github.com/EasyTier/EasyTier) — 联机网络工具。
- [skinview3d](https://github.com/bs-community/skinview3d) — Minecraft 皮肤三维渲染。
- 每一位参与测试、提出建议并反馈问题的小伙伴。

## 许可证

MeowLauncher 采用 [GPL-3.0](LICENSE) 许可证。独立联机模块 [meow-room-module](https://github.com/ETC233233/meow-room-module) 采用 MIT 许可证。第三方组件许可与声明见 [MeowLauncher.WinUI/Licenses](MeowLauncher.WinUI/Licenses/)。

MeowLauncher 是非官方项目，与 Mojang、Microsoft 无隶属关系。Minecraft 是 Mojang AB 的商标。
