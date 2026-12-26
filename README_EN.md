<div align="center">
  <img src="MeowLauncher.WinUI/Assets/Icons/png/AppIcon_256.png" alt="MeowLauncher logo" width="96" />

  <h1>MeowLauncher</h1>
  <p>Make Minecraft feel at home on Windows.</p>
  <p>
    <a href="README.md">简体中文</a> · English
  </p>
  <p>
    <a href="https://github.com/ETC233233/MeowLauncher/releases">Download</a> ·
    <a href="https://status.ml.sadcgame.top">Meow Status</a> ·
    <a href="https://github.com/ETC233233/MeowLauncher/issues">Feedback</a> ·
    <a href="#community">QQ Group</a>
  </p>
  <p>WinUI 3 · .NET 8 · Windows x64 · GPL-3.0</p>
</div>

![MeowLauncher home screen](assets/readme/home.png)

> **Preview software:** MeowLauncher is in active development. Public builds are pre-releases; multiplayer features are currently restricted to developer testing.

## About

MeowLauncher is an open-source Minecraft: Java Edition launcher built for Windows. We want Minecraft to feel like a native part of the operating system, with Fluent Design, a responsive interface and a practical set of tools for everyday play.

## Features

- **Native Windows experience** — WinUI 3, Fluent Design, light and dark themes, a customizable widget board, wallpapers and player skin previews.
- **Instance management** — install and manage game versions, configure individual instances and switch between game directories.
- **Adaptive downloads** — concurrent downloads, source selection, integrity checks, retries and fallback sources, including our own primary and backup asset CDNs. Performance varies by network and installation workload.
- **Mods and modpacks** — browse and download resources from Modrinth and CurseForge, with support for Fabric, Forge, NeoForge and Quilt.
- **Meow Doctor** (development builds) — check local logs and mod dependencies from the Instances page or a failed launch task. You can rescan and copy a summary. Review mod filenames before sharing it.
- **[Horizon](https://github.com/horizon-rust/horizon) Runtime integration** (development builds) — integrates Minecraft 26.3 through the official Launch API, using the launcher's existing version installation, download verification and instance management flow. Not yet available in public preview builds.
- **Minecraft player features** — Microsoft account sign-in, skin and cape management, and integration with Minecraft's official player and friends system.
- **Multiplayer without an additional third-party account** (developer testing) — Minecraft identity verification, rooms and invitations, backed by Cloudflare Workers, our relay infrastructure and EasyTier.
- **Updates and task management** — update checking, announcements, task progress and portable update rollback mechanisms.

![MeowLauncher resource browser](assets/readme/get.png)

*The images above are existing screenshots from the project repository. The current build may look different.*

## Download and installation

Get a preview build from [GitHub Releases](https://github.com/ETC233233/MeowLauncher/releases). There are two distribution options:

| Package | Usage |
| --- | --- |
| `MeowLauncher-Setup-…-Beta.exe` | Run the installer and follow its instructions. |
| `MeowLauncher-…-win-x64-portable.zip` | Extract the entire archive to a writable folder, then run `MeowLauncher.WinUI.exe`. |

> **First upgrade from an older portable Beta:** Older update helpers do not recognize the new compiled WinUI resources (XBF) and stop before replacing files. Download the complete new portable package from Releases and extract it into a separate folder; do not overwrite or delete the old installation. First back up your existing game directories (including any `.minecraft` folder inside the old launcher, worlds and instance data) and the settings in `%APPDATA%\MeowLauncher`. In the new launcher, confirm or add the original game directories in game-directory management. Check that your instances and worlds appear correctly before retiring the old launcher files.

### System requirements

- Windows 10 version 1809 (build 17763) or newer, or Windows 11; x64.
- .NET 8 Desktop Runtime (x64).
- Windows App Runtime 1.8.
- Microsoft Edge WebView2 Runtime for the first-run guide and 3D skin rendering.

The installer is designed to check and install required runtimes. Portable users may need to install missing runtimes manually. Preview portable packages include Python for the backend.

Back up important worlds and instance data before testing a new preview version.

## Service status

[Meow Status](https://status.ml.sadcgame.top) monitors MeowLauncher core services, multiplayer endpoints, download acceleration and selected external dependencies. A reachable endpoint does not guarantee that every related feature is working.

## Development roadmap

| Area | Status |
| --- | --- |
| Native launcher, instance management and resource downloads | Available in preview builds |
| Download optimization, UI refinement and update reliability | Ongoing |
| Horizon 26.3 integration | Integrated in development builds; full installation and launch validation pending |
| Minecraft player integration | In development and testing |
| Multiplayer rooms, invitations and relay connectivity | Developer testing; not publicly available |
| Meow Doctor: game diagnostics and mod dependency checks | Local checks integrated in development builds, pending in-game validation |

This is a direction of development, not a release schedule.

## Architecture

| Component | Role |
| --- | --- |
| [MeowLauncher.WinUI](MeowLauncher.WinUI/) | Native C# / .NET 8 / WinUI 3 frontend, views, services, controls and themes |
| [ml2](ml2/) | Python backend: game installation, downloads, accounts, loaders and launch logic |
| [MeowLauncher.Updater](MeowLauncher.Updater/) | Portable update helper |
| [meow-room-module](https://github.com/ETC233233/meow-room-module) | Independently maintained multiplayer module, distributed on demand |
| [tools](tools/) | Public backend and downloader self-check tools |

## Build from source

Use a Windows x64 development environment with the .NET 8 SDK, Git, Python 3 and Windows App Runtime 1.8. Visual Studio 2022 with the Windows application development tools is recommended.

From PowerShell:

```powershell
git clone --recurse-submodules https://github.com/ETC233233/MeowLauncher.git
cd MeowLauncher
git submodule update --init --recursive
dotnet build MeowLauncher.WinUI/MeowLauncher.WinUI.csproj -c Debug -p:Platform=x64
```

The build output is located in `MeowLauncher.WinUI/bin/x64/Debug/net8.0-windows10.0.19041.0/win-x64/`. Close any running instance of the launcher before rebuilding to avoid locked output files.

For source builds, Python must be available locally; set the `MEOW_PYTHON` environment variable to the interpreter path if needed.

The multiplayer module is a Git submodule. The optional [online.props.example](MeowLauncher.WinUI/online.props.example) documents configuration for your own signed cloud configuration endpoint. Without this configuration, the source build can still compile, but cloud component downloads are unavailable.

Debug builds use the Review development channel. Version and channel settings are defined in [version.props](version.props).

### Self-checks

```powershell
python tools/selfcheck_backend.py 26.3
python tools/dl_selftest.py
python tools/doctor_selftest.py
```

See [tools/README.md](tools/README.md) for details. Internal packaging, screenshot and release automation scripts are not included in the public repository.

## Where it began

MeowLauncher was never a formal product plan. It started as a joke between the author and friends in a group chat while teasing 大肥鱼. About two weeks of AI-assisted iteration later, it became a real project. :P

That experimental spirit is still part of MeowLauncher.

<a id="community"></a>

## Community

Join the MeowLauncher QQ group (**492968900**) for discussion, preview testing and feedback. Search for the group number in QQ to join.

## Feedback and contributions

Bug reports, suggestions and pull requests are welcome. When reporting a problem, please include the launcher build, Windows version, steps to reproduce and relevant logs. Remove access tokens, personal information and other sensitive data before posting.

[Open an issue](https://github.com/ETC233233/MeowLauncher/issues) · [View source](https://github.com/ETC233233/MeowLauncher)

## Acknowledgements

- [BMCLAPI](https://bmclapidoc.bangbang93.com/) — Minecraft and mod loader download mirrors.
- [MCIM](https://www.mcimirror.top/) — mod resource search acceleration.
- [EasyTier](https://github.com/EasyTier/EasyTier) — multiplayer networking.
- [skinview3d](https://github.com/bs-community/skinview3d) — 3D Minecraft skin rendering.
- Everyone who has tested the launcher and shared feedback.

## License

MeowLauncher is licensed under [GPL-3.0](LICENSE). The separate [meow-room-module](https://github.com/ETC233233/meow-room-module) project is licensed under MIT. Third-party notices are available in [MeowLauncher.WinUI/Licenses](MeowLauncher.WinUI/Licenses/).

MeowLauncher is an unofficial project and is not affiliated with Mojang or Microsoft. Minecraft is a trademark of Mojang AB.
