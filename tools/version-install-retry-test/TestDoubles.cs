// The real dispatcher and request are compiled into this test. Replace only its WinUI sinks and Python transport.
namespace MeowLauncher.WinUI.Models { internal sealed record Unused(); }

namespace MeowLauncher.WinUI.Services
{
    internal sealed record BackendResult(bool Ok, string Message, object? Failure = null);
    internal sealed class Row
    {
        public readonly string Id = Guid.NewGuid().ToString("N");
        public string Status = "进行中", Detail = "";
        public bool IsActive => Status == "进行中";
        public InstallRetrySlot? InstallRetry;
    }
    internal static class TaskCenter
    {
        internal static readonly List<Row> Rows = [];
        internal static Row Add(string title, string detail, string pageTag, object? targetIcon)
        {
            var row = new Row { Detail = detail };
            Rows.Add(row); return row;
        }
        internal static void Fail(Row row, string reason, object? failure = null) => row.Status = "失败";
        internal static void Complete(Row row, string message) => row.Status = "已完成";
        internal static void BuildSteps(Row row, string[] names) { }
        internal static void Step(Row row, int index, int state, double pct, string detail) { }
        internal static void Stats(Row row, double speed, string remaining) { }
        internal static void Progress(Row row, double value, string detail) { }
        internal static void ResetDownloadStats(Row row) { }
    }
    internal static class InstanceIcon { internal static object? ForLoader(string loader) => null; }
    internal static class Diagnostics { internal static string FriendlyMessage(Exception ex) => ex.Message; }
    internal static class App { internal static readonly Transport Backend = new(); }
    internal sealed class Transport
    {
        internal readonly List<(string id, bool api, VersionInstallRequest request)> Calls = [];
        internal Task<BackendResult> InstallVersionAsync(string version, string loader, string loaderVersion,
            IProgress<string> progress, bool withPrereq, string name, string apiVersion, string root, string apiProject, string id)
        {
            Calls.Add((id, withPrereq, new(version, loader, loaderVersion, name, root, apiProject, apiVersion)));
            return Task.FromResult(new BackendResult(Calls.Count > 1, "fixture"));
        }
    }
}
