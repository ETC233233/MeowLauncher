using System.Net;
using System.Net.Http;

namespace MeowLauncher.WinUI.Services;

/// <summary>
/// 全局网络代理：设置页改一次，HTTP 客户端与 sidecar 子进程都跟着变。
/// system = 不动（.NET 默认读系统代理）；direct = 显式关闭；custom = 用 host:port。
/// </summary>
public static class NetworkProxy
{
    private static readonly string[] ProxyEnvKeys =
    {
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy",
    };

    public static AppPreferences? Current { get; private set; }

    /// <summary>当前生效的代理；null 表示交给系统默认。</summary>
    public static IWebProxy? Proxy { get; private set; }

    /// <summary>给子进程（python sidecar）用的环境变量。</summary>
    public static Dictionary<string, string> ChildEnvironment { get; } = new();

    /// <summary>代理设置变化（已保存并重算）；各 HTTP 客户端应重建自己的连接池。</summary>
    public static event Action? Changed;

    /// <summary>
    /// 全启动器统一的 HttpClient 工厂。system = 不设置 Proxy（系统默认）；direct = 空 WebProxy 显式不走代理；
    /// custom = 设置页里的 host:port + 凭据。不要在别处直接 new HttpClient。
    /// </summary>
    public static HttpClient CreateHttpClient(TimeSpan? timeout = null, TimeSpan? connectTimeout = null,
        int maxResponseBufferBytes = 0)
    {
        var handler = new SocketsHttpHandler();
        if (connectTimeout is { } ct) handler.ConnectTimeout = ct;
        if (Proxy is not null) handler.Proxy = Proxy;
        var client = new HttpClient(handler) { Timeout = timeout ?? TimeSpan.FromSeconds(20) };
        if (maxResponseBufferBytes > 0) client.MaxResponseContentBufferSize = maxResponseBufferBytes;
        return client;
    }

    /// <summary>设置页保存后调用：重算代理并让 HTTP 客户端重建。</summary>
    public static void Apply(AppPreferences preferences)
    {
        Current = preferences;
        ChildEnvironment.Clear();

        var mode = string.IsNullOrWhiteSpace(preferences.ProxyMode) ? "direct" : preferences.ProxyMode;
        if (string.Equals(mode, "direct", StringComparison.OrdinalIgnoreCase))
        {
            Proxy = new WebProxy();
            ChildEnvironment["NO_PROXY"] = "*";
            ChildEnvironment["no_proxy"] = "*";
            // 显式清空：不把宿主环境里可能残留的 HTTP(S)_PROXY 传给 sidecar。
            foreach (var key in ProxyEnvKeys) ChildEnvironment[key] = "";
            ChildEnvironment["MEOW_PROXY_MODE"] = "direct";
        }
        else if (string.Equals(mode, "custom", StringComparison.OrdinalIgnoreCase)
                 && !string.IsNullOrWhiteSpace(preferences.ProxyHost)
                 && preferences.ProxyPort > 0)
        {
            var bare = new Uri($"http://{preferences.ProxyHost.Trim()}:{preferences.ProxyPort}");
            var user = (preferences.ProxyUser ?? "").Trim();
            var secret = SecretStore.Unprotect(preferences.ProxySecret ?? "");
            var proxy = new WebProxy(bare);
            if (user.Length > 0)
                proxy.Credentials = new NetworkCredential(user, secret);
            Proxy = proxy;

            // 子进程（python sidecar）只认 URL 里的账号密码，这里把同一份凭据编进环境变量。
            var text = user.Length > 0
                ? $"http://{Uri.EscapeDataString(user)}:{Uri.EscapeDataString(secret)}@{preferences.ProxyHost.Trim()}:{preferences.ProxyPort}"
                : bare.ToString();
            ChildEnvironment["HTTP_PROXY"] = text;
            ChildEnvironment["HTTPS_PROXY"] = text;
            ChildEnvironment["http_proxy"] = text;
            ChildEnvironment["https_proxy"] = text;
            ChildEnvironment["NO_PROXY"] = "";
            ChildEnvironment["no_proxy"] = "";
            ChildEnvironment["MEOW_PROXY_MODE"] = "custom";
        }
        else
        {
            Proxy = null;   // 跟随系统
            foreach (var key in ProxyEnvKeys) ChildEnvironment[key] = "";
            ChildEnvironment["NO_PROXY"] = "";
            ChildEnvironment["no_proxy"] = "";
            ChildEnvironment["MEOW_PROXY_MODE"] = "system";
        }

        ModrinthClient.ResetProxy();
        Changed?.Invoke();
    }

    /// <summary>设置页顶部那行状态小字用的说明。</summary>
    public static string Describe()
    {
        var prefs = Current;
        if (prefs is null) return "";
        return prefs.ProxyMode switch
        {
            "direct" => "不使用代理",
            "custom" => string.IsNullOrWhiteSpace(prefs.ProxyHost) || prefs.ProxyPort <= 0
                ? "自定义代理未填写，按系统处理"
                : string.IsNullOrWhiteSpace(prefs.ProxyUser)
                    ? $"{prefs.ProxyHost.Trim()}:{prefs.ProxyPort}"
                    : $"{prefs.ProxyUser.Trim()}@{prefs.ProxyHost.Trim()}:{prefs.ProxyPort}",
            _ => "跟随系统",
        };
    }
}
