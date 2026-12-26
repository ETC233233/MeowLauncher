namespace MeowLauncher.WinUI.Services;

// No current selection, page, picker, or optional dependency approvals are consulted on retry.
internal sealed record VersionInstallRequest(string VersionId, string Loader, string LoaderVersion,
    string InstanceName, string GameRoot, string ApiProject, string ApiVersion)
{
    internal bool HasApi => ApiProject.Length != 0;
    internal bool IsPinned => !string.IsNullOrWhiteSpace(VersionId) && !string.IsNullOrWhiteSpace(InstanceName)
        && Path.IsPathFullyQualified(GameRoot)
        && (Loader == "vanilla" || !string.IsNullOrWhiteSpace(LoaderVersion))
        && (HasApi == !string.IsNullOrWhiteSpace(ApiVersion));
}

// Only callers with a replay-safe immutable request get a retry control. A failed row
// can be claimed just once; if the new attempt fails it owns its own retry.
internal sealed class InstallRetrySlot
{
    private VersionInstallRequest? _request;
    internal InstallRetrySlot(VersionInstallRequest? request) => _request = request is { IsPinned: true } ? request : null;
    internal bool Available(string status) => status == "失败" && _request is not null;
    internal VersionInstallRequest? Take(string status)
        => status == "失败" ? Interlocked.Exchange(ref _request, null) : null;
}
