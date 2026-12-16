using System.Diagnostics;
using System.Text;

namespace MeowLauncher.WinUI.Services;

/// <summary>
/// 仅 Debug 生效的分段计时：把“进程启动 → 启动/首页 → 打开获取/下载版本页”的各阶段
/// 追加写到 %LOCALAPPDATA%\MeowLauncher\debug-timeline.log，多次启动都保留（不覆盖），
/// 方便重启电脑后用真实冷启动的数字定位慢在哪一步。Release 构建里所有调用都会被编译器移除。
/// </summary>
internal static class DebugTimeline
{
    private static readonly object Gate = new();
    private static readonly DateTime ProcessStart = SafeStart();
    private static readonly DateTime WallStart = DateTime.Now;
    private static readonly UTF8Encoding Utf8NoBom = new(false);
    private static bool _started;
    private static string _path = "";
    private static double _last;

    private static DateTime SafeStart()
    {
        try { return Process.GetCurrentProcess().StartTime; } catch { return DateTime.Now; }
    }

    private static double SinceStart() => Math.Max(0, (DateTime.Now - ProcessStart).TotalMilliseconds);

    [Conditional("DEBUG")]
    public static void Mark(string label)
    {
        try
        {
            lock (Gate)
            {
                if (!_started)
                {
                    _started = true;
                    var dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MeowLauncher");
                    Directory.CreateDirectory(dir);
                    _path = Path.Combine(dir, "debug-timeline.log");
                    var sb = new StringBuilder();
                    sb.AppendLine($"===== 进程启动 {ProcessStart:yyyy-MM-dd HH:mm:ss.fff} · 首次记录 {WallStart:HH:mm:ss.fff} · pid={Environment.ProcessId} · 版本 {BuildInfo.Current.Display} =====");
                    sb.AppendLine("（毫秒数为距进程启动的累计值，括弧内为距上一条记录的增量；Debug 构建专用）");
                    File.AppendAllText(_path, sb.ToString(), Utf8NoBom);
                }
                var now = SinceStart();
                var delta = _last > 0 ? now - _last : 0;
                _last = now;
                File.AppendAllText(_path, $"{now,8:0} ms  (+{delta,6:0})  {label}\n", Utf8NoBom);
            }
        }
        catch
        {
            // 计时失败不能影响启动/界面。
        }
    }
}
