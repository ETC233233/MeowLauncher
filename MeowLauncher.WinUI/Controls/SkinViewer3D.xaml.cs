using System;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Runtime.InteropServices.WindowsRuntime;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;
using System.Threading.Tasks;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Media;
using Microsoft.Web.WebView2.Core;

namespace MeowLauncher.WinUI.Controls;

/// <summary>
/// 用开源 skinview3d（WebView2 内嵌本地页面）渲染 3D 皮肤，支持 classic/slim、披风与拖拽旋转。
/// 资源全部落在 Assets/skinviewer（本地 vendor）；3D 不可用时仅使用真实本地皮肤作正面 2D 预览。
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

    private bool _initialized;
    private bool _ready;
    private bool _failed;
    private bool _pushing, _pushAgain, _skinApplied;
    private int _fallbackGeneration, _requestId;
    private TaskCompletionSource<bool>? _skinAck;

    public SkinViewer3D()
    {
        InitializeComponent();
        Loaded += OnLoaded;
        Unloaded += (_, _) => ++_fallbackGeneration;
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

    /// <summary>改完皮肤/披风后强制把当前属性再下发一次，不重建 WebView。</summary>
    public void ForceRefresh()
    {
        QueuePush();
    }

    private async void OnLoaded(object sender, RoutedEventArgs e)
    {
        if (_initialized)
        {
            QueuePush();
            return;
        }

        _initialized = true;
        try
        {
            var env = await SkinRenderView.PrewarmAsync();
            if (env is not null) await Web.EnsureCoreWebView2Async(env);
            else await Web.EnsureCoreWebView2Async();

            var folder = Path.Combine(AppContext.BaseDirectory, "Assets", "skinviewer");
            if (!File.Exists(Path.Combine(folder, "index.html")))
            {
                Fail("本地渲染资源缺失");
                return;
            }

            Web.CoreWebView2.SetVirtualHostNameToFolderMapping(VirtualHost, folder, CoreWebView2HostResourceAccessKind.Allow);
            Web.CoreWebView2.Settings.AreDefaultContextMenusEnabled = false;
            Web.CoreWebView2.Settings.AreDevToolsEnabled = false;
            Web.CoreWebView2.Settings.IsZoomControlEnabled = false;
            Web.CoreWebView2.Settings.IsStatusBarEnabled = false;
            Web.CoreWebView2.WebMessageReceived += OnWebMessage;
            Web.CoreWebView2.NavigationCompleted += (_, args) =>
            {
                if (!args.IsSuccess) Fail($"WebView2 导航失败：{args.WebErrorStatus}");
            };
            Web.CoreWebView2.ProcessFailed += (_, args) => Fail($"WebView2 进程失败：{args.ProcessFailedKind}");
            try { Web.DefaultBackgroundColor = StageBackdropColor(); } catch { /* 旧运行时忽略 */ }
            try { Root.ActualThemeChanged += (_, _) => { try { Web.DefaultBackgroundColor = StageBackdropColor(); } catch { /* ignore */ } }; } catch { /* ignore */ }

            Web.Source = PageUri;
            Web.Visibility = Visibility.Visible;

            // 8 秒没收到 ready 才显示错误：首次冷启动 + 1.1MB 脚本，慢盘/杀软扫描时 3 秒不够
            _ = WatchdogAsync();
        }
        catch (Exception ex)
        {
            Fail(ex.Message);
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
            using var json = JsonDocument.Parse(e.TryGetWebMessageAsString());
            var root = json.RootElement;
            if (!root.TryGetProperty("type", out var type)) return;
            var matchesRequest = root.TryGetProperty("id", out var id) && id.TryGetInt32(out var request)
                && request == _requestId;
            switch (type.GetString())
            {
                case "ready":
                    if (_ready) return;
                    _ready = true;
                    QueuePush();
                    break;
                case "skin-applied":
                    if (matchesRequest) _skinAck?.TrySetResult(true); // renderer initialized != skin actually rendered
                    break;
                case "error":
                    var reason = root.TryGetProperty("message", out var value)
                        ? value.GetString() ?? "skinview3d 错误" : "skinview3d 错误";
                    reason = reason.Length > 240 ? reason[..240] : reason;
                    if (!_ready || !root.TryGetProperty("id", out _)) Fail(reason);
                    else if (matchesRequest) _skinAck?.TrySetException(new InvalidOperationException(reason));
                    break;
            }
        }
        catch { /* malformed renderer message */ }
    }

    private void QueuePush()
    {
        if (!IsLoaded) return;
        if (_failed) { _ = ShowFallbackAsync(); return; }
        if (!_ready) return;
        if (_pushing) { _pushAgain = true; return; }
        _ = PushAsync();
    }

    private async Task PushAsync()
    {
        if (_pushing || !_ready || _failed) return;
        _pushing = true;
        _skinApplied = false;
        AutomationProperties.SetName(this, "皮肤预览");
        AutomationProperties.SetItemStatus(this, "正在准备 3D 预览");
        var path = SkinPath;
        try
        {
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
            {
                await ShowFallbackAsync(rendererUnavailable: false);
                return;
            }

            // A downloaded skin may be replaced at the same path. Always read the current bytes.
            var bytes = await ReadLocalSkinAsync(path);
            var skin = "data:image/png;base64," + Convert.ToBase64String(bytes);
            var cape = await ResolveCapeAsync();
            if (_failed || _pushAgain) return;
            Web.Visibility = Visibility.Visible;
            FallbackHost.Visibility = Visibility.Collapsed;
            ++_fallbackGeneration;
            LoadingRing.Visibility = Visibility.Visible;
            LoadingRing.IsActive = true;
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
            await Web.CoreWebView2.ExecuteScriptAsync(script);
            await ack.Task.WaitAsync(TimeSpan.FromSeconds(10));
            if (!_failed && !_pushAgain)
            {
                _skinApplied = true;
                AutomationProperties.SetName(this, "3D 预览已就绪");
                AutomationProperties.SetItemStatus(this, "3D 预览已就绪");
                LoadingRing.IsActive = false;
                LoadingRing.Visibility = Visibility.Collapsed;
                App.Trace("[SkinViewer3D] 实际皮肤 3D 渲染完成");
            }
        }
        catch (Exception ex)
        {
            if (!_failed && !_pushAgain)
            {
                App.Trace($"[SkinViewer3D] 皮肤未完成 3D 渲染：{ex.Message}");
                await ShowFallbackAsync();
            }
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

    private static async Task<byte[]> ReadLocalSkinAsync(string path)
    {
        var file = new FileInfo(path);
        if (!file.Exists || file.Length is <= 0 or > 2 * 1024 * 1024)
            throw new InvalidDataException("本地皮肤 PNG 缺失或大小不合适。");
        return await File.ReadAllBytesAsync(path);
    }

    private async Task ShowFallbackAsync(bool rendererUnavailable = true)
    {
        var generation = ++_fallbackGeneration;
        _skinApplied = false;
        Web.Visibility = Visibility.Collapsed;
        LoadingRing.IsActive = false;
        LoadingRing.Visibility = Visibility.Collapsed;
        FallbackHost.Visibility = Visibility.Visible;
        FallbackImage.Visibility = Visibility.Collapsed;
        FallbackImage.Source = null;
        ErrorText.Text = rendererUnavailable ? "3D 预览暂不可用" : "暂无可用的本地皮肤";
        AutomationProperties.SetName(this, "皮肤预览");
        AutomationProperties.SetItemStatus(this, "正在准备本地预览");
        var path = SkinPath;
        if (string.IsNullOrWhiteSpace(path))
        {
            AutomationProperties.SetItemStatus(this, "暂无可用的本地皮肤");
            return;
        }
        try
        {
            var bytes = await ReadLocalSkinAsync(path);
            using var stream = new InMemoryRandomAccessStream();
            var write = stream.AsStreamForWrite();
            await write.WriteAsync(bytes);
            await write.FlushAsync();
            stream.Seek(0);
            var decoder = await BitmapDecoder.CreateAsync(BitmapDecoder.PngDecoderId, stream);
            if (decoder.PixelWidth != 64 || decoder.PixelHeight is not (32 or 64)) return;
            var data = await decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
                new BitmapTransform(), ExifOrientationMode.IgnoreExifOrientation, ColorManagementMode.DoNotColorManage);
            const int scale = 10;
            var pixels = SkinFrontPixels.Compose(data.DetachPixelData(), (int)decoder.PixelWidth,
                (int)decoder.PixelHeight, Slim, scale);
            if (pixels is null) return;
            using var bitmap = SoftwareBitmap.CreateCopyFromBuffer(pixels.AsBuffer(), BitmapPixelFormat.Bgra8,
                SkinFrontPixels.Width * scale, SkinFrontPixels.Height * scale, BitmapAlphaMode.Premultiplied);
            var image = new SoftwareBitmapSource();
            await image.SetBitmapAsync(bitmap);
            if (generation != _fallbackGeneration || !IsLoaded || _skinApplied) return;
            FallbackImage.Source = image;
            FallbackImage.Visibility = Visibility.Visible;
            ErrorText.Text = "3D 预览暂不可用 · 当前为皮肤正面预览（2D）";
            AutomationProperties.SetItemStatus(this, "本地皮肤正面预览（2D）");
            App.Trace("[SkinViewer3D] 已显示实际本地皮肤 2D 正面预览");
        }
        catch { /* No valid local asset: retain the explicit message, not an invented skin. */ }
        finally
        {
            if (generation == _fallbackGeneration && IsLoaded && FallbackImage.Source is null)
            {
                ErrorText.Text = rendererUnavailable ? "3D 预览暂不可用 · 无可用的本地皮肤" : "暂无可用的本地皮肤";
                AutomationProperties.SetItemStatus(this, "暂无可用的本地皮肤");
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
        if (_ready && !_failed)
        {
            _ = Web.CoreWebView2.ExecuteScriptAsync(
                $"window.setYaw({Yaw.ToString("0.##", System.Globalization.CultureInfo.InvariantCulture)});");
        }
    }

    private void Fail(string reason)
    {
        if (_failed) return;
        _failed = true;
        _ready = false;
        System.Diagnostics.Debug.WriteLine($"[SkinViewer3D] 3D 预览不可用：{reason}");
        try { App.Trace($"[SkinViewer3D] 3D 预览不可用：{reason}"); } catch { /* ignore */ }

        _skinAck?.TrySetException(new InvalidOperationException(reason));
        _ = ShowFallbackAsync();
    }
}
