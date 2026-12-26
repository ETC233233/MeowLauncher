"""Bounded, app-specific startup diagnostics for hosted CI. Never upload raw Windows or user logs."""
import json
import os
import re
import subprocess
import tempfile
import shutil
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


def safe_startup_message(message):
    """Debug, startup-only data from a fresh hosted profile. Retain package-relative
    XAML resources/line numbers, but redact external URI/path and credential-like text."""
    msg=str(message)[:2000]
    msg=re.sub(r"(?i)\b(?:https?://|file:/+)[^\s'\"]+", "[redacted URI]", msg)
    msg=re.sub(r"(?i)(?:\b[A-Z]:[\\/]|\\\\)[^\r\n'\",;<>)]*", "[redacted path]", msg)
    msg=re.sub(r"(?i)\b(?:authorization|access_token|refresh_token|client_secret)\b[^\r\n]*",
               "[redacted credential]", msg)
    msg=re.sub(r"(?i)\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b","[redacted ID]",msg)
    return re.sub(r"[A-Za-z0-9_+=/-]{80,}", "[redacted token]",msg)[:1000]


XAML_FILES=("App.xbf","MainWindow.xbf","Themes/AppTheme.xbf","Themes/WidgetTints.xbf")


def packaged_xaml_summary(exe):
    """List concrete XBF files and check relevant entries in generated *app* PRI.
    Do not upload the dump; it may include all string resources and absolute paths."""
    root=exe.parent
    out={"physical_xbf":{name:(root/name).is_file() for name in XAML_FILES}}
    executable=shutil.which("makepri.exe")
    if executable is None:
        sdk=Path(os.environ.get("ProgramFiles(x86)",r"C:\Program Files (x86)"))/"Windows Kits"/"10"/"bin"
        choices=list(sdk.glob("*/x64/makepri.exe"))
        if choices:
            def version(p):
                return tuple(int(x) for x in p.parent.parent.name.split(".")) if re.fullmatch(r"\d+(?:\.\d+)+",p.parent.parent.name) else ()
            executable=str(max(choices,key=version))
    if executable is None:
        out["makepri"]="SDK tool unavailable"
        return out
    pri=root/"MeowLauncher.WinUI.pri"
    if not pri.is_file():
        out["makepri"]="App PRI missing"
        return out
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
        dump=Path(tmp)/"app-pri.xml"
        try:
            result=subprocess.run([executable,"dump","/if",str(pri),"/of",str(dump),"/dt","Basic"],
                                  capture_output=True,timeout=25,creationflags=subprocess.CREATE_NO_WINDOW)
            out["makepri_exit"]=result.returncode
            if result.returncode or not dump.is_file():
                return out
            entries={target:False for target in XAML_FILES}
            candidates={target:[] for target in XAML_FILES}
            basenames={target:target.split("/")[-1].lower() for target in XAML_FILES}
            for el in ET.parse(dump).getroot().iter():
                if el.tag.split("}")[-1]!="NamedResource":
                    continue
                values=[str(v).replace("\\","/") for v in el.attrib.values()]
                for name,base in basenames.items():
                    if not any(v.lower()==base or v.lower().endswith("/"+base) for v in values):
                        continue
                    entries[name]=True
                    uri=el.get("uri") or el.get("Uri") or ""
                    kinds=sorted({e.get("type") or e.get("Type") for e in el.iter()
                                  if e.tag.split("}")[-1]=="Candidate" and (e.get("type") or e.get("Type"))})
                    candidates[name].append({"uri":uri if uri.startswith("ms-resource:") else "unavailable",
                                             "candidate_types":kinds})
            out["pri_contains_xbf_basename"]=entries
            out["pri_xbf_candidates"]=candidates
        except (OSError,subprocess.TimeoutExpired,ET.ParseError) as e:
            out["makepri_status"]=type(e).__name__
    return out


def snapshot(proc, launched_at, exe, host_log):
    # Called only after starting the proven-fresh candidate. Read only its logs.
    info={"exit_before_cleanup":None if proc.poll() is None else f"0x{proc.returncode & 0xFFFFFFFF:08x}"}
    folder=Path(os.environ["LOCALAPPDATA"])/"MeowLauncher.WinUI"
    trace=folder/"trace.log"
    crash=folder/"crash.log"
    try:
        data=trace.read_text(encoding="utf8",errors="replace")[-50000:] if trace.exists() else ""
        info["bootstrap_markers"]=re.findall(r"App bootstrap: (constructor entered|InitializeComponent complete|OnLaunched entered|MainWindow constructed|window activated)",data)[-8:]
        if trace.exists():
            # Only safe startup/renderer messages from the disposable app;
            # never include raw logs, image data or an arbitrary path.
            renderer=[safe_startup_message(line.split("[SkinViewer3D]",1)[1])
                      for line in trace.read_text(encoding="utf8",errors="replace")[-524288:].splitlines()
                      if "[SkinViewer3D]" in line]
            if renderer:
                info["skin_viewer_diagnostics"]=renderer[-20:]
        c=crash.read_text(encoding="utf8",errors="replace")[-50000:] if crash.exists() else ""
        info["managed_exception_types"]=sorted(set(re.findall(r"\b(?:System|Microsoft|WinRT)(?:\.\w+)+Exception\b",c)))[:8]
        info["managed_frames"]=sorted(set(re.findall(r"\bMeowLauncher\.WinUI\.[\w.]+(?=\()",c)))[:12]
        info["managed_hresult"]=sorted(set(re.findall(r"0x[0-9a-fA-F]{8}\b",c)))[:8]
        xaml=folder/"startup-xaml.json"
        if xaml.is_file():
            early=json.loads(xaml.read_text(encoding="utf8"))
            info["early_xaml"]={
                "event_message":safe_startup_message(early.get("event_message","")),
                "exceptions":[dict(type=safe_startup_message(e.get("type","")),
                                   hresult=safe_startup_message(e.get("hresult","")),
                                   message=safe_startup_message(e.get("message",""))) for e in early.get("exceptions",[])[:8]]
            }
    except (OSError,UnicodeError,ValueError,TypeError):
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
    if proc.poll() is not None and "MainWindow constructed" not in info.get("bootstrap_markers",[]):
        try:
            info["packaged_xaml"]=packaged_xaml_summary(exe)
        except Exception as e:
            info["packaged_xaml"]={"unavailable":type(e).__name__}
    return info
