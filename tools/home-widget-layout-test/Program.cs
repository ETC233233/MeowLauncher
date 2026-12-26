using MeowLauncher.WinUI.Services;
void Check(bool pass, string label) { if (!pass) throw new InvalidOperationException(label); Console.WriteLine("PASS " + label); }
foreach (var (w, h, full, empty) in new[]
{
    (1, 1, InstancePanel.One, InstancePanel.EmptyOne),
    (2, 1, InstancePanel.Two, InstancePanel.EmptyTwo),
    (2, 2, InstancePanel.Four, InstancePanel.EmptyFour)
})
{
    Check(HomeWidgetLayout.InstancePanelFor(w, h, true) == empty, $"{w}x{h} selects just the empty panel");
    Check(HomeWidgetLayout.InstancePanelFor(w, h, false) == full, $"{w}x{h} selects just the occupied panel");
}
Check(HomeWidgetLayout.InstancePanelFor(3, 2, true) == InstancePanel.None, "unsupported tier is not overlaid");
foreach (var height in new[] { 740.0, 590, 560, 410 })
{
    var row = HomeWidgetLayout.BoardRowHeight(228, height, 16, 3);
    Check(row * 3 + 32 <= height + 0.01, $"all three rows fit {height}px viewport");
}
Check(HomeWidgetLayout.BoardRowHeight(228, 740, 16, 3) == 228, "retain square cells if room");
Check(HomeWidgetLayout.BoardRowHeight(189, 590, 16, 3) > HomeWidgetLayout.BoardRowHeight(189, 558, 16, 3),
    "growing editing footer reduces row height");
