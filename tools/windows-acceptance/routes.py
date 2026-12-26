"""Each route clicks actual controls and waits for a distinct rendered marker before image capture.
# = AutomationId, + = selected RadioButton/ToggleButton, | separates equivalent locators.
A branch can fail without suppressing independent branches.
"""
from local_fixture import INSTANCE, NESTED, NESTED_HINT, MOD, PACK, SHADER, WORLD, SHOT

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
    row("home", "home-edit", "@Button:切换布局编辑", "@Button:完成布局编辑|拖拽卡片调整位置 · 右键改尺寸或隐藏|+#LayoutButton", "@Button:完成布局编辑|#LayoutButton"),
    row("home-resize", "home-widget-resize", "#NavHome;切换到组件板;RESIZE_HOME", "+切换到组件板&&切换布局编辑", "RESTORE_HOME"),
    row("home-reentry", "home-widget-reentry", "#NavInstance;#NavHome;切换到组件板", "+切换到组件板&&切换布局编辑"),
    row("download", "get-download", "#NavGet", "正式版|重新读取 Mojang 版本清单|读取版本清单失败"),
    row("download", "get-snapshots", "快照", "+快照"),
    row("download", "get-historical", "远古版", "+远古版"),
    row("download-detail", "version-detail", "#NavGet;下载版本;?正式版;FIRST_LIST:VersionList", "开始下载并安装此版本", "下载版本"),
    row("download-detail-controls", "version-detail-invalid-name", "#NavGet;下载版本;?正式版;FIRST_LIST:VersionList;TYPE_EDIT:#InstanceName:invalid/name", "!开始下载并安装此版本", "下载版本"),
    row("online", "get-online", "#NavGet;在线资源", "数据源：Modrinth"),
    row("online-source-menu", "online-source-menu", "数据源：Modrinth", "官方", "ESC"),
]
for category, slug in [("Mod", "mods"), ("资源包", "resourcepacks"), ("光影", "shaders"), ("数据包", "datapacks"), ("整合包", "modpacks")]:
    routes.append(row("online", "online-" + slug, "分类：" + category, "+分类：" + category))
routes += [
    row("online-detail", "online-project-detail", "#NavGet;在线资源;分类：Mod;FIRST_LIST:ResultsList", "在浏览器打开项目页", "在线资源"),
    row("instance", "instance-mods", "#NavInstance", "尚未选择实例&&前往选择实例&&!筛选：全部 Mod&&!检查 Mod 更新"),
    row("instance", "instance-enabled-mods", "筛选：已启用 Mod", "+筛选：已启用 Mod"),
    row("instance", "instance-disabled-mods", "筛选：已停用 Mod", "+筛选：已停用 Mod"),
]
for tab, slug in [("资源包", "resourcepacks"), ("光影", "shaders"), ("存档", "worlds"), ("截图", "screenshots")]:
    routes.append(row("assets", "instance-" + slug, ("#NavInstance;" if slug == "resourcepacks" else "") + tab, "+" + tab+"&&尚未选择实例"))
routes += [
    row("versions", "versions", "#NavInstance;打开全部实例", "返回实例"),
    row("doctor", "doctor-empty", "#NavInstance", "尚未选择实例&&!Meow Doctor 诊断当前实例"),
    row("settings", "settings-general", "#NavSettings;常规设置", "管理游戏目录"),
    row("settings-appearance", "settings-appearance", "#NavSettings;外观设置", "主题模式"),
    row("settings-game", "settings-game", "#NavSettings;游戏与进程设置", "Java 管理…|Java 运行时"),
    row("settings-java", "java-manager", "#NavSettings;游戏与进程设置;Java 管理…", "关闭", "关闭"),
    row("settings-java", "java-install-system-choice", "#NavSettings;游戏与进程设置;Java 管理…;下载所选 Java…", "+#JavaInstallSystemDestination&&@Button:安装到系统目录"),
    row("settings-java", "java-install-custom-choice", "#JavaInstallCustomDestination", "+#JavaInstallCustomDestination&&@Button:选择文件夹…", "@Button:取消"),
    row("settings-network", "settings-network", "#NavSettings;下载与网络设置", "网络代理|CurseForge Key"),
    row("settings-about", "settings-about", "#NavSettings;关于与更新", "开始新手引导"),
    row("account", "account", "#NavAccount", "添加账户"),
    row("account-menu", "account-menu", "#NavAccount;添加账户", "添加离线账户", "ESC"),
    row("account-dialog", "account-offline-dialog", "#NavAccount;添加账户;添加离线账户", "购买 Minecraft", "取消"),
    row("account-offline", "account-offline", "#NavAccount;添加账户;添加离线账户;TYPE_OFFLINE_NAME;@Button:添加", "MeowGuest"),
    row("skin", "account-offline-skin", "#NavAccount;皮肤与披风", "返回账户", "返回账户"),
    row("search", "global-search", "搜索", "#SearchBox|搜索页面、设置、实例、Mod…", "ESC"),
    row("tasks", "task-island", "#NavHome", "#Trigger"),
    row("tasks", "tasks", "#Trigger;@RadioButton:任务", "+@RadioButton:任务"),
    row("tasks", "notifications", "@RadioButton:通知", "+@RadioButton:通知", "关闭任务与通知"),
    row("settings-appearance-reset", "settings-appearance-reset-dialog", "#NavSettings;外观设置;SCROLL_TO:恢复默认外观", "@Button:取消", "取消"),
    row("settings-reset", "settings-reset-dialog", "#NavSettings;关于与更新;SCROLL_TO:@Button:重置设置", "@Button:取消&&恢复默认设置", "取消"),
    row("fixture-list", "fixture-versions", "FIXTURE;#NavInstance;打开全部实例;重新扫描本地实例;#NavInstance;打开全部实例", INSTANCE+"&&返回实例"),
    row("fixture-nested", "fixture-nested-row", "NESTED_FIXTURE;重新扫描本地实例", NESTED+"，嵌套目录|"+NESTED+"&&嵌套目录|"+NESTED+"，嵌套目录&&"+INSTANCE),
    row("fixture-nested", "fixture-nested-hint", NESTED+"，嵌套目录|"+NESTED, NESTED_HINT+"&&@Button:知道了", "@Button:知道了"),
    row("fixture-detail", "fixture-version-details", "#NavInstance;打开全部实例;"+INSTANCE, "查看实例日志", "?设为当前实例"),
    row("fixture-detail", "fixture-rename-dialog", "重命名实例", "@Button:取消", "取消"),
    row("fixture-detail", "fixture-archive-dialog", "归档实例", "@Button:取消", "取消"),
    row("fixture-logs", "fixture-game-log", "#NavInstance;打开全部实例;"+INSTANCE+";查看实例日志", "选择日志文件&&[12:00:00] [main/INFO]: CI UI fixture log, not a game run."),
    row("fixture-doctor", "fixture-doctor", "#NavInstance;Meow Doctor 诊断当前实例", "复制报告", "关闭"),
    row("fixture-mods", "fixture-mods", "#NavInstance;Mod 管理", MOD+"|CI-Fixture-Mod.jar"),
    row("fixture-mods", "fixture-enabled-mods", "筛选：已启用 Mod", "+筛选：已启用 Mod"),
    row("fixture-mods", "fixture-disabled-mods", "筛选：已停用 Mod", "+筛选：已停用 Mod"),
    row("fixture-assets-packs", "fixture-resourcepacks", "#NavInstance;资源包", PACK+"|CI-Fixture-Resource"),
    row("fixture-assets-shaders", "fixture-shaders", "#NavInstance;光影", SHADER+"|CI-Fixture-Shader"),
    row("fixture-assets-worlds", "fixture-worlds", "#NavInstance;存档", WORLD),
    row("fixture-assets-shots", "fixture-screenshots", "#NavInstance;截图", SHOT+"|CI-Fixture-Not-Gameplay"),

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
    "UI-03": (["home","oobe","home-resize","home-reentry"], "Running game, populated widgets, media session, persisted layout."),
    "UI-04": (["download","online","online-source-menu"], "Pack import success/cancel, populated sources, search/breadcrumb restoration."),
    "UI-05": (["download"], "Populated live catalogue, source switching, cached/offline distinctions."),
    "UI-06": (["download-detail","download-detail-controls"], "Requires reachable real catalogue/loader metadata; actual install and change not claimed."),
    "UI-07": (["online","online-source-menu"], "Live provider results, source choices, sorting, pagination, install state."),
    "UI-08": (["online-detail"], "Requires reachable public project; project install not claimed."),
    "UI-09": (["versions","fixture-list","fixture-detail","fixture-nested"], "Populated multi-root inventory, switching, rename/hide/archive and persisted results."),
    "UI-10": (["fixture-detail"], "Needs valid and broken disposable game instances, Java, local logs and a running game."),
    "UI-11": (["instance","fixture-mods"], "Populated enabled/disabled mods and scoped mutation/recovery."),
    "UI-12": (["assets","fixture-assets-packs","fixture-assets-shaders","fixture-assets-worlds","fixture-assets-shots"], "Populated isolated/global resource packs, shaders, worlds, screenshots and datapacks."),
    "UI-13": (["account","account-menu","account-dialog","account-offline","skin"], "Authorized premium account, profile changes, friends/capes and sign-out."),
    "UI-14": (["tasks"], "Live task progress, fail/retry/cancel, invites, process termination and read persistence."),
    "UI-15": (["doctor","fixture-doctor","fixture-logs"], "Actual log/Doctor findings, levels, copy and full diagnostic dialog need instance/log fixtures."),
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


def public_beta_routes():
    """Same actual click driver, but public channel does not expose Review Doctor.
    Populate the disposable fixture before creating any account, so one intentional
    no-account launch can produce a legitimate failure record without game download."""
    normal=[r for r in routes if r[1] not in {"doctor-empty","fixture-doctor"}]
    fixtures=[r for r in normal if r[1].startswith("fixture-")]
    ordinary=[r for r in normal if not r[1].startswith("fixture-")]
    output=[]
    for phase,slug,clicks,mark,after in ordinary:
        if slug=="oobe-updates":
            clicks=clicks+["DISABLE_UPDATE_CHECK"]
        if slug=="account":
            # Deliberately fail a real launch on the non-executable fixture while
            # still signed out. Backend rejects absent auth before core/game repair.
            output.extend(fixtures)
            # LaunchInstanceAsync navigates Home, so do not place this action
            # between the dependent fixture detail/rename/archive dialogs.
            output.append(row("public-doctor-gate","public-failed-launch-doctor-absent",
                              "#NavAccount;ASSERT_SIGNED_OUT;#NavInstance;打开全部实例;"+INSTANCE+";#DetailLaunch|@Button:启动游戏|@Button:启动该版本;OPEN_FAILED_TASK",
                              INSTANCE+"&&复制诊断信息","关闭任务与通知"))
        output.append((phase,slug,clicks,mark,after))
        if slug=="home":
            output.append(row("home", "home-clean", "WAIT_STARTUP_TOAST",
                              "切换到组件板|切换到继续玩"))
    return output
