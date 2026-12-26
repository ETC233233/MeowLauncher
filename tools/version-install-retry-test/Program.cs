using MeowLauncher.WinUI.Services;

var root = Path.GetFullPath(Path.Combine(Path.GetTempPath(), "库 A"));
var req = new VersionInstallRequest("1.21.1", "fabric", "0.16.10", "双人实例", root, "P7dR8mSH", "opaque-version");
void Check(bool condition, string msg) { if (!condition) throw new InvalidOperationException(msg); }
var row = new InstallRetrySlot(req);
foreach (var status in new[] { "进行中", "已完成", "已取消" })
    Check(!row.Available(status) && row.Take(status) == null, "Only failures can replay");
// The picker changes before retry. Check every argument, not just a visible title.
var other = req with { GameRoot = Path.Combine(root, "B"), ApiVersion = "new-selection" };
var replay = row.Take("失败");
Check(replay == req && replay != other && replay.HasApi, "Retry must retain original root/name/loader/API");
Check(!row.Available("失败") && row.Take("失败") == null, "Double-click must not replay twice");
Check(new InstallRetrySlot(replay).Take("失败") == req, "A new failed attempt can be retried independently");
foreach (var bad in new VersionInstallRequest?[] { null, req with { GameRoot = "" }, req with { GameRoot = "relative" },
    req with { InstanceName = "" }, req with { LoaderVersion = "" }, req with { ApiVersion = "" }, req with { ApiProject = "" } })
    Check(new InstallRetrySlot(bad).Take("失败") is null, "Never replay unpinned / unapproved requests");
var vanilla = req with { Loader = "vanilla", LoaderVersion = "", ApiProject = "", ApiVersion = "" };
Check(!vanilla.HasApi && new InstallRetrySlot(vanilla).Take("失败") == vanilla, "Vanilla remains vanilla");
Console.WriteLine("Passed: retry eligibility, exact parameters, fresh attempt, double click, no implicit optional API");

var fixture = Directory.CreateTempSubdirectory();
try
{
    var target = req with { GameRoot = fixture.FullName };
    var notices = 0;
    VersionInstallTasks.Installed += () => notices++;
    await VersionInstallTasks.RunAsync(target);
    var original = TaskCenter.Rows.Single();
    Check(original.Status == "失败" && notices == 0, "Failed install must not publish success");
    await VersionInstallTasks.RunAsync(original.InstallRetry!.Take(original.Status)!);
    var retried = TaskCenter.Rows.Last();
    Check(TaskCenter.Rows.Count == 2 && retried.Status == "已完成" && notices == 1, "Show separate result");
    var sent = App.Backend.Calls;
    Check(sent.Count == 2 && sent[0].id == original.Id && sent[1].id == retried.Id && sent[0].id != sent[1].id,
        "Each backend invocation must receive its own task ID");
    Check(sent.All(call => call.request == target && call.api), "Every backend argument must stay pinned");
    await VersionInstallTasks.RunAsync(target with { GameRoot = Path.Combine(fixture.FullName, "gone") });
    Check(sent.Count == 2 && TaskCenter.Rows.Last().Status == "失败", "Refuse to recreate a vanished root");
    Console.WriteLine("Passed: dispatcher replay, backend arguments, isolated task IDs, missing root");
}
finally { fixture.Delete(true); }

var tempJava = Directory.CreateTempSubdirectory();
try
{
    var customDir = Directory.CreateDirectory(Path.Combine(tempJava.FullName, "我的 Java 17"));
    var java = Path.Combine(customDir.FullName, "java.exe");
    File.WriteAllBytes(java, new byte[] { 1 });
    var prefs = Path.Combine(tempJava.FullName, "app.json");
    var paths = new List<string>();
    bool SaveJava() => JavaInstallContinuation.Register(java, paths,
        () => File.WriteAllText(prefs, System.Text.Json.JsonSerializer.Serialize(new { JavaRuntimePaths = paths })),
        p => System.Text.Json.JsonDocument.Parse(File.ReadAllText(prefs)).RootElement.GetProperty("JavaRuntimePaths")
                .EnumerateArray().Any(row => row.GetString() == p));
    Check(SaveJava() && SaveJava() && paths.Count == 1, "Persist and deduplicate the exact path");
    var failed = new List<string>();
    Check(!JavaInstallContinuation.Register(java, failed, () => { }, _ => false) && failed.Count == 0,
        "Do not claim success on failed save");
    var activeRoot = customDir.FullName;
    async Task<string?> Choose(int major) { await Task.Yield(); activeRoot = tempJava.FullName; return major == 17 ? java : null; }
    int launches = 0;
    Task<string> Launch(string id, string dir, string exe)
    {
        launches++;
        Check(id == "forge" && dir == customDir.FullName && dir != activeRoot && exe == java,
            "Selection change must not redirect the resumed game or rediscover another Java");
        return Task.FromResult("launched");
    }
    Check(await JavaInstallContinuation.RetryAsync(17, "forge", activeRoot, Choose, () => false, Launch) == "launched",
        "Return launch result");
    Check(await JavaInstallContinuation.RetryAsync(21, "forge", customDir.FullName, Choose, () => false, Launch) == null,
        "Cancel must not retry");
    int checks = 0;
    Check(await JavaInstallContinuation.RetryAsync(17, "forge", customDir.FullName, Choose, () => ++checks > 1, Launch) == null
        && launches == 1, "A task cancelled while choosing Java must not launch");
    Console.WriteLine("Passed: custom Java registration, readback, pinned retry, cancellation");
}
finally { tempJava.Delete(true); }
