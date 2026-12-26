namespace MeowLauncher.WinUI.Services;

/// <summary>Device-code timing shared by onboarding and the account page.</summary>
internal sealed class DevicePollSchedule(int intervalSeconds, DateTimeOffset deadline)
{
    internal TimeSpan Interval { get; private set; } = TimeSpan.FromSeconds(Math.Max(1, intervalSeconds));

    // RFC 8628: add five seconds to *all* subsequent poll intervals on each slow_down.
    internal void SlowDown() => Interval += TimeSpan.FromSeconds(5);

    internal async Task<bool> WaitAsync(CancellationToken token)
    {
        var remaining = deadline - DateTimeOffset.UtcNow;
        if (remaining <= TimeSpan.Zero) return false;
        var delay = Interval < remaining ? Interval : remaining;
        // Task.Delay cannot accept an interval longer than 49 days. Be conservative on malformed responses.
        if (delay > TimeSpan.FromDays(1)) return false;
        await Task.Delay(delay, token);
        return delay == Interval && DateTimeOffset.UtcNow < deadline;
    }
}
