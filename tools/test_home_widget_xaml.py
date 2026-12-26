"""Regression for the two recent-widget text layers seen overlapping in native capture."""
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


class HomeWidgetXaml(unittest.TestCase):
    def test_recent_widget_empty_text_uses_list_row_not_heading_row(self):
        xaml = Path(__file__).resolve().parents[1] / "MeowLauncher.WinUI/Views/HomePage.xaml"
        root = ET.parse(xaml).getroot()
        name = "{http://schemas.microsoft.com/winfx/2006/xaml}Name"
        for suffix in ("", "4"):
            tier = "2" if suffix == "" else "4"
            panel = next(e for e in root.iter() if e.get(name) == "RecentTier" + tier)
            empty = next(e for e in panel if e.get(name) == "RecentEmpty" + suffix)
            listing = next(e for e in panel if e.get(name) == "RecentList" + suffix)
            heading = next(e for e in panel if e.get("Text") == "最近启动")
            self.assertEqual(empty.get("Grid.Row"), listing.get("Grid.Row"))
            self.assertNotEqual(empty.get("Grid.Row", "0"), heading.get("Grid.Row", "0"))

    def test_edit_control_has_full_native_button_hit_surface(self):
        xaml = Path(__file__).resolve().parents[1] / "MeowLauncher.WinUI/Views/HomePage.xaml"
        root = ET.parse(xaml).getroot()
        name = "{http://schemas.microsoft.com/winfx/2006/xaml}Name"
        key = "{http://schemas.microsoft.com/winfx/2006/xaml}Key"
        ns = "{http://schemas.microsoft.com/winfx/2006/xaml/presentation}"
        button = next(e for e in root.iter() if e.get(name) == "LayoutButton")
        self.assertEqual(button.tag, ns + "Button")
        self.assertEqual(button.get("Click"), "LayoutButton_Click")
        self.assertEqual(button.get("Style"), "{StaticResource LayoutEditButtonStyle}")
        style = next(e for e in root.iter() if e.get(key) == "LayoutEditButtonStyle")
        template = next(style.iter(ns + "ControlTemplate"))
        surface = next(iter(template))
        self.assertEqual(surface.get(name), "EditHitSurface")
        self.assertEqual(surface.get("Background"), "Transparent")
        # The stretching root, rather than the variable-width glyph/label, is
        # the mouse surface; keep the real Button semantics and event route.
        presenter = next(surface.iter(ns + "ContentPresenter"))
        self.assertEqual(presenter.get("IsHitTestVisible"), "False")
        self.assertIsNone(surface.get("Width"))
        self.assertIsNone(surface.get("Height"))
        self.assertIsNone(button.get("ClickMode"))


if __name__ == "__main__":
    unittest.main()
