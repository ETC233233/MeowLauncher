"""Bounded, app-specific startup diagnostics for hosted CI. Never upload raw Windows or user logs."""
import os
import re
from datetime import datetime
from pathlib import Path
import xml.etree.ElementTree as ET

NS = {"e":"http://schemas.microsoft.com/win/2004/08/events/event"}
EXE = "MeowLauncher.WinUI.exe"


def summarize_event(xml, pid, launched_at, exe_path):
    root = ET.fromstring(xml)
    system = root.find("e:System",NS)
    if system is None:
        return None
    event_id = system.findtext("e:EventID", namespaces=NS)
    stamp=system.find("e:TimeCreated",NS)
    if stamp is None or "SystemTime" not in stamp.attrib:
        return None
    time_text = stamp.attrib["SystemTime"]
    event_time = datetime.fromisoformat(time_text.replace("Z","+00:00"))
    age = (event_time - launched_at).total_seconds()
    if not -1 <= age <= 180:
        return None
    data = root.findall("e:EventData/e:Data",NS)
    fields = {el.get("Name",""): el.text or "" for el in data}
    joined = "\n".join(el.text or "" for el in data)
    if event_id == "1000":
        # Application Error events contain the *faulting* process ID; do not use
        # System.Execution.ProcessID (the OS provider's PID).
        if fields.get("AppName","").casefold() != EXE.casefold():
            return None
        try:
            procid = int(fields.get("ProcessId",""), 0)
        except ValueError:
            return None
        if procid != pid or fields.get("AppPath","").casefold() != str(exe_path).casefold():
            return None
        module = fields.get("ModuleName","")
        return dict(event=1000, faulting_module=module if re.fullmatch(r"[\w.-]{1,120}",module) else "unavailable",
                    exception_code=re.search(r"\b(?:0x)?[0-9a-fA-F]{8}\b",fields.get("ExceptionCode","")).group(0)
                    if re.search(r"\b(?:0x)?[0-9a-fA-F]{8}\b",fields.get("ExceptionCode","")) else "unavailable")
    if event_id == "1026" and EXE.casefold() in joined.casefold():
        # Dedicated fresh profile and exact app name/time; .NET Runtime event has
        # no faulting-process field. Record this weaker correlation as such.
        exceptions = sorted(set(re.findall(r"\b(?:System|Microsoft|WinRT)(?:\.\w+)+Exception\b",joined)))
        frames = sorted(set(re.findall(r"\bMeowLauncher\.WinUI\.[\w.]+(?=\()",joined)))
        return dict(event=1026, correlation="app name + test launch time", exceptions=exceptions[:8], frames=frames[:12])
    return None


def windows_events(pid, launched_at, exe_path):
    import win32evtlog as e
    # Filter only recent fault/.NET events then match this disposable launch.
    query = "*[System[(EventID=1000 or EventID=1026) and TimeCreated[timediff(@SystemTime) <= 180000]]]"
    handle = e.EvtQuery("Application",e.EvtQueryChannelPath|e.EvtQueryReverseDirection,query)
    result=[]
    for event in e.EvtNext(handle, 24, 2000):
        item=summarize_event(e.EvtRender(event,e.EvtRenderEventXml),pid,launched_at,exe_path)
        if item is not None:
            result.append(item)
    return result


def snapshot(proc, launched_at, exe, host_log):
    # Called only after starting the proven-fresh candidate. Read only its logs.
    info={"exit_before_cleanup":None if proc.poll() is None else f"0x{proc.returncode & 0xFFFFFFFF:08x}"}
    folder=Path(os.environ["LOCALAPPDATA"])/"MeowLauncher.WinUI"
    trace=folder/"trace.log"
    crash=folder/"crash.log"
    try:
        data=trace.read_text(encoding="utf8",errors="replace")[-50000:] if trace.exists() else ""
        info["bootstrap_markers"]=re.findall(r"App bootstrap: (constructor entered|InitializeComponent complete|OnLaunched entered|MainWindow constructed|window activated)",data)[-8:]
        c=crash.read_text(encoding="utf8",errors="replace")[-50000:] if crash.exists() else ""
        info["managed_exception_types"]=sorted(set(re.findall(r"\b(?:System|Microsoft|WinRT)(?:\.\w+)+Exception\b",c)))[:8]
        info["managed_frames"]=sorted(set(re.findall(r"\bMeowLauncher\.WinUI\.[\w.]+(?=\()",c)))[:12]
        info["managed_hresult"]=sorted(set(re.findall(r"0x[0-9a-fA-F]{8}\b",c)))[:8]
    except (OSError,UnicodeError):
        info["app_log_status"]="unavailable"
    try:
        # Allowlisted booleans only: full host trace contains local paths.
        host=host_log.read_text(encoding="utf8",errors="replace")[-100000:] if host_log.exists() else ""
        info["dotnet_host"]={
            "trace_present":bool(host),
            "coreclr_mentioned":"coreclr" in host.lower(),
            "framework_missing":("you must install or update .net" in host.lower() or "framework not found" in host.lower()),
            "hostfxr_failure":"hostfxr" in host.lower() and "failed to load" in host.lower(),
        }
    except OSError:
        info["dotnet_host"]="unavailable"
    try:
        info["app_events"]=windows_events(proc.pid,launched_at,exe)
    except Exception as e:
        info["event_query_status"]=type(e).__name__
    return info
