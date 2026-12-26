namespace MeowLauncher.WinUI.Services;

internal readonly record struct FittedWindow(int Width, int Height, int MinimumWidth, int MinimumHeight);

// Design preferences use client DIPs; AppWindow and DisplayArea use physical
// outer-window pixels. A design minimum must never defeat the work-area cap.
internal static class WindowSizing
{
    internal static FittedWindow Fit(int designWidth, int designHeight, int minimumWidth, int minimumHeight,
        double scale, int frameWidth, int frameHeight, int workWidth, int workHeight)
    {
        if (!double.IsFinite(scale) || scale <= 0) scale = 1;
        var (width, minW) = FitAxis(designWidth, minimumWidth, scale, frameWidth, workWidth);
        var (height, minH) = FitAxis(designHeight, minimumHeight, scale, frameHeight, workHeight);
        return new(width, height, minW, minH);
    }

    private static (int Size, int Minimum) FitAxis(int design, int minimum, double scale, int frame, int work)
    {
        var available = Math.Max(1, work);
        // Saturate before converting to an integer and include the frame in the
        // cap: these dimensions are consumed by an outer-window API.
        int Pixels(int dips) => (int)Math.Clamp(Math.Round(Math.Max(1, dips) * scale) + Math.Max(0, frame), 1, available);
        var outerMin = Pixels(minimum);
        return (Math.Max(outerMin, Pixels(design)), outerMin);
    }

    internal static int ClampStart(int requested, int workStart, int workExtent, int windowExtent)
        => Math.Clamp(requested, workStart, workStart + Math.Max(0, workExtent - windowExtent));
}
