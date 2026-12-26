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
    public static IReadOnlyDictionary<string, string> ChildEnvironment { get; private set; } = new Dictionary<string, string>();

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

    /// <summary>Validate editable host/port fields without treating them as a complete URL.</summary>
    public static bool TryEndpoint(string? host, int port, [System.Diagnostics.CodeAnalysis.NotNullWhen(true)] out Uri? endpoint)
    {
        endpoint = null;
        var value = (host ?? "").Trim();
        if (port is < 1 or > 65535 || value.Length == 0 || value.Contains('%')) return false;
        var kind = Uri.CheckHostName(value);
        if (kind == UriHostNameType.Unknown) return false;
        if (kind == UriHostNameType.IPv6 && !value.StartsWith('[')) value = "[" + value + "]";
        return Uri.TryCreate($"http://{value}:{port}/", UriKind.Absolute, out endpoint);
    }

    /// <summary>设置页保存后调用：重算代理并让 HTTP 客户端重建。</summary>
    public static void Apply(AppPreferences preferences)
    {
        Current = preferences;
        var environment = new Dictionary<string, string>();

        var mode = string.IsNullOrWhiteSpace(preferences.ProxyMode) ? "direct" : preferences.ProxyMode;
        if (string.Equals(mode, "direct", StringComparison.OrdinalIgnoreCase))
        {
            Proxy = new WebProxy();
            environment["NO_PROXY"] = "*";
            environment["no_proxy"] = "*";
            // 显式清空：不把宿主环境里可能残留的 HTTP(S)_PROXY 传给 sidecar。
            foreach (var key in ProxyEnvKeys) environment[key] = "";
            environment["MEOW_PROXY_MODE"] = "direct";
        }
        else if (string.Equals(mode, "custom", StringComparison.OrdinalIgnoreCase)
                 && TryEndpoint(preferences.ProxyHost, preferences.ProxyPort, out var bare))
        {
            var user = (preferences.ProxyUser ?? "").Trim();
            var secret = SecretStore.Unprotect(preferences.ProxySecret ?? "");
            var proxy = new WebProxy(bare);
            if (user.Length > 0)
                proxy.Credentials = new NetworkCredential(user, secret);
            Proxy = proxy;

            // 子进程（python sidecar）只认 URL 里的账号密码，这里把同一份凭据编进环境变量。
            var text = user.Length > 0
                ? $"http://{Uri.EscapeDataString(user)}:{Uri.EscapeDataString(secret)}@{bare.Authority}/"
                : bare.ToString();
            environment["HTTP_PROXY"] = text;
            environment["HTTPS_PROXY"] = text;
            environment["http_proxy"] = text;
            environment["https_proxy"] = text;
            environment["NO_PROXY"] = "";
            environment["no_proxy"] = "";
            environment["MEOW_PROXY_MODE"] = "custom";
        }
        else
        {
            Proxy = null;   // 跟随系统
            foreach (var key in ProxyEnvKeys) environment[key] = "";
            environment["NO_PROXY"] = "";
            environment["no_proxy"] = "";
            environment["MEOW_PROXY_MODE"] = "system";
        }

        ChildEnvironment = environment;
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
            "custom" => !TryEndpoint(prefs.ProxyHost, prefs.ProxyPort, out var endpoint)
                ? "自定义代理地址无效，按系统处理"
                : string.IsNullOrWhiteSpace(prefs.ProxyUser)
                    ? endpoint.Authority
                    : $"{prefs.ProxyUser.Trim()}@{endpoint.Authority}",
            _ => "跟随系统",
        };
    }
}
