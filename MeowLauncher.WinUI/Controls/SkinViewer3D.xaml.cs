using System;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.Web.WebView2.Core;

namespace MeowLauncher.WinUI.Controls;

/// <summary>
/// 用开源 skinview3d（WebView2 内嵌本地页面）渲染 3D 皮肤，支持 classic/slim、披风与拖拽旋转。
/// 资源全部落在 Assets/skinviewer（本地 vendor）；未完成真实 3D 渲染时显示提示，不把加载页面误报为皮肤就绪。
/// </summary>
public sealed partial class SkinViewer3D : UserControl
{
    private const string VirtualHost = "meowskin";
    private static readonly Uri PageUri = new($"https://{VirtualHost}/index.html");

    /// <summary>皮肤 PNG 的本地绝对路径（与账户页同来源，sidecar 的 skin_*.png）。</summary>
    public static readonly DependencyProperty SkinPathProperty = DependencyProperty.Register(
        nameof(SkinPath), typeof(string), typeof(SkinViewer3D),
        new PropertyMetadata(null, (d, _) => ((SkinViewer3D)d).QueuePush()));

    /// <summary>true = 纤细（Alex）3 像素手臂。</summary>
    public static readonly DependencyProperty SlimProperty = DependencyProperty.Register(
        nameof(Slim), typeof(bool), typeof(SkinViewer3D),
        new PropertyMetadata(false, (d, _) => ((SkinViewer3D)d).QueuePush()));

    /// <summary>披风图片地址（http(s) 或本地文件路径）；为空则不显示披风。</summary>
    public static readonly DependencyProperty CapeUrlProperty = DependencyProperty.Register(
        nameof(CapeUrl), typeof(string), typeof(SkinViewer3D),
        new PropertyMetadata(string.Empty, (d, _) => ((SkinViewer3D)d).QueuePush()));

    /// <summary>初始视角（度），0 = 正面，默认 -30。</summary>
    public static readonly DependencyProperty YawProperty = DependencyProperty.Register(
        nameof(Yaw), typeof(double), typeof(SkinViewer3D),
        new PropertyMetadata(25d, (d, _) => ((SkinViewer3D)d).ApplyYaw()));

    private bool _requested;
    private bool _initialized;
    private bool _ready;
    private bool _failed;
    private bool _pushing, _pushAgain, _skinApplied;
    private int _requestId;
    private TaskCompletionSource<bool>? _skinAck;

    public SkinViewer3D()
    {
        App.Trace("[SkinViewer3D] InitializeComponent begin");
        InitializeComponent();
        App.Trace("[SkinViewer3D] InitializeComponent complete");
        Loaded += (_, _) => TryStartPreview();
        SizeChanged += (_, _) => { if (!_initialized) TryStartPreview(); };
    }

    public string? SkinPath
    {
        get => (string?)GetValue(SkinPathProperty);
        set => SetValue(SkinPathProperty, value);
    }

    public bool Slim
    {
        get => (bool)GetValue(SlimProperty);
        set => SetValue(SlimProperty, value);
    }

    public string CapeUrl
    {
        get => (string)GetValue(CapeUrlProperty);
        set => SetValue(CapeUrlProperty, value);
    }

    public double Yaw
    {
        get => (double)GetValue(YawProperty);
        set => SetValue(YawProperty, value);
    }

    /// <summary>true 表示当前由 WebView2 渲染。</summary>
    public bool IsUsingWebView => _ready && !_failed && _skinApplied;
    public bool IsUnavailable => _failed;

    /// <summary>Host may show an existing local static preview outside the WebView tree.</summary>
    public event Action? PreviewUnavailable;

    /// <summary>改完皮肤/披风后强制把当前属性再下发一次，不重建 WebView。</summary>
    public void ForceRefresh()
    {
        QueuePush();
    }

    // AccountPage constructs its hidden skin view when the page is loaded. A
    // WebView created under a collapsed ancestor may not yet have a CoreWebView2.
    // Initialize only once that view was explicitly opened and has a layout.
    public void StartPreview()
    {
        _requested = true;
        if (_failed) PreviewUnavailable?.Invoke();
        else TryStartPreview();
    }

    private void TryStartPreview()
    {
        if (!_requested || !IsLoaded || ActualWidth < 1 || ActualHeight < 1) return;
        if (_initialized)
        {
            if (_ready) QueuePush();
            return;
        }
        _ = InitializePreviewAsync();
    }

    private async Task InitializePreviewAsync()
    {
        _initialized = true;
        App.Trace("[SkinViewer3D] Visible skin view; initializing WebView2");
        try
        {
            // Same realization order as the working onboarding WebView:
            // keep the control in layout while its background initialization runs.
            Web.Opacity = 0;
            Web.Visibility = Visibility.Visible;
            // Onboarding succeeds on the same hosts using the default
            // environment. Do not pass the separately prewarmed offscreen
            // renderer environment to this interactive WebView.
            await Web.EnsureCoreWebView2Async();
            App.Trace("[SkinViewer3D] Default EnsureCoreWebView2Async returned; checking core");

            // EnsureCoreWebView2Async can complete before the property appears;
            // onboarding already guards this exact null-reference path.
            var core = Web.CoreWebView2;
            for (var attempt = 0; core is null && attempt < 50; attempt++)
            {
                await Task.Delay(100);
                core = Web.CoreWebView2;
            }
            if (core is null)
            {
                Fail("WebView2 初始化返回后 5 秒内 CoreWebView2 仍未就绪");
                return;
            }
            App.Trace("[SkinViewer3D] CoreWebView2 initialized");

            var folder = Path.Combine(AppContext.BaseDirectory, "Assets", "skinviewer");
            if (!File.Exists(Path.Combine(folder, "index.html")))
            {
                Fail("本地渲染资源缺失");
                return;
            }

            core.SetVirtualHostNameToFolderMapping(VirtualHost, folder, CoreWebView2HostResourceAccessKind.Allow);
            var settings = core.Settings;
            if (settings is null)
            {
                Fail("CoreWebView2 已就绪但无法取得 Settings");
                return;
            }
            settings.AreDefaultContextMenusEnabled = false;
            settings.AreDevToolsEnabled = false;
            settings.IsZoomControlEnabled = false;
            settings.IsStatusBarEnabled = false;
            core.WebMessageReceived += OnWebMessage;
            try { Web.DefaultBackgroundColor = StageBackdropColor(); } catch { /* 旧运行时忽略 */ }
            try { Root.ActualThemeChanged += (_, _) => { try { Web.DefaultBackgroundColor = StageBackdropColor(); } catch { /* ignore */ } }; } catch { /* ignore */ }

            Web.Source = PageUri;
            Web.Visibility = Visibility.Visible;
            Web.Opacity = 1;
            App.Trace("[SkinViewer3D] Local renderer navigation started");

            // 8 秒没收到 ready 才显示错误：首次冷启动 + 1.1MB 脚本，慢盘/杀软扫描时 3 秒不够
            _ = WatchdogAsync();
        }
        catch (Exception ex)
        {
            Fail($"{ex.GetType().Name}: {ex.Message}");
        }
    }

    private async Task WatchdogAsync()
    {
        await Task.Delay(8000);
        if (!_ready && !_failed)
        {
            Fail("WebView2 8 秒内未收到渲染器就绪消息");
        }
    }

    /// <summary>
    /// WebView2 的面画不出圆角、也做不到真透明，所以用「卡片底色 + 壁纸底色」按卡片自身透明度混出一个不透明底，
    /// 让 3D 视口看起来就是卡片的一部分，而不是一块突兀的深色方块。
    /// </summary>
    private Windows.UI.Color StageBackdropColor()
    {
        var light = Root.ActualTheme == ElementTheme.Light;
        var baseColor = light
            ? Windows.UI.Color.FromArgb(255, 0xF2, 0xF3, 0xF6)
            : Windows.UI.Color.FromArgb(255, 0x0B, 0x0D, 0x11);

        try
        {
            if (Application.Current.Resources.TryGetValue("AppCardBrush", out var raw)
                && raw is SolidColorBrush card && card.Color.A > 0 && card.Color.A < 255)
            {
                var c = card.Color;
                double a = c.A / 255.0;
                return Windows.UI.Color.FromArgb(
                    255,
                    (byte)Math.Round(c.R * a + baseColor.R * (1 - a)),
                    (byte)Math.Round(c.G * a + baseColor.G * (1 - a)),
                    (byte)Math.Round(c.B * a + baseColor.B * (1 - a)));
            }
        }
        catch
        {
            // 资源字典取不到就退回基准色
        }

        return baseColor;
    }

    private void OnWebMessage(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (_failed) return;
        try
        {
            using var doc = JsonDocument.Parse(e.TryGetWebMessageAsString());
            var root = doc.RootElement;
            if (!root.TryGetProperty("type", out var type)) return;
            var matches = root.TryGetProperty("id", out var id) && id.TryGetInt32(out var request)
                && request == _requestId;
            switch (type.GetString())
            {
                case "ready":
                    if (_ready) return;
                    _ready = true;
                    App.Trace("[SkinViewer3D] Renderer initialized; waiting for actual skin");
                    QueuePush();
                    break;
                case "skin-applied":
                    if (matches) _skinAck?.TrySetResult(true);
                    break;
                case "error":
                    var reason = root.TryGetProperty("message", out var message)
                        ? message.GetString() ?? "skinview3d 错误" : "skinview3d 错误";
                    reason = reason.Length > 240 ? reason[..240] : reason;
                    if (!_ready || !root.TryGetProperty("id", out _)) Fail(reason);
                    else if (matches) _skinAck?.TrySetException(new InvalidOperationException(reason));
                    break;
            }
        }
        catch { /* ignore malformed renderer messages */ }
    }

    private void QueuePush()
    {
        if (_failed) { PreviewUnavailable?.Invoke(); return; }
        if (!_ready) return;
        if (_pushing) { _pushAgain = true; return; }
        _ = PushAsync();
    }

    private async Task PushAsync()
    {
        if (_pushing) return;
        var path = SkinPath;
        _skinApplied = false;
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
        {
            LoadingRing.IsActive = false;
            LoadingRing.Visibility = Visibility.Collapsed;
            ErrorText.Text = "暂无可用的本地皮肤";
            ErrorText.VerticalAlignment = VerticalAlignment.Center;
            ErrorText.Visibility = Visibility.Visible;
            Web.Visibility = Visibility.Collapsed;
            return;
        }

        _pushing = true;
        try
        {
            ErrorText.Visibility = Visibility.Collapsed;
            LoadingRing.IsActive = true;
            LoadingRing.Visibility = Visibility.Visible;
            Web.Visibility = Visibility.Visible;

            // The downloaded file can change while its path stays the same.
            var bytes = await File.ReadAllBytesAsync(path);
            var skin = "data:image/png;base64," + Convert.ToBase64String(bytes);
            var cape = await ResolveCapeAsync();
            if (_failed || _pushAgain) return;
            var request = ++_requestId;
            var script = new StringBuilder()
                .Append("window.setSkin('").Append(skin).Append('\'')
                .Append(", ").Append(Slim ? "true" : "false")
                .Append(", '").Append(Escape(cape)).Append('\'')
                .Append(", ").Append(Yaw.ToString("0.##", System.Globalization.CultureInfo.InvariantCulture))
                .Append(", ").Append(request)
                .Append(");")
                .ToString();

            var ack = _skinAck = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            var core = Web.CoreWebView2 ?? throw new InvalidOperationException("CoreWebView2 已不可用");
            await core.ExecuteScriptAsync(script);
            await ack.Task.WaitAsync(TimeSpan.FromSeconds(10));
            if (!_failed && !_pushAgain)
            {
                _skinApplied = true;
                LoadingRing.IsActive = false;
                LoadingRing.Visibility = Visibility.Collapsed;
                // Keep only the existing, proven XAML controls. Do not change
                // UserControl automation metadata or allocate a native fallback bitmap here.
                ErrorText.Text = "3D 预览已就绪";
                ErrorText.VerticalAlignment = VerticalAlignment.Bottom;
                ErrorText.Visibility = Visibility.Visible;
                App.Trace("[SkinViewer3D] 实际皮肤 3D 渲染完成");
            }
        }
        catch (Exception ex)
        {
            if (!_failed && !_pushAgain) Fail($"皮肤未完成 3D 渲染：{ex.Message}");
        }
        finally
        {
            _skinAck = null;
            _pushing = false;
            if (_pushAgain)
            {
                _pushAgain = false;
                QueuePush();
            }
        }
    }

    private async Task<string> ResolveCapeAsync()
    {
        var cape = CapeUrl;
        if (string.IsNullOrWhiteSpace(cape)) return string.Empty;

        if (!cape.StartsWith("http", StringComparison.OrdinalIgnoreCase))
        {
            if (!File.Exists(cape)) return string.Empty;
            var bytes = await File.ReadAllBytesAsync(cape);
            return "data:image/png;base64," + Convert.ToBase64String(bytes);
        }

        // 远程披风图：先抓成本地 data URI，避免 WebView 里的跨域/离线问题
        try
        {
            using var http = new System.Net.Http.HttpClient { Timeout = TimeSpan.FromSeconds(3) };
            var bytes = await http.GetByteArrayAsync(cape);
            return "data:image/png;base64," + Convert.ToBase64String(bytes);
        }
        catch
        {
            return string.Empty;
        }
    }

    private static string Escape(string value) => value.Replace("\\", "\\\\").Replace("'", "\\'");

    private void ApplyYaw()
    {
        if (_ready && !_failed && Web.CoreWebView2 is { } core)
        {
            _ = core.ExecuteScriptAsync(
                $"window.setYaw({Yaw.ToString("0.##", System.Globalization.CultureInfo.InvariantCulture)});");
        }
    }

    private void Fail(string reason)
    {
        if (_failed) return;
        _failed = true;
        _ready = false;
        _skinApplied = false;
        _skinAck?.TrySetException(new InvalidOperationException(reason));
        System.Diagnostics.Debug.WriteLine($"[SkinViewer3D] 3D 预览不可用：{reason}");
        try { App.Trace($"[SkinViewer3D] 3D 预览不可用：{reason}"); } catch { /* ignore */ }

        try { Web.Visibility = Visibility.Collapsed; } catch { /* ignore */ }
        LoadingRing.IsActive = false;
        LoadingRing.Visibility = Visibility.Collapsed;
        ErrorText.Text = "3D 预览加载失败";
        ErrorText.VerticalAlignment = VerticalAlignment.Center;
        ErrorText.Visibility = Visibility.Visible;
        PreviewUnavailable?.Invoke();
    }
}
