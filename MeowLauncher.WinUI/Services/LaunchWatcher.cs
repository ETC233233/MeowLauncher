using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using MeowLauncher.WinUI.Models;

namespace MeowLauncher.WinUI.Services;

/// <summary>
/// 退出后收尾任务并按启动设置还原窗口。正常结束只留任务记录，异常退出才提醒。
/// </summary>
public static class LaunchWatcher
{
    private sealed record Tracked(string Version, TaskEntry Task, DateTime StartedAt, string Root)
    {
        public int Pid { get; set; }
        public bool StopRequested { get; set; }
    }

    private static readonly List<Tracked> Items = new();
    private static bool _hooked;

    /// <summary>启动成功后调用：登记这个实例，等它退出。</summary>
    public static void Track(string version, TaskEntry task, int pid, string? root = null)
    {
        if (string.IsNullOrWhiteSpace(version)) return;

        var startedAt = DateTime.Now;
        root ??= "";

        // 调用方常常拿不到 pid（java 是 sidecar 的孙进程，启动返回时还没起来）；
        // 这时从 GameSessions 的运行台账里按实例名补一次，仍补不到才退回轮询。
        if (pid <= 0)
        {
            try { pid = GameSessions.Find(version, root)?.Pid ?? 0; } catch { }
        }

        lock (Items)
        {
            Items.RemoveAll(t => string.Equals(t.Version, version, StringComparison.OrdinalIgnoreCase) && string.Equals(t.Root, root, StringComparison.OrdinalIgnoreCase));
            Items.Add(new Tracked(version, task, startedAt, root) { Pid = pid });
        }
        Hook();
        if (pid > 0)
        {
            WatchProcess(version, task, pid, startedAt, root);
        }
        else
        {
            _ = FindPidThenWatchAsync(version, task, startedAt, root);
        }
    }

    /// <summary>主动结束会产生非零退出码。进程退出事件可能先于后端返回，需提前标记本次游戏。</summary>
    public static async Task<BackendResult> StopAsync(int pid, string version, string root = "")
    {
        Tracked[] targets;
        lock (Items)
        {
            targets = Items.Where(t => pid > 0
                ? t.Pid == pid || (t.Pid <= 0 && GameSessions.Find(t.Version, t.Root)?.Pid == pid)
                : string.Equals(t.Version, version, StringComparison.OrdinalIgnoreCase)
                  && (root.Length == 0 || SameRoot(t.Root, root))).ToArray();
            foreach (var item in targets) item.StopRequested = true;
        }
        var stopped = false;
        try
        {
            var result = await App.Backend.StopGameAsync(pid, version, root);
            stopped = result.Ok;
            return result;
        }
        finally
        {
            if (!stopped)
            {
                lock (Items)
                {
                    foreach (var item in targets) item.StopRequested = false;
                }
            }
        }
    }

    private static bool SameRoot(string a, string b) =>
        a.Length > 0 && b.Length > 0 && string.Equals(
            Path.GetFullPath(a).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar),
            Path.GetFullPath(b).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar),
            StringComparison.OrdinalIgnoreCase);

    /// <summary>
    /// 启动返回时 java 往往还没进运行台账（台账 4 秒刷新一次）：每秒主动刷新找 pid，找到就盯句柄；
    /// 20 秒都没出现（秒退/起不来）就直接收尾，否则任务会永远停在「游戏运行中」。
    /// </summary>
    private static async Task FindPidThenWatchAsync(string version, TaskEntry task, DateTime startedAt, string root)
    {
        for (var i = 0; i < 20; i++)
        {
            await Task.Delay(1000);
            bool tracked;
            lock (Items) tracked = Items.Any(t => ReferenceEquals(t.Task, task));
            if (!tracked) return;
            try { await GameSessions.RefreshAsync(); } catch { }
            var game = GameSessions.Find(version, root);
            if (game is not null && game.Pid > 0)
            {
                lock (Items)
                {
                    var trackedGame = Items.FirstOrDefault(t => ReferenceEquals(t.Task, task));
                    if (trackedGame is null) return;
                    trackedGame.Pid = game.Pid;
                }
                WatchProcess(version, task, game.Pid, startedAt, root);
                return;
            }
        }
        Finish(version, task, null, startedAt, root);
    }

    /// <summary>
    /// 拿得到 pid 时直接盯进程句柄。
    /// 注意：java 是 sidecar 的孙进程，Process.ExitCode 经常读不到，
    /// 所以退回 OpenProcess + GetExitCodeProcess；仍读不到就按「退出码未知」记完成。
    /// </summary>
    private static void WatchProcess(string version, TaskEntry task, int pid, DateTime startedAt, string root)
    {
        if (pid <= 0) return;
        try
        {
            var proc = Process.GetProcessById(pid);
            proc.Exited += (_, _) =>
            {
                int? code = null;
                try { code = proc.ExitCode; } catch { }
                code ??= TryGetExitCode(pid);
                Finish(version, task, code, startedAt, root);
            };
            proc.EnableRaisingEvents = true;
        }
        catch
        {
            // 进程已经退出或拿不到句柄：让 GameSessions 的轮询兜底。
        }
    }

    private const uint ProcessQueryLimitedInformation = 0x1000;

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr OpenProcess(uint access, bool inherit, int pid);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetExitCodeProcess(IntPtr process, out uint exitCode);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr handle);

    /// <summary>进程句柄读退出码（含 STILL_ACTIVE 判定）；拿不到返回 null。</summary>
    private static int? TryGetExitCode(int pid)
    {
        var handle = OpenProcess(ProcessQueryLimitedInformation, false, pid);
        if (handle == IntPtr.Zero) return null;
        try
        {
            if (!GetExitCodeProcess(handle, out var code)) return null;
            return code == 259 ? null : unchecked((int)code); // 259 = STILL_ACTIVE
        }
        finally
        {
            CloseHandle(handle);
        }
    }

    private static void Finish(string version, TaskEntry task, int? exitCode, DateTime startedAt, string root)
    {
        bool requested;
        lock (Items)
        {
            var index = Items.FindIndex(t => ReferenceEquals(t.Task, task));
            if (index < 0) return;
            requested = Items[index].StopRequested;
            Items.RemoveAt(index);
        }

        // 轮询拿不到退出码，不能仅凭运行时间短就断定崩溃。
        var crashed = HasCrashReport(version, startedAt, root);
        App.MainWindow?.DispatcherQueue.TryEnqueue(() =>
        {
            if (crashed) TaskCenter.Fail(task, "游戏异常退出，检测到崩溃报告。" +
                (exitCode.HasValue ? $"\n退出码 {exitCode}" : ""));
            else if (!requested && exitCode is int code && code != 0)
                TaskCenter.Fail(task, $"游戏异常退出（退出码 {code}），请查看日志。");
            else TaskCenter.Complete(task, "游戏已结束", silent: true);
            App.MainWindow?.RestoreFromGame();
        });
    }

    /// <summary>退出后检查 crash-reports 与 hs_err_pid*.log 是否有比启动更新的文件。</summary>
    private static bool HasCrashReport(string version, DateTime startedAt, string rootHint)
    {
        try
        {
            foreach (var root in CandidateRoots(rootHint))
            {
                var cr = Path.Combine(root, "crash-reports");
                if (Directory.Exists(cr))
                {
                    foreach (var f in Directory.EnumerateFiles(cr))
                    {
                        try { if (File.GetLastWriteTime(f) > startedAt) return true; } catch { }
                    }
                }

                try
                {
                    foreach (var f in Directory.EnumerateFiles(root, "hs_err_pid*.log"))
                    {
                        try { if (File.GetLastWriteTime(f) > startedAt) return true; } catch { }
                    }
                }
                catch { }

                var verDir = Path.Combine(root, "versions", version);
                if (Directory.Exists(verDir))
                {
                    try
                    {
                        foreach (var f in Directory.EnumerateFiles(verDir, "hs_err_pid*.log"))
                        {
                            try { if (File.GetLastWriteTime(f) > startedAt) return true; } catch { }
                        }
                    }
                    catch { }

                    // 隔离实例的 run_dir 就是 versions/<id>，崩溃报告落在它自己的 crash-reports 里。
                    var verCr = Path.Combine(verDir, "crash-reports");
                    if (Directory.Exists(verCr))
                    {
                        try
                        {
                            foreach (var f in Directory.EnumerateFiles(verCr))
                            {
                                try { if (File.GetLastWriteTime(f) > startedAt) return true; } catch { }
                            }
                        }
                        catch { }
                    }
                }
            }
        }
        catch { }
        return false;
    }

    private static IEnumerable<string> CandidateRoots(string? rootHint)
    {
        // 已知本次游戏目录时，不把其他目录的崩溃报告归给它。
        if (!string.IsNullOrWhiteSpace(rootHint))
        {
            yield return GameDirectoryResolver.Normalize(rootHint);
            yield break;
        }
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        string? home = null;
        try { home = AppPreferencesStore.Load().HomeSelectedRoot; } catch { }
        foreach (var raw in new[] { home, Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), ".minecraft") })
        {
            if (string.IsNullOrWhiteSpace(raw)) continue;
            var norm = Services.GameDirectoryResolver.Normalize(raw);
            if (norm.Length > 0 && seen.Add(norm)) yield return norm;
        }
    }

    private static void Hook()
    {
        if (_hooked) return;
        _hooked = true;
        GameSessions.Changed += OnChanged;
    }

    private static void OnChanged()
    {
        List<Tracked> exited;
        lock (Items)
        {
            if (Items.Count == 0) return;
            exited = Items.Where(t => t.Pid > 0 && !GameSessions.IsRunning(t.Version, t.Root)).ToList();
        }

        if (exited.Count == 0) return;
        foreach (var t in exited) Finish(t.Version, t.Task, null, t.StartedAt, t.Root);
    }
}
