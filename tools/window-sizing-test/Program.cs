using MeowLauncher.WinUI.Services;
void Check(bool condition, string label) { if (!condition) throw new InvalidOperationException(label); Console.WriteLine("PASS " + label); }
var small = WindowSizing.Fit(1120, 760, 1120, 760, 1, 16, 39, 1024, 728);
Check(small == new FittedWindow(1024, 728, 1024, 728), "small display caps outer size AND preferred min, not just initial resize");
var hd = WindowSizing.Fit(1120, 760, 1120, 760, 1, 16, 39, 1920, 1040);
Check(hd == new FittedWindow(1136, 799, 1136, 799), "normal monitor retains client design minimum and frame");
var larger = WindowSizing.Fit(1600, 1000, 1120, 760, 1, 16, 39, 1920, 1040);
Check(larger == new FittedWindow(1616, 1039, 1136, 799), "requested larger size stays larger without changing preferred minimum");
var highDpi = WindowSizing.Fit(1120, 760, 1120, 760, 1.5, 24, 59, 1440, 900);
Check(highDpi == new FittedWindow(1440, 900, 1440, 900), "high DPI minimum caps to physical work area");
var ignoredDpi = WindowSizing.Fit(1120, 760, 1120, 760, 1, 24, 59, 1440, 900);
Check(ignoredDpi == new FittedWindow(1144, 819, 1144, 819), "ignore-DPI mode still accounts for measured physical frame");
var capped = WindowSizing.Fit(2000, 1200, 1120, 760, 1.25, 20, 49, 1920, 1080);
Check(capped.Width == 1920 && capped.Height == 1080 && capped.MinimumWidth == 1420 && capped.MinimumHeight == 999,
    "oversized remembered preferences cap size while retaining feasible min");
Check(WindowSizing.ClampStart(1062, 0, 1024, small.Width) == 0, "work-area-width window never overflows its monitor");
Check(WindowSizing.ClampStart(-2000, -1600, 1600, 1200) == -1600, "secondary monitor negative coordinate clamps left");
Check(WindowSizing.ClampStart(-80, -1600, 1600, 1200) == -1200, "secondary monitor negative coordinate clamps right");
Check(WindowSizing.ClampStart(400, 0, 1920, 1136) == 400, "normal-center position remains unchanged");
