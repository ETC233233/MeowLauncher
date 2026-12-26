using System.Diagnostics;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace MeowLauncher.WinUI.Services;

/// <summary>
/// 启动前的文件体检：缺 jar / 库 / 资源时先拦住，自动补全。
/// 补全过程中弹一个带进度条的对话框，不让界面看起来卡死。
/// </summary>
public static class VersionHealth
{
    public static async Task<bool> EnsureReadyAsync(string versionId, XamlRoot? root = null, string gameRoot = "", IProgress<string>? stageProgress = null, string? taskId = null)
    {
        if (string.IsNullOrWhiteSpace(versionId)) return false;
        root ??= App.MainWindow?.Content?.XamlRoot;
        if (root is null) return true;

        VerifyResult check;
        try
        {
            check = await App.Backend.VerifyVersionAsync(versionId, gameRoot, taskId);
        }
        catch (Exception ex)
        {
            if (TaskCenter.IsCancelled(taskId)) return false;
            Debug.WriteLine($"verify failed: {ex}");
            await new ContentDialog { Title = "无法验证实例文件", Content = "文件检查未完成，已停止启动。请检查目录权限后重试。", CloseButtonText = "返回", XamlRoot = root }.ShowAsync();
            return false;
        }
        if (TaskCenter.IsCancelled(taskId)) return false;
        if (!check.Ok)
        {
            await new ContentDialog { Title = "无法验证实例文件", Content = check.Message, CloseButtonText = "返回", XamlRoot = root }.ShowAsync();
            return false;
        }
        if (check.Clean && check.Missing <= 0) return true;

        if (stageProgress is not null)
        {
            stageProgress.Report("正在自动补全缺失文件…");
            BackendResult outcome;
            try { outcome = await App.Backend.RepairVersionAsync(versionId, stageProgress, gameRoot, taskId); }
            catch (Exception ex) { outcome = new BackendResult(false, Diagnostics.FriendlyMessage(ex)); }
            if (TaskCenter.IsCancelled(taskId)) return false;
            if (outcome.Ok) return true;
            await new ContentDialog
            {
                Title = "补全没有完成", Content = outcome.Message, CloseButtonText = "返回", XamlRoot = root,
            }.ShowAsync();
            return false;
        }

        return await RepairWithDialogAsync(versionId, root, gameRoot, taskId);
    }

    /// <summary>实例页手动校验。先展示结果，用户确认后才下载和替换缺失或损坏的文件。</summary>
    public static async Task InspectAsync(string versionId, XamlRoot root, string gameRoot)
    {
        using var cancel = new CancellationTokenSource();
        var bar = new ProgressBar { IsIndeterminate = true };
        var label = new TextBlock { Text = "正在校验本地游戏文件…", TextWrapping = TextWrapping.Wrap };
        var body = new StackPanel { Spacing = 12, MinWidth = 300 };
        body.Children.Add(bar);
        body.Children.Add(label);
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = $"校验「{versionId}」",
            Content = body,
            CloseButtonText = "取消",
            DefaultButton = ContentDialogButton.Close,
        };
        dialog.Opened += async (_, _) =>
        {
            try
            {
                var check = await App.Backend.VerifyVersionAsync(versionId, gameRoot, cancellationToken: cancel.Token);
                if (cancel.IsCancellationRequested) return;
                label.Text = check.Message;
                if (check.Ok && (!check.Clean || check.Missing > 0))
                {
                    var samples = check.Samples?.Take(5).Select(item => item.Name).ToArray();
                    if (samples is { Length: > 0 }) label.Text += "\n\n" + string.Join("\n", samples);
                    label.Text += "\n\n修复可能联网下载并替换游戏文件。不会删除存档或 Mod。";
                    dialog.PrimaryButtonText = "下载并修复";
                }
            }
            catch (Exception ex)
            {
                if (!cancel.IsCancellationRequested) label.Text = Diagnostics.FriendlyMessage(ex);
            }
            finally
            {
                if (!cancel.IsCancellationRequested)
                {
                    bar.Visibility = Visibility.Collapsed;
                    dialog.CloseButtonText = "关闭";
                }
            }
        };
        var result = await dialog.ShowAsync();
        cancel.Cancel();
        if (result != ContentDialogResult.Primary) return;
        if (GameSessions.IsRunning(versionId, gameRoot))
        {
            TaskCenter.PostFeedback(InfoBarSeverity.Warning, "实例正在运行", "请结束游戏后再修复。");
            return;
        }
        if (await RepairWithDialogAsync(versionId, root, gameRoot, null))
            TaskCenter.PostFeedback(InfoBarSeverity.Success, "修复完成", $"「{versionId}」已通过文件校验。");
    }

    private static async Task<bool> RepairWithDialogAsync(string versionId, XamlRoot root, string gameRoot, string? taskId)
    {
        var bar = new ProgressBar { Minimum = 0, Maximum = 100, Value = 0, Height = 4 };
        var label = new TextBlock { Text = "正在检查缺哪些文件…", TextWrapping = TextWrapping.Wrap };
        var body = new StackPanel { Spacing = 14, MinWidth = 360 };
        body.Children.Add(label);
        body.Children.Add(bar);

        var progressDialog = new ContentDialog
        {
            Title = "正在补全文件",
            Content = body,
            XamlRoot = root,
        };
        var showTask = progressDialog.ShowAsync();

        var progress = new Progress<string>(stage =>
        {
            var text = stage ?? "";
            var split = text.IndexOf('|');
            if (split > 0 && int.TryParse(text[..split], out var pct))
            {
                if (pct > 0) bar.Value = pct;
                var rest = text[(split + 1)..];
                if (!string.IsNullOrWhiteSpace(rest)) label.Text = rest;
            }
            else if (!string.IsNullOrWhiteSpace(text))
            {
                label.Text = text;
            }
        });

        BackendResult repair;
        try
        {
            repair = await App.Backend.RepairVersionAsync(versionId, progress, gameRoot, taskId);
        }
        catch (Exception ex)
        {
            repair = new BackendResult(false, Diagnostics.FriendlyMessage(ex));
        }
        finally
        {
            progressDialog.Hide();
            try { await showTask; } catch { }
        }

        if (TaskCenter.IsCancelled(taskId)) return false;
        if (repair.Ok) return true;

        await new ContentDialog
        {
            Title = "补全没有完成",
            Content = new TextBlock { Text = repair.Message, TextWrapping = TextWrapping.Wrap },
            CloseButtonText = "知道了",
            XamlRoot = root,
        }.ShowAsync();
        return false;
    }
}
