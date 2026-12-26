# MeowLauncher 1.0.0 Beta — Windows acceptance evidence, run #25

**Status: blocked, not release-ready.** This gallery documents the candidate tested in run #25, not a release or a later repaired branch.

- Exact product commit: `4c90cb8082e33974db06602e70dcf2f578d8c5b2`.
- [GitHub Actions run #25 / 51958690252](https://github.com/ETC233233/MeowLauncher/actions/runs/51958690252), December 26, 2026.
- Actual public Beta `1.0.0-01226-25` (Windows Server 2025, build 26100), ordinary unpromoted self-contained candidate. Test-run-only; no release, signed installer, production update or feed published.
- **All 3 WinUI matrix jobs passed; 187 captured route instances / 14 prerequisite-absent / 0 failed.** Portable rehearsal passed. Windows backend job failed (2 Java tests); five required jobs total, four passed; optional startup probe skipped.
- Public Beta: **64 of 67** defined routes captured; 3 prerequisite-absent, zero failed. Review public catalogue: 64/67, Review offline: 59/67. Raw PNGs and dimensions match the Beta report, and all 64 were visually reviewed. Three original artifact archives matched the Actions-published SHA-256 values, and all 187 captured route PNGs matched their reports.
- Java CI failures: 8.3 vs canonical-long-path equality in `JavaInstaller.test_normal_user_exact_custom_location_and_no_reinstall`; actual installed JDK fixture's runtime probe returned non-zero in `WindowsJavaSmoke.test_real_vendor_runtime_via_sidecar_custom_install`. **Root cause of the latter was not established in this run.** Do not present the chooser images as proof of successful custom installation, UAC acceptance or vendor download.

## Raw reports and original archives

| Matrix surface | Result | Captured / defined | Unmodified evidence |
|---|---|---:|---|
| Windows 2025 public Beta | passed | 64 / 67 | [Report](beta-public/report.json) · [source index](beta-public/source-index.json) · [original artifact](https://github.com/ETC233233/MeowLauncher/actions/runs/51958690252/artifacts/17915314702) |
| Windows 2025 public catalogue Review | passed | 64 / 67 | [Report](review-public/report.json) · [source index](review-public/source-index.json) · [original artifact](https://github.com/ETC233233/MeowLauncher/actions/runs/51958690252/artifacts/17917030084) |
| Windows 2022 offline Review | passed | 59 / 67 | [Report](review-offline/report.json) · [source index](review-offline/source-index.json) · [original artifact](https://github.com/ETC233233/MeowLauncher/actions/runs/51958690252/artifacts/17916820717) |
| Windows regression | **failed** | 110 / 112 Python unittest cases passed | [Backend failure excerpts](windows-backend.json) · [job](https://github.com/ETC233233/MeowLauncher/actions/runs/51958690252/job/160646751231) |
| Portable rehearsal | passed | — | [job](https://github.com/ETC233233/MeowLauncher/actions/runs/51958690252/job/160646750974) |
| Optional startup probe | skipped | — | Not required |

[Full run job summary](run-summary.json) · [SHA-256 manifest](SHA256SUMS.txt). The Actions artifacts are time-limited; all 64 original public Beta screenshots, not just the new routes, are preserved below. The three raw reports and source inventories are also preserved.

## New routes (actual public Beta)

| Nested instance invalid row | Nested instance click prompt |
|---|---|
| ![Invalid nested instance with red warning triangle and label](beta-public/images/fixture-nested-row.png) | ![Reject opening inner Minecraft directory, explain how to move and add it](beta-public/images/fixture-nested-hint.png) |

| Java system destination | Java custom destination |
|---|---|
| ![Default system folder and administrator requirement](beta-public/images/java-install-system-choice.png) | ![Custom destination changes action into Choose folder](beta-public/images/java-install-custom-choice.png) |

All four were captured in all three matrix jobs. Their report markers confirm the nested inner profile and details remain absent, and choosing the two Java destinations did not trigger download/elevation.

## Boundaries

- No authorized premium Microsoft login or friends/social identity; no signed online-room integration/paired endpoints; no real Minecraft install/game launch/gameplay or valid game world.
- No successful public vendor JRE download/real UAC acceptance tested. The actual real-runtime custom-directory regression is red in this run.
- No production installer/signing recipe, installed production upgrade, or consumer Windows 10/11 GPU/DPI/accessibility coverage. Hosted Windows Server work-area limits prevented an observable larger window resize.
- The intentionally fresh empty-instance Mod filters were disabled; populated fixture filters were tested separately. Offline Review additionally lacked actual online catalogue/detail prerequisites. See each status and reason in its original report.
- All accounts, runner paths, fixture Mod/resource/shader/world, and test logs seen here are synthetic disposable CI data. Public catalogue results are live read-only provider data (loading placeholders/empty results are as captured). The small menus use app-owned popup HWND screenshots. Not gameplay, proof of destructive completion, or exhaustive certification of every source surface.

## Public Beta route index

| Route | Status | PNG / note |
|---|---|---|
| `oobe-welcome` | captured | [PNG](beta-public/images/oobe-welcome.png) |
| `oobe-appearance` | captured | [PNG](beta-public/images/oobe-appearance.png) |
| `oobe-account` | captured | [PNG](beta-public/images/oobe-account.png) |
| `oobe-directory` | captured | [PNG](beta-public/images/oobe-directory.png) |
| `oobe-updates` | captured | [PNG](beta-public/images/oobe-updates.png) |
| `oobe-summary` | captured | [PNG](beta-public/images/oobe-summary.png) |
| `home` | captured | [PNG](beta-public/images/home.png) |
| `home-clean` | captured | [PNG](beta-public/images/home-clean.png) — Actual home after startup toast dismissed. |
| `home-widgets` | captured | [PNG](beta-public/images/home-widgets.png) — Observed widget view. |
| `home-edit` | captured | [PNG](beta-public/images/home-edit.png) — Real pointer entered/exited editing. No cursor clamping. See report edit_interactions. |
| `home-widget-resize` | prerequisite-absent | Hosted work area has no room for an observable larger window |
| `home-widget-reentry` | captured | [PNG](beta-public/images/home-widget-reentry.png) — Real re-entry after moving via visible controls. |
| `get-download` | captured | [PNG](beta-public/images/get-download.png) — Live Mojang catalogue. |
| `get-snapshots` | captured | [PNG](beta-public/images/get-snapshots.png) |
| `get-historical` | captured | [PNG](beta-public/images/get-historical.png) |
| `version-detail` | captured | [PNG](beta-public/images/version-detail.png) |
| `version-detail-invalid-name` | captured | [PNG](beta-public/images/version-detail-invalid-name.png) |
| `get-online` | captured | [PNG](beta-public/images/get-online.png) |
| `online-source-menu` | captured | [PNG](beta-public/images/online-source-menu.png) — App-owned menu popup only, separately captured. |
| `online-mods` | captured | [PNG](beta-public/images/online-mods.png) |
| `online-resourcepacks` | captured | [PNG](beta-public/images/online-resourcepacks.png) |
| `online-shaders` | captured | [PNG](beta-public/images/online-shaders.png) |
| `online-datapacks` | captured | [PNG](beta-public/images/online-datapacks.png) — Actual provider terminal empty state. |
| `online-modpacks` | captured | [PNG](beta-public/images/online-modpacks.png) |
| `online-project-detail` | captured | [PNG](beta-public/images/online-project-detail.png) |
| `instance-mods` | captured | [PNG](beta-public/images/instance-mods.png) — Public Doctor entry absent on empty instance. |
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
| `java-install-system-choice` | captured | [PNG](beta-public/images/java-install-system-choice.png) — Java 17/Zulu system destination; administrator approval explicitly needed. No UAC or installation started. |
| `java-install-custom-choice` | captured | [PNG](beta-public/images/java-install-custom-choice.png) — Custom directory selected; primary button becomes Choose folder. Cancelled before selecting a folder/download. |
| `settings-network` | captured | [PNG](beta-public/images/settings-network.png) |
| `settings-about` | captured | [PNG](beta-public/images/settings-about.png) |
| `fixture-versions` | captured | [PNG](beta-public/images/fixture-versions.png) |
| `fixture-nested-row` | captured | [PNG](beta-public/images/fixture-nested-row.png) — Broken nested directory is listed with red warning icon and label. Inner profile not imported. |
| `fixture-nested-hint` | captured | [PNG](beta-public/images/fixture-nested-hint.png) — Clicking invalid row shows instructions to move folder and add its .minecraft in instance directory management. Instance details not opened. |
| `fixture-version-details` | captured | [PNG](beta-public/images/fixture-version-details.png) — Normal fixture details, shown independently of nested fixture. |
| `fixture-rename-dialog` | captured | [PNG](beta-public/images/fixture-rename-dialog.png) — Confirmation was cancelled. |
| `fixture-archive-dialog` | captured | [PNG](beta-public/images/fixture-archive-dialog.png) — Confirmation was cancelled. |
| `fixture-game-log` | captured | [PNG](beta-public/images/fixture-game-log.png) — Synthetic CI fixture log, not player data. |
| `fixture-mods` | captured | [PNG](beta-public/images/fixture-mods.png) — Populated fixture; public Doctor entry absent. |
| `fixture-enabled-mods` | captured | [PNG](beta-public/images/fixture-enabled-mods.png) |
| `fixture-disabled-mods` | captured | [PNG](beta-public/images/fixture-disabled-mods.png) |
| `fixture-resourcepacks` | captured | [PNG](beta-public/images/fixture-resourcepacks.png) |
| `fixture-shaders` | captured | [PNG](beta-public/images/fixture-shaders.png) |
| `fixture-worlds` | captured | [PNG](beta-public/images/fixture-worlds.png) |
| `fixture-screenshots` | captured | [PNG](beta-public/images/fixture-screenshots.png) — Labelled non-game synthetic preview, not actual gameplay. |
| `public-failed-launch-doctor-absent` | captured | [PNG](beta-public/images/public-failed-launch-doctor-absent.png) — Intentional signed-out failure, ACCOUNT-SIGNIN; Doctor action absent. Not a real game run. |
| `account` | captured | [PNG](beta-public/images/account.png) |
| `account-menu` | captured | [PNG](beta-public/images/account-menu.png) — App-owned menu popup only, separately captured. |
| `account-offline-dialog` | captured | [PNG](beta-public/images/account-offline-dialog.png) |
| `account-offline` | captured | [PNG](beta-public/images/account-offline.png) — Disposable MeowGuest offline account; UUID is test-generated. |
| `account-offline-skin` | captured | [PNG](beta-public/images/account-offline-skin.png) — Real local WebView2 3D skin render; not proof of all interactions/GPU. |
| `global-search` | captured | [PNG](beta-public/images/global-search.png) |
| `task-island` | captured | [PNG](beta-public/images/task-island.png) |
| `tasks` | captured | [PNG](beta-public/images/tasks.png) |
| `notifications` | captured | [PNG](beta-public/images/notifications.png) |
| `settings-appearance-reset-dialog` | captured | [PNG](beta-public/images/settings-appearance-reset-dialog.png) — Confirmation cancelled. |
| `settings-reset-dialog` | captured | [PNG](beta-public/images/settings-reset-dialog.png) — Confirmation cancelled. |

## All public Beta screenshots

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

Actual home after startup toast dismissed.

![home-clean](beta-public/images/home-clean.png)

### home-widgets

Observed widget view.

![home-widgets](beta-public/images/home-widgets.png)

### home-edit

Real pointer entered/exited editing. No cursor clamping. See report edit_interactions.

![home-edit](beta-public/images/home-edit.png)

### home-widget-reentry

Real re-entry after moving via visible controls.

![home-widget-reentry](beta-public/images/home-widget-reentry.png)

### get-download

Live Mojang catalogue.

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

App-owned menu popup only, separately captured.

![online-source-menu](beta-public/images/online-source-menu.png)

### online-mods

![online-mods](beta-public/images/online-mods.png)

### online-resourcepacks

![online-resourcepacks](beta-public/images/online-resourcepacks.png)

### online-shaders

![online-shaders](beta-public/images/online-shaders.png)

### online-datapacks

Actual provider terminal empty state.

![online-datapacks](beta-public/images/online-datapacks.png)

### online-modpacks

![online-modpacks](beta-public/images/online-modpacks.png)

### online-project-detail

![online-project-detail](beta-public/images/online-project-detail.png)

### instance-mods

Public Doctor entry absent on empty instance.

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

Java 17/Zulu system destination; administrator approval explicitly needed. No UAC or installation started.

![java-install-system-choice](beta-public/images/java-install-system-choice.png)

### java-install-custom-choice

Custom directory selected; primary button becomes Choose folder. Cancelled before selecting a folder/download.

![java-install-custom-choice](beta-public/images/java-install-custom-choice.png)

### settings-network

![settings-network](beta-public/images/settings-network.png)

### settings-about

![settings-about](beta-public/images/settings-about.png)

### fixture-versions

![fixture-versions](beta-public/images/fixture-versions.png)

### fixture-nested-row

Broken nested directory is listed with red warning icon and label. Inner profile not imported.

![fixture-nested-row](beta-public/images/fixture-nested-row.png)

### fixture-nested-hint

Clicking invalid row shows instructions to move folder and add its .minecraft in instance directory management. Instance details not opened.

![fixture-nested-hint](beta-public/images/fixture-nested-hint.png)

### fixture-version-details

Normal fixture details, shown independently of nested fixture.

![fixture-version-details](beta-public/images/fixture-version-details.png)

### fixture-rename-dialog

Confirmation was cancelled.

![fixture-rename-dialog](beta-public/images/fixture-rename-dialog.png)

### fixture-archive-dialog

Confirmation was cancelled.

![fixture-archive-dialog](beta-public/images/fixture-archive-dialog.png)

### fixture-game-log

Synthetic CI fixture log, not player data.

![fixture-game-log](beta-public/images/fixture-game-log.png)

### fixture-mods

Populated fixture; public Doctor entry absent.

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

Labelled non-game synthetic preview, not actual gameplay.

![fixture-screenshots](beta-public/images/fixture-screenshots.png)

### public-failed-launch-doctor-absent

Intentional signed-out failure, ACCOUNT-SIGNIN; Doctor action absent. Not a real game run.

![public-failed-launch-doctor-absent](beta-public/images/public-failed-launch-doctor-absent.png)

### account

![account](beta-public/images/account.png)

### account-menu

App-owned menu popup only, separately captured.

![account-menu](beta-public/images/account-menu.png)

### account-offline-dialog

![account-offline-dialog](beta-public/images/account-offline-dialog.png)

### account-offline

Disposable MeowGuest offline account; UUID is test-generated.

![account-offline](beta-public/images/account-offline.png)

### account-offline-skin

Real local WebView2 3D skin render; not proof of all interactions/GPU.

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

Confirmation cancelled.

![settings-appearance-reset-dialog](beta-public/images/settings-appearance-reset-dialog.png)

### settings-reset-dialog

Confirmation cancelled.

![settings-reset-dialog](beta-public/images/settings-reset-dialog.png)

