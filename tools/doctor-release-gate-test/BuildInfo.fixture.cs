// Substitute the three generated build constants only. The channel mapping
// and feature policy are compiled from the actual launcher source.
namespace MeowLauncher.WinUI;
public static partial class BuildInfo
{
#if DOCTOR_Review
    public const string Channel = "review";
#elif DOCTOR_Beta
    public const string Channel = "beta";
#elif DOCTOR_Release
    public const string Channel = "release";
#else
    public const string Channel = "unexpected";
#endif
    public const string VersionText = "1.0.0";
    public const string BuildId = "01225-1";
}
