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
