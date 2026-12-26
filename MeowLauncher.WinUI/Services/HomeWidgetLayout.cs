namespace MeowLauncher.WinUI.Services;

// Pure layout decisions shared by refresh and resize. A widget must never
// display an occupied tier and its empty replacement at the same time.
internal enum InstancePanel { None, One, Two, Four, EmptyOne, EmptyTwo, EmptyFour }

internal static class HomeWidgetLayout
{
    internal static InstancePanel InstancePanelFor(int width, int height, bool empty)
        => (width, height, empty) switch
        {
            (1, 1, false) => InstancePanel.One,
            (2, 1, false) => InstancePanel.Two,
            (2, 2, false) => InstancePanel.Four,
            (1, 1, true) => InstancePanel.EmptyOne,
            (2, 1, true) => InstancePanel.EmptyTwo,
            (2, 2, true) => InstancePanel.EmptyFour,
            _ => InstancePanel.None,
        };

    internal static double BoardRowHeight(double square, double available, double spacing, int rows)
    {
        // Fit the actual measured viewport, including when the edit footer
        // grows. The board deliberately has no vertical scroll bar.
        if (rows < 1 || square <= 0) return 0;
        if (available <= 0) return square;
        var fitting = (available - spacing * (rows - 1)) / rows;
        return Math.Min(square, Math.Max(1, fitting));
    }
}
