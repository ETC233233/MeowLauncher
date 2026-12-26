using System.Net;
using MeowLauncher.WinUI.Services;

void Check(bool passed, string name)
{
    if (!passed) throw new InvalidOperationException(name);
    Console.WriteLine("PASS " + name);
}

AppPreferences Custom(string host, int port) => new() { ProxyMode = "custom", ProxyHost = host, ProxyPort = port };
foreach (var prefs in new[] { Custom("[::", 7890), Custom("host:port", 7890), Custom(" ", 7890),
                               Custom("proxy.example", 65536), Custom("http://proxy.example", 3000) })
{
    NetworkProxy.Apply(prefs);
    Check(NetworkProxy.Proxy is null && NetworkProxy.ChildEnvironment["MEOW_PROXY_MODE"] == "system",
        "incomplete saved endpoint does not crash or become the active proxy");
}

foreach (var host in new[] { "::1", "[::1]", "127.0.0.1", "proxy.example" })
{
    var prefs = Custom(host, 8080);
    prefs.ProxyUser = "user@local";
    prefs.ProxySecret = "p:a/ss";
    NetworkProxy.Apply(prefs);
    var uri = new Uri(NetworkProxy.ChildEnvironment["HTTP_PROXY"]);
    var expected = host.Contains(':') ? "[::1]" : host;
    Check(uri.Host == expected && uri.Port == 8080 && Uri.UnescapeDataString(uri.UserInfo) == "user@local:p:a/ss",
        "sidecar and .NET agree on authenticated host " + host);
    Check(((WebProxy)NetworkProxy.Proxy!).Address!.Host == expected && !NetworkProxy.Describe().Contains("p:a/ss"),
        "managed proxy and display use the saved host, never the password");
}
var previous = NetworkProxy.ChildEnvironment;
NetworkProxy.Apply(new AppPreferences { ProxyMode = "direct" });
Check(NetworkProxy.ChildEnvironment["HTTP_PROXY"] == "" && previous["MEOW_PROXY_MODE"] == "custom",
    "switching proxy does not mutate environment being read by a running request");

var waiting = new DevicePollSchedule(7, DateTimeOffset.UtcNow.AddMinutes(10));
waiting.SlowDown();
waiting.SlowDown();
Check(waiting.Interval.TotalSeconds == 17, "repeated slow_down permanently increases interval");
Check(!await new DevicePollSchedule(10, DateTimeOffset.UtcNow).WaitAsync(default), "expired code never polls");
using var canceled = new CancellationTokenSource();
canceled.Cancel();
try { await waiting.WaitAsync(canceled.Token); throw new Exception("cancelled wait polled"); }
catch (OperationCanceledException) { Check(true, "cancelled delay stops immediately"); }

// Pure managed tests; replace only DPAPI and the WinUI application's preferences/cache hooks.
namespace MeowLauncher.WinUI.Services
{
    public sealed class AppPreferences
    {
        public string ProxyMode = "", ProxyHost = "", ProxyUser = "", ProxySecret = "";
        public int ProxyPort;
    }
    public static class SecretStore { public static string Unprotect(string input) => input; }
    public static class ModrinthClient { public static void ResetProxy() { } }
}
