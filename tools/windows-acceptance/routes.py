"""Each route clicks actual controls and waits for a distinct rendered marker before image capture.
# = AutomationId, + = selected RadioButton/ToggleButton, | separates equivalent locators.
A branch can fail without suppressing independent branches.
"""

# phase, route id, clicks, marker, optional return action. No hidden routes/JS/credentials.
def row(phase, slug, clicks, mark, after=None):
    return (phase, slug, clicks.split(";") if clicks else [], mark, after)

routes = [
    row("oobe", "oobe-welcome", "", "不再显示"),
    row("oobe", "oobe-appearance", "开始", "设置你的外观"),
    row("oobe", "oobe-account", "下一步", "稍后再说"),
    row("oobe", "oobe-directory", "稍后再说", "选择默认游戏目录"),
    row("oobe", "oobe-updates", "下一步", "自动安装更新"),
    row("oobe", "oobe-summary", "下一步", "进入启动器"),
    row("oobe", "home", "进入启动器", "切换到组件板|切换到继续玩"),
    row("home", "home-widgets", "切换到组件板", "+切换到组件板"),
    row("home", "home-edit", "切换布局编辑", "添加小组件|恢复默认布局", "切换布局编辑"),
    row("download", "get-download", "获取", "正式版|重新读取 Mojang 版本清单|读取版本清单失败"),
    row("download", "get-snapshots", "快照", "+快照"),
    row("download", "get-historical", "远古版", "+远古版"),
    row("online", "get-online", "获取;在线资源", "数据源：Modrinth"),
]
for category, slug in [("Mod", "mods"), ("资源包", "resourcepacks"), ("光影", "shaders"), ("数据包", "datapacks"), ("整合包", "modpacks")]:
    routes.append(row("online", "online-" + slug, "分类：" + category, "+分类：" + category))
routes += [
    row("instance", "instance-mods", "实例", "筛选：全部 Mod"),
    row("instance", "instance-enabled-mods", "筛选：已启用 Mod", "+筛选：已启用 Mod"),
    row("instance", "instance-disabled-mods", "筛选：已停用 Mod", "+筛选：已停用 Mod"),
]
for tab, slug in [("资源包", "resourcepacks"), ("光影", "shaders"), ("存档", "worlds"), ("截图", "screenshots")]:
    routes.append(row("assets", "instance-" + slug, ("实例;" if slug == "resourcepacks" else "") + tab, "+" + tab))
routes += [
    row("versions", "versions", "实例;打开全部实例", "返回实例"),
    row("doctor", "doctor-empty", "实例;Meow Doctor 诊断当前实例", "请先选择要检查的实例。"),
    row("settings", "settings-general", "设置;常规设置", "管理游戏目录"),
    row("settings-appearance", "settings-appearance", "设置;外观设置", "主题模式"),
    row("settings-game", "settings-game", "设置;游戏与进程设置", "Java 管理…|Java 运行时"),
    row("settings-java", "java-manager", "设置;游戏与进程设置;Java 管理…", "关闭", "关闭"),
    row("settings-network", "settings-network", "设置;下载与网络设置", "网络代理|CurseForge Key"),
    row("settings-about", "settings-about", "设置;关于与更新", "开始新手引导"),
    row("account", "account", "账户", "添加账户"),
    row("account", "account-menu", "添加账户", "添加离线账户"),
    row("account", "account-offline-dialog", "添加离线账户", "购买 Minecraft"),
    row("account", "account-offline", "TYPE_OFFLINE_NAME;@Button:添加", "MeowGuest"),
    row("skin", "account-offline-skin", "账户;皮肤与披风", "返回账户", "返回账户"),
    row("search", "global-search", "搜索", "#SearchBox|搜索页面、设置、实例、Mod…", "ESC"),
    row("tasks", "task-island", "", "打开任务与通知"),
    row("tasks", "tasks", "打开任务与通知;@RadioButton:任务", "+@RadioButton:任务"),
    row("tasks", "notifications", "@RadioButton:通知", "+@RadioButton:通知", "关闭任务与通知"),
]

# These controls only exist with populated data. Only a missing prerequisite (not a
# blank screenshot, action failure, or missing *destination*) counts as a known gate.
gates = {
    "get-snapshots": ("快照", "No Mojang catalogue is shown on this fresh/offline build."),
    "get-historical": ("远古版", "No Mojang catalogue is shown on this fresh/offline build."),
    "instance-enabled-mods": ("筛选：已启用 Mod", "No installed enabled mod."),
    "instance-disabled-mods": ("筛选：已停用 Mod", "No installed disabled mod."),
}

# IDs in docs/acceptance/ui-routes.md. Empty phases = no scripted runtime evidence;
# even a phase with screenshots is only a sample, never whole-group signoff.
scope = {
    "UI-01": (["oobe"], "Microsoft sign-in, retries, cancellation, browsing an existing directory, replay."),
    "UI-02": (["search","tasks"], "Search results, shortcut/focus, resize/DPI, navigation history and instance switching."),
    "UI-03": (["home","oobe"], "Running game, populated widgets, media session, persisted layout."),
    "UI-04": (["download","online"], "Pack import success/cancel, populated sources, search/breadcrumb restoration."),
    "UI-05": (["download"], "Populated live catalogue, source switching, cached/offline distinctions."),
    "UI-06": ([], "Needs actual game version metadata, loader lists, and disposable install/modify target."),
    "UI-07": (["online"], "Live provider results, source choices, sorting, pagination, install state."),
    "UI-08": ([], "Needs a reachable public project, compatible versions and a disposable install target."),
    "UI-09": (["versions"], "Populated multi-root inventory, switching, rename/hide/archive and persisted results."),
    "UI-10": ([], "Needs valid and broken disposable game instances, Java, local logs and a running game."),
    "UI-11": (["instance"], "Populated enabled/disabled mods and scoped mutation/recovery."),
    "UI-12": (["assets"], "Populated isolated/global resource packs, shaders, worlds, screenshots and datapacks."),
    "UI-13": (["account","skin"], "Authorized premium account, profile changes, friends/capes and sign-out."),
    "UI-14": (["tasks"], "Live task progress, fail/retry/cancel, invites, process termination and read persistence."),
    "UI-15": (["doctor"], "Actual log/Doctor findings, levels, copy and full diagnostic dialog need instance/log fixtures."),
    "UI-16": (["settings","settings-appearance","settings-game","settings-java","settings-network","settings-about"],
              "Developer entitlement, setting persistence, updates/install, export and reset confirmations."),
    "UI-17": ([], "Developer entitlement, signed online configuration and component download/recovery."),
    "UI-18": ([], "Requires authorized online identities and two isolated room endpoints."),
    "D-01": (["oobe","search"], "System browser/picker, startup failure/recovery and persisted preferences."),
    "D-02": ([], "Disposable instances, saved logs, real Java and reversible install/launch fixtures."),
    "D-03": (["settings-java"], "Select/add/cancel Java and invalid/valid runtime outcomes."),
    "D-04": ([], "Disposable data fixtures; native file picker success/cancel and content rollback."),
    "D-05": (["account"], "Microsoft identity/authorization, external browser, profile and social actions."),
    "D-06": ([], "Persistent reset/update and task confirmations on disposable fixtures."),
}
