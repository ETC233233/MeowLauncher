using MeowLauncher.WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.ApplicationModel.DataTransfer;

namespace MeowLauncher.WinUI.Controls;

public sealed partial class DoctorDialog : ContentDialog
{
    private DoctorReport? _report;
    private readonly string _versionId;
    private readonly string _gameRoot;
    private readonly (DateTimeOffset Start, DateTimeOffset End)? _session;
    private bool _closed;

    public DoctorDialog(string versionId, string gameRoot,
        (DateTimeOffset Start, DateTimeOffset End)? session = null)
    {
        InitializeComponent();
        _versionId = versionId;
        _gameRoot = gameRoot;
        _session = session;
        InstanceName.Text = session is { } span
            ? $"{versionId} · {span.Start:MM-dd HH:mm} 启动（检查当次日志和当前 Mod）"
            : versionId;
        Opened += async (_, _) => await ScanAsync();
        Closed += (_, _) => _closed = true;
    }

    private async Task ScanAsync()
    {
        IsPrimaryButtonEnabled = IsSecondaryButtonEnabled = false;
        _report = null;
        SummaryText.Text = "正在检查本地日志和 Mod 依赖…";
        ScopeText.Text = "";
        Scanning.Visibility = Visibility.Visible;
        ResultsScroll.Visibility = CopyStatus.Visibility = Visibility.Collapsed;
        FindingsList.ItemsSource = null;
        try
        {
            var report = await App.Backend.DiagnoseAsync(_versionId, _gameRoot, _session);
            if (_closed) return;
            if (!report.Ok)
            {
                SummaryText.Text = "检查未完成";
                ScopeText.Text = report.Message;
                return;
            }

            _report = report;
            SummaryText.Text = report.Summary;
            ScopeText.Text = report.Scope;
            FindingsList.ItemsSource = report.Findings;
            if (report.Findings.Count > 0)
            {
                ResultsScroll.Visibility = Visibility.Visible;
                ResultsScroll.ChangeView(null, 0, null, true);
            }
            IsPrimaryButtonEnabled = true;
        }
        catch (Exception ex)
        {
            if (_closed) return;
            SummaryText.Text = "检查未完成";
            ScopeText.Text = Diagnostics.FriendlyMessage(ex);
        }
        finally
        {
            if (!_closed)
            {
                Scanning.Visibility = Visibility.Collapsed;
                IsSecondaryButtonEnabled = true;
            }
        }
    }

    private async void Rescan_Click(ContentDialog sender, ContentDialogButtonClickEventArgs args)
    {
        args.Cancel = true;
        await ScanAsync();
    }

    private void Copy_Click(ContentDialog sender, ContentDialogButtonClickEventArgs args)
    {
        args.Cancel = true;
        if (_report is null) return;
        try
        {
            var data = new DataPackage();
            data.SetText(_report.ToClipboardText());
            Clipboard.SetContent(data);
            CopyStatus.Text = "已复制报告，未包含原始日志。";
        }
        catch
        {
            CopyStatus.Text = "剪贴板暂时不可用，请重试。";
        }
        CopyStatus.Visibility = Visibility.Visible;
    }
}
