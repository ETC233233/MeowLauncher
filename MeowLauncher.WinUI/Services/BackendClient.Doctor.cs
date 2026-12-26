using System.Text.Json;

namespace MeowLauncher.WinUI.Services;

public sealed class DoctorFinding
{
    public string Code { get; set; } = "";
    public string Title { get; set; } = "";
    public string Advice { get; set; } = "";
}

public sealed class DoctorReport
{
    public bool Ok { get; set; }
    public string Message { get; set; } = "";
    public string Loader { get; set; } = "";
    public bool Shared { get; set; }
    public int Enabled { get; set; }
    public int Skipped { get; set; }
    public string LogSource { get; set; } = "";
    public int Total { get; set; }
    public List<DoctorFinding> Findings { get; set; } = new();

    public string Summary => Total switch
    {
        0 when LogSource.Length == 0 && Enabled == Skipped => "没有可分析的日志或 Mod",
        0 when Skipped > 0 => "已识别的内容中未发现已知问题",
        0 => "未发现已知问题",
        _ when Total > Findings.Count => $"发现 {Total} 条线索，仅显示前 {Findings.Count} 条",
        _ => $"发现 {Total} 条线索",
    };

    public string Scope => $"{(Loader.Length > 0 ? Loader : "未知加载器")} · 已启用 {Enabled} 个 JAR"
        + (Skipped > 0 ? $"（{Skipped} 个未完整识别）" : "")
        + "\n" + (LogSource.Length > 0 ? LogSource : "没有符合条件的日志")
        + (Shared ? "\n使用共享目录，日志和 Mod 可能来自其他实例。" : "");

    public string ToClipboardText() => string.Join(Environment.NewLine,
        new[] { "Meow Doctor · " + Summary, Scope }
            .Concat(Findings.Select(f => $"[{f.Code}] {f.Title}\n{f.Advice}")));
}

public sealed partial class BackendClient
{
    public async Task<DoctorReport> DiagnoseAsync(string versionId, string gameRoot,
        (DateTimeOffset Start, DateTimeOffset End)? session = null, CancellationToken cancellationToken = default)
    {
        var window = session is { } span ? $" {span.Start.ToUnixTimeMilliseconds()} {span.End.ToUnixTimeMilliseconds()}" : "";
        var result = await RunAsync($"--doctor \"{versionId}\"{window}", TimeSpan.FromSeconds(90),
            gameDir: gameRoot, cancellationToken: cancellationToken);
        if (!result.Success) return new DoctorReport { Message = result.Error };
        try
        {
            return JsonSerializer.Deserialize<DoctorReport>(result.Output, JsonOptions)
                ?? new DoctorReport { Message = "未收到诊断结果。" };
        }
        catch (JsonException)
        {
            return new DoctorReport { Message = "无法解析诊断结果，请检查后端版本。" };
        }
    }
}
