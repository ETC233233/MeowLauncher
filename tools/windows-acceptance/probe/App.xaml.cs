using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace MeowStartupProbe;

public partial class App : Application
{
    private Window? _window;
    private static void Mark(string stage, string? message = null, string? hr = null)
    {
        var path = Environment.GetEnvironmentVariable("MEOW_PROBE_REPORT");
        if (string.IsNullOrEmpty(path)) return;
        try
        {
            File.AppendAllText(path, System.Text.Json.JsonSerializer.Serialize(new
                { stage, message, hr }) + "\n");
        }
        catch { }
    }

    public App()
    {
        Mark("constructor");
        UnhandledException += (_, e) => Mark("xaml-unhandled", e.Message, $"0x{e.Exception.HResult:x8}");
        InitializeComponent();
        Mark("InitializeComponent complete");
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        Mark("OnLaunched");
        _window = new Window { Title = "Startup diagnostic (not MeowLauncher acceptance)" };
        _window.Content = new Button { Content = "WinUI runtime diagnostic" };
        _window.Activate();
        Mark("window activated");
    }
}
