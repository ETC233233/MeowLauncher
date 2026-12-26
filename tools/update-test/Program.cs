using System.Diagnostics;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using MeowLauncher.WinUI.Services;

// Separate-process entry used only by the fixture below.
if (args.Length == 2 && args[0] == "--probe-update-lock")
{
    try { using var lease = PortableUpdate.AcquireTransaction(args[1]); Environment.ExitCode = 0; }
    catch (UpdateBusyException) { Environment.ExitCode = 13; }
    return;
}
async Task<int> ProbeUpdateLock(string target)
{
    var exe = Environment.ProcessPath!;
    var start = new ProcessStartInfo(exe) { UseShellExecute = false };
    if (Path.GetFileNameWithoutExtension(exe).Equals("dotnet", StringComparison.OrdinalIgnoreCase))
        start.ArgumentList.Add(typeof(PortableUpdate).Assembly.Location);
    start.ArgumentList.Add("--probe-update-lock"); start.ArgumentList.Add(target);
    using var process = Process.Start(start)!;
    using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
    await process.WaitForExitAsync(timeout.Token);
    return process.ExitCode;
}

var root = Path.GetFullPath(Path.Combine("_archive", "update-test-" + Guid.NewGuid().ToString("N")));
Directory.CreateDirectory(root);
int passed = 0;
void Check(bool ok, string name) { if (!ok) throw new Exception(name); Console.WriteLine("PASS " + name); passed++; }
async Task Reject(Func<Task> action, string name)
{ try { await action(); } catch { Check(true, name); return; } throw new Exception("Expected rejection: " + name); }
var names = new[] { "MeowLauncher.WinUI.exe", "MeowLauncher.WinUI.dll", "MeowLauncher.WinUI.pri", "Backend/sidecar.py",
    "MeowLauncher.Updater.exe", "MeowLauncher.Updater.dll", PortableUpdate.ManifestName };
var old = new PortableFileList("1.0.0", names.Concat(["MeowLauncher.obsolete.dll"]).ToArray());
var xbf = new[] { "App.xbf", "MainWindow.xbf", "Themes/AppTheme.xbf", "Themes/WidgetTints.xbf",
    "Views/HomePage.xbf", "Controls/InstancePicker.xbf" };
var next = new PortableFileList("1.0.1", names.Concat(xbf).ToArray());
string NewTarget(string name)
{
    var target = Path.Combine(root, name);
    foreach (var file in old.Files)
    {
        var f = PortableUpdate.SafePath(target, file); Directory.CreateDirectory(Path.GetDirectoryName(f)!);
        File.WriteAllText(f, file == PortableUpdate.ManifestName ? JsonSerializer.Serialize(old) : "old");
    }
    Directory.CreateDirectory(Path.Combine(target, ".minecraft", "saves"));
    File.WriteAllText(Path.Combine(target, ".minecraft", "saves", "keep"), "save");
    File.WriteAllText(Path.Combine(target, "app.json"), "account/preferences");
    return target;
}
var portableTarget = NewTarget("portable-layout");
Check(PortableUpdate.SupportsInPlaceUpdate(portableTarget), "portable layout supports in-place updates");
var installerTarget = NewTarget("mixed-inno-layout");
File.WriteAllText(Path.Combine(installerTarget, "unins001.exe"), "uninstaller");
File.WriteAllText(Path.Combine(installerTarget, "unins001.dat"), "uninstall log");
Check(!PortableUpdate.SupportsInPlaceUpdate(installerTarget), "installer with leftover portable files uses the release page");
File.WriteAllText(Path.Combine(portableTarget, "unins001.dat"), "stray log");
Check(PortableUpdate.SupportsInPlaceUpdate(portableTarget), "stray uninstall log does not disable portable updates");
Check(!PortableUpdate.SupportsInPlaceUpdate(root), "directory without a portable manifest is not updatable");

string Zip(string name, string? evil = null, string? omit = null, string? empty = null)
{
    var file = Path.Combine(root, name + ".zip");
    using var zip = ZipFile.Open(file, ZipArchiveMode.Create);
    var listing = next with { Files = next.Files.Where(path => path != omit).ToArray() };
    foreach (var path in listing.Files)
    {
        using var writer = new StreamWriter(zip.CreateEntry(path).Open());
        writer.Write(path == PortableUpdate.ManifestName ? JsonSerializer.Serialize(listing) : path == empty ? "" : "new");
    }
    if (evil is not null) { using var writer = new StreamWriter(zip.CreateEntry(evil).Open()); writer.Write("evil"); }
    return file;
}
var archive = Zip("valid");
var hash = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(archive))).ToLowerInvariant();
var package = new LauncherPackage("portable-v1", "win-x64", new FileInfo(archive).Length, hash, ["https://example.com/p.zip"]);
await PortableUpdate.VerifyAsync(archive, package); Check(true, "exact size and SHA-256");
await Reject(() => PortableUpdate.VerifyAsync(archive, package with { Sha256 = new string('0', 64) }), "corrupt hash rejected");
await Reject(() => PortableUpdate.VerifyAsync(archive, package with { Size = 1 }), "truncated/oversized download rejected");
foreach (var path in new[] { "../escape", "Assets/../escape", "Assets/a:stream", "Assets/CON.txt", ".minecraft/saves/x", "app.json", "Views/settings.json", "Themes/user.txt", "Controls/private.dll", "Unexpected.xbf" })
    await Reject(() => Task.Run(() => PortableUpdate.SafePath(root, path)), "unsafe path rejected " + path);
await Reject(() => Task.Run(() => PortableUpdate.Extract(Zip("extra", "Assets/extra"), Path.Combine(root, "bad-extra"), "1.0.1")), "undeclared entry rejected");
await Reject(() => Task.Run(() => PortableUpdate.Extract(archive, Path.Combine(root, "bad-version"), "1.0.2")), "wrong version rejected");
await Reject(() => Task.Run(() => PortableUpdate.Extract(Zip("duplicate", "MEOWLAUNCHER.WINUI.EXE"), Path.Combine(root, "bad-dupe"), "1.0.1")), "case-colliding duplicate rejected");
await Reject(() => Task.Run(() => PortableUpdate.Extract(Zip("missing-xbf", omit: "Themes/AppTheme.xbf"),
    Path.Combine(root, "bad-missing-xbf"), "1.0.1")), "new package missing startup XBF rejected");
await Reject(() => Task.Run(() => PortableUpdate.Extract(Zip("empty-xbf", empty: "App.xbf"),
    Path.Combine(root, "bad-empty-xbf"), "1.0.1")), "empty compiled XAML rejected");
var stage = Path.Combine(root, "expanded"); PortableUpdate.Extract(archive, stage, "1.0.1");
var target = NewTarget("success");
await PortableUpdate.ApplyAsync(target, stage, Path.Combine(root, "backup-success"), next, () => Task.FromResult(true));
Check(File.ReadAllText(Path.Combine(target, names[0])) == "new", "successful replacement");
Check(xbf.All(name => File.ReadAllText(PortableUpdate.SafePath(target, name)) == "new"), "compiled application XAML installed in matching directories");
Check(!File.Exists(Path.Combine(target, "MeowLauncher.obsolete.dll")), "obsolete owned file archived");
Check(File.ReadAllText(Path.Combine(target, "app.json")) == "account/preferences" && File.ReadAllText(Path.Combine(target, ".minecraft/saves/keep")) == "save", "preferences and game data preserved");
foreach (var fail in new[] { "replace", "health" })
{
    var dst = NewTarget(fail);
    await Reject(() => PortableUpdate.ApplyAsync(dst, stage, Path.Combine(root, "backup-" + fail), next,
        () => Task.FromResult(false), fail == "replace" ? n => { if (n == 2) throw new IOException("injected write failure"); } : null), fail + " failure reported");
    Check(File.ReadAllText(Path.Combine(dst, names[0])) == "old" && File.Exists(Path.Combine(dst, "MeowLauncher.obsolete.dll")), fail + " restores old program");
    Check(xbf.All(name => !File.Exists(PortableUpdate.SafePath(dst, name))), fail + " removes new owned XBFs during rollback");
}
// An old backup may be the only recovery copy. Never reuse it or rewrite its journal.
var collision = NewTarget("collision");
var prior = Path.Combine(root, "prior-backup");
Directory.CreateDirectory(prior);
File.WriteAllText(Path.Combine(prior, names[1]), "prior");
File.WriteAllText(Path.Combine(prior, "transaction.json"), "original journal");
await Reject(() => PortableUpdate.ApplyAsync(collision, stage, prior, next, () => Task.FromResult(true)),
    "existing backup rejected before modifications");
Check(File.ReadAllText(Path.Combine(prior, "transaction.json")) == "original journal"
    && File.ReadAllText(Path.Combine(prior, names[1])) == "prior"
    && File.ReadAllText(Path.Combine(collision, names[0])) == "old", "collision preserves current install and prior recovery data");

var incomplete = NewTarget("incomplete");
var incompleteBackup = Path.Combine(root, "backup-incomplete");
await Reject(() => PortableUpdate.ApplyAsync(incomplete, stage, incompleteBackup, next, () => Task.FromResult(false),
    n => { if (n == 1) File.Move(Path.Combine(incompleteBackup, names[1]), Path.Combine(root, "detached-backup-fixture")); }),
    "unavailable original is reported");
using (var journal = JsonDocument.Parse(File.ReadAllText(Path.Combine(incompleteBackup, "transaction.json"))))
    Check(journal.RootElement.GetProperty("status").GetString() == "rollback-incomplete"
        && File.ReadAllText(Path.Combine(incomplete, names[0])) == "old", "incomplete rollback is distinct and other originals are restored");
foreach (var alias in new[] { "Assets/COM¹.txt", "LPT².dll", "Backend/com³" })
    await Reject(() => Task.Run(() => PortableUpdate.SafePath(root, alias)), "Windows reserved filename rejected " + alias);
// The contender must fail before touching the target, and ownership remains
// held throughout health and rollback. A different installation may proceed.
var overlap = NewTarget("overlap");
var overlapBackup = Path.Combine(root, "backup-overlap");
await Reject(() => PortableUpdate.ApplyAsync(overlap, stage, overlapBackup, next, async () =>
{
    var rejected = false;
    try
    {
        await PortableUpdate.ApplyAsync(overlap, stage, Path.Combine(root, "contender"), next, () => Task.FromResult(true));
    }
    catch (UpdateBusyException) { rejected = true; }
    Check(rejected && !Directory.Exists(Path.Combine(root, "contender")), "overlapping update refuses target ownership");
    Check(await ProbeUpdateLock(overlap) == 13, "separate update process is rejected during health check");
    await PortableUpdate.ApplyAsync(NewTarget("independent"), stage, Path.Combine(root, "independent-backup"), next,
        () => Task.FromResult(true));
    return false;
}), "first update can still roll back");
Check(File.ReadAllText(Path.Combine(overlap, names[0])) == "old", "rejected contender cannot replace or lose program files");
using (PortableUpdate.AcquireTransaction(overlap))
    Check(true, "target ownership released after rollback");
Check(await ProbeUpdateLock(overlap) == 0, "separate update process can acquire released target");

var healthy = NewTarget("healthy-journal-failure");
var healthyBackup = Path.Combine(root, "backup-healthy-journal-failure");
var warning = await PortableUpdate.ApplyAsync(healthy, stage, healthyBackup, next, () =>
{
    var journal = Path.Combine(healthyBackup, "transaction.json");
    File.Move(journal, journal + ".previous");
    Directory.CreateDirectory(journal); // Deterministic write failure on any test platform.
    return Task.FromResult(true);
});
Check(warning.Length > 0 && File.ReadAllText(Path.Combine(healthy, names[0])) == "new"
    && File.ReadAllText(Path.Combine(healthyBackup, names[0])) == "old", "healthy install survives journal failure and reports warning");
var parsed = UpdateLogic.ParseLauncher(JsonSerializer.Serialize(new { launcher = new { beta = new { version = "1.0.1-01126-2000", package = new { format = package.Format, platform = package.Platform, size = package.Size, sha256 = package.Sha256, urls = package.Urls } } } }));
Check(parsed.Beta?.Package is not null, "signed config package parsed");
Check(UpdateLogic.ParseGitHubReleases("[{\"tag_name\":\"v1.0.1\",\"html_url\":\"https://github.com/o/r/releases/tag/v1.0.1\",\"package\":{}}]").Stable?.Package is null, "GitHub fallback cannot authorize in-place install");
Check(UrlAccel.Apply("https://api.github.com/repos/o/r/releases") == "https://api.github.com/repos/o/r/releases", "GitHub API never wrapped in ghproxy");
Check(UrlAccel.Apply("https://github.com/o/r/releases/download/v1/p.zip").StartsWith(UrlAccel.DefaultHost), "release file acceleration retained");
Check(UrlAccel.Apply("https://evil.example/github.com/p.zip") == "https://evil.example/github.com/p.zip", "lookalike host not accelerated");
Check(UrlAccel.BackendMirror == UrlAccel.DefaultHost, "Horizon receives the default GitHub mirror");
UrlAccel.Host = "mirror.example/path";
Check(UrlAccel.BackendMirror == "https://mirror.example/path/", "Horizon receives the custom mirror prefix");
UrlAccel.Enabled = false;
Check(UrlAccel.BackendMirror == "", "disabled GitHub acceleration clears inherited mirror");
Console.WriteLine($"ALL PASS ({passed}); retained evidence: {root}");
