namespace MeowLauncher.WinUI.Services;

/// <summary>Only a durable registration and a still-active, pinned launch may continue.</summary>
internal static class JavaInstallContinuation
{
    internal static bool Register(string path, List<string> paths, Action save, Func<string, bool> persisted)
    {
        if (!Path.IsPathFullyQualified(path) || !File.Exists(path)) return false;
        var added = !paths.Contains(path, StringComparer.OrdinalIgnoreCase);
        if (added) paths.Add(path);
        try
        {
            save();
            if (persisted(path)) return true;
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        if (added) paths.Remove(path);
        return false;
    }

    internal static async Task<T?> RetryAsync<T>(int major, string id, string root, Func<int, Task<string?>> choose,
        Func<bool> cancelled, Func<string, string, string, Task<T>> launch) where T : class
    {
        if (cancelled() || string.IsNullOrWhiteSpace(root)) return null;
        var installed = await choose(major);
        if (installed is null || cancelled()) return null;
        return await launch(id, root, installed);
    }
}
