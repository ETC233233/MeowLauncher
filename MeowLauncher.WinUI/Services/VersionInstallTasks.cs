using MeowLauncher.WinUI.Models;

namespace MeowLauncher.WinUI.Services;

internal static class VersionInstallTasks
{
    internal static event Action? Installed;

    internal static async Task RunAsync(VersionInstallRequest request)
    {
        var task = TaskCenter.Add($"安装 {request.InstanceName}", "检查安装目录", "download",
            targetIcon: InstanceIcon.ForLoader(request.Loader));
        if (!request.IsPinned || !Directory.Exists(request.GameRoot))
        {
            TaskCenter.Fail(task, "找不到原安装目录或版本信息不完整，请重新选择安装目标。");
            return;
        }
        task.InstallRetry = new InstallRetrySlot(request);
        var progress = new Progress<string>(line =>
        {
            if (!task.IsActive) return;
            var raw = line ?? "";
            // 结构化事件：@steps 步骤名 / @step 单步状态 / @stat 速度与剩余文件；其余仍是旧的「百分比|文案」。
            if (raw.StartsWith("@steps|", StringComparison.Ordinal))
            {
                var names = raw[7..].Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
                if (names.Length > 0) TaskCenter.BuildSteps(task, names);
                return;
            }
            if (raw.StartsWith("@step|", StringComparison.Ordinal))
            {
                var f = raw[6..].Split('|', 4);
                if (f.Length >= 4 && int.TryParse(f[0], out var idx) && int.TryParse(f[1], out var state)
                    && TryReadProgress(f[2], out var spct))
                {
                    TaskCenter.Step(task, idx, state, spct, f.Length > 3 ? f[3] : "");
                }
                return;
            }
            if (raw.StartsWith("@stat|", StringComparison.Ordinal))
            {
                var f = raw[6..].Split('|', 4);
                if (f.Length >= 4 && TryReadProgress(f[0], out var overall))
                {
                    var speed = TryReadProgress(f[1], out var sp) ? sp : 0;
                    TaskCenter.Stats(task, speed, "");
                    TaskCenter.Progress(task, overall, task.Detail);
                }
                return;
            }
            var parts = raw.Split('|', 2);
            if (parts.Length == 2 && TryReadProgress(parts[0], out var pct) && pct > 0)
            {
                TaskCenter.ResetDownloadStats(task);
                TaskCenter.Progress(task, pct, parts[1]);
            }
        });
        BackendResult result;
        try
        {
            // Sidecar performs its usual destination/name conflict checks on every attempt.
            result = await App.Backend.InstallVersionAsync(request.VersionId, request.Loader, request.LoaderVersion,
                progress, request.HasApi, request.InstanceName, request.ApiVersion, request.GameRoot,
                request.ApiProject, task.Id);
        }
        catch (Exception ex)
        {
            TaskCenter.Fail(task, Diagnostics.FriendlyMessage(ex));
            return;
        }
        if (!task.IsActive) return;
        if (!result.Ok) { TaskCenter.Fail(task, result.Message, result.Failure); return; }
        TaskCenter.Complete(task, result.Message ?? "安装完成");
        Installed?.Invoke();
    }

    private static bool TryReadProgress(string text, out double value) =>
        double.TryParse(text, System.Globalization.NumberStyles.Float,
            System.Globalization.CultureInfo.InvariantCulture, out value);
}
