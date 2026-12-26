"""Enumerate declared pages, interactive XAML handlers and C# dialog sites, independently of test success.
This source index is NOT runtime evidence and does not claim all dynamic states are enumerable.
"""
import argparse
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "MeowLauncher.WinUI"
EVENTS = {"Click", "ItemClick", "Tapped", "DoubleTapped", "RightTapped", "Checked", "Unchecked", "Toggled",
          "SelectionChanged", "KeyDown", "ItemInvoked", "QuerySubmitted", "Drop", "DragStarting", "ValueChanged",
          "TextChanged", "PointerPressed", "PointerReleased", "PointerWheelChanged", "ContextRequested"}
XAML = "{http://schemas.microsoft.com/winfx/2006/xaml}"


def inventory():
    entries = []
    for f in sorted(APP.rglob("*.xaml")):
        if any(part in ("bin","obj") for part in f.relative_to(APP).parts):
            continue
        root = ET.parse(f).getroot()
        page = root.tag.split("}")[-1]
        actions = []
        for el in root.iter():
            handlers = {k:v for k,v in el.attrib.items() if k in EVENTS}
            if handlers:
                actions.append(dict(kind=el.tag.split("}")[-1], name=el.get(XAML+"Name"),
                                    label=el.get("AutomationProperties.Name") or el.get("Content") or el.get("Text"),
                                    handlers=handlers))
        if actions or page=="Page":
            entries.append(dict(file=f.relative_to(ROOT).as_posix(), kind=page, actions=actions))
    dialogs = []
    for f in sorted(APP.rglob("*.cs")):
        if any(part in ("bin","obj") for part in f.relative_to(APP).parts):
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8-sig").splitlines(), 1):
            if re.search(r"\bnew\s+(?:ContentDialog|\w+Dialog|\w+Picker|MenuFlyout)\b", line):
                dialogs.append(dict(file=f.relative_to(ROOT).as_posix(), line=n))
    return dict(meaning="Static source index only; not proof of exercising a control.",
                surfaces=entries, code_dialog_picker_flyout_sites=dialogs)


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("path", type=Path)
    a=p.parse_args()
    a.path.write_text(json.dumps(inventory(), ensure_ascii=False, indent=2)+"\n", encoding="utf8")
