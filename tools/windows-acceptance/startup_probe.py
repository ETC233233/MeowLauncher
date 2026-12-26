"""Diagnostic-only controls/theme/layout A/B. Never writes or screenshots launcher data."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from capture import Blocked, guard, full_window
from startup_diagnostics import safe_startup_message

ROOT=Path(__file__).resolve().parents[2]
APP=ROOT/"MeowLauncher.WinUI"
TEMPLATE=Path(__file__).parent/"probe"
VARIANTS=(("controls-only",()),("app-theme",("AppTheme",)),("widget-tints",("WidgetTints",)),
          ("both-themes",("AppTheme","WidgetTints")))
TRIM_FILES=("DirectML.dll","Microsoft.ML.OnnxRuntime.dll","onnxruntime.dll","onnxruntime_providers_shared.dll")


def sdk_versions():
    project=ET.parse(APP/"MeowLauncher.WinUI.csproj")
    refs={x.get("Include"):x.get("Version") for x in project.iter("PackageReference")}
    return ["-p:ProbeWindowsAppSDK="+refs["Microsoft.WindowsAppSDK"],
            "-p:ProbeWindowsSDK="+refs["Microsoft.Windows.SDK.BuildTools"]]


def setup(folder,themes):
    folder.mkdir(parents=True)
    for name in ("MeowStartupProbe.csproj","App.xaml.cs"):
        shutil.copyfile(TEMPLATE/name,folder/name)
    manifest=(APP/"app.manifest").read_text(encoding="utf8").replace("MeowLauncher.WinUI.app","MeowStartupProbe.app")
    (folder/"app.manifest").write_text(manifest,encoding="utf8")
    dictionaries=[]
    for theme in themes:
        source=APP/"Themes"/(theme+".xaml")
        dest=folder/"Themes"/(theme+".xaml")
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(source,dest)  # identical application resource dictionary
        dictionaries.append(f'<ResourceDictionary Source="ms-appx:///Themes/{theme}.xaml" />')
    (folder/"App.xaml").write_text("""
<Application x:Class="MeowStartupProbe.App"
 xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
 xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">
 <Application.Resources><ResourceDictionary><ResourceDictionary.MergedDictionaries>
 <XamlControlsResources xmlns="using:Microsoft.UI.Xaml.Controls" />
 """+"\n".join(dictionaries)+"""
 </ResourceDictionary.MergedDictionaries></ResourceDictionary></Application.Resources>
</Application>""",encoding="utf8")


def run_probe(exe,results_file):
    # Environment restricted exactly to basic OS/runtime fields. No credentials or
    # app profile consumed by this test-only program.
    safe={"PATH","PATHEXT","SYSTEMROOT","WINDIR","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER",
          "PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMW6432","COMMONPROGRAMFILES","COMMONPROGRAMFILES(X86)",
          "PROGRAMDATA","USERPROFILE","USERNAME","APPDATA","LOCALAPPDATA","TEMP","TMP","COMSPEC",
          "PUBLIC","DOTNET_ROOT","SYSTEMDRIVE","ALLUSERSPROFILE","NUMBER_OF_PROCESSORS"}
    env={k:v for k,v in os.environ.items() if k.upper() in safe}
    env["MEOW_PROBE_REPORT"]=str(results_file)
    report={"layout":exe.parent.name,"status":"not-started",
            "resource_files":sorted(p.relative_to(exe.parent).as_posix() for p in exe.parent.rglob("*")
                                    if p.is_file() and p.suffix.lower() in {".pri",".xbf"})[:100]}
    proc=subprocess.Popen([str(exe)],cwd=exe.parent,env=env)
    try:
        full_window(proc,report)
        report["status"]="diagnostic-window-visible"
    except Blocked as e:
        report.update(status="diagnostic-window-unavailable",reason=str(e))
    finally:
        report["natural_exit"]=None if proc.poll() is None else f"0x{proc.returncode&0xffffffff:08x}"
        if proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: report["cleanup"]="termination timeout"
        report["markers"]=[]
        if results_file.is_file():
            for ln in results_file.read_text(encoding="utf8").splitlines()[:12]:
                item=json.loads(ln)
                report["markers"].append({k:safe_startup_message(v) for k,v in item.items() if v is not None})
    return report


def atomic_report(path,data):
    t=path.with_suffix(".tmp")
    t.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    t.replace(path)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("out",type=Path)
    a=p.parse_args()
    guard_info=guard()
    temp=Path(os.environ["RUNNER_TEMP"])/"meow-startup-probe"
    temp.mkdir(exist_ok=False)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    report={"meaning":"Diagnostic-only independent probe applications; not MeowLauncher UI acceptance",
            "source_commit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
            "run_id":os.getenv("GITHUB_RUN_ID"),"desktop":guard_info,"variants":[]}
    atomic_report(a.out,report)
    defaults_ok=False
    for slug,themes in VARIANTS:
        row={"variant":slug,"themes":list(themes),"layouts":[]}
        report["variants"].append(row)
        if slug!="controls-only" and not defaults_ok:
            row["status"]="not-run: baseline controls failed; diagnose runtime/layout first"
            atomic_report(a.out,report)
            continue
        folder=temp/slug
        setup(folder,themes)
        base=["dotnet","build",str(folder/"MeowStartupProbe.csproj"),"-c","Debug","-p:Platform=x64","-r","win-x64",*sdk_versions()]
        proc=subprocess.run(base,cwd=folder,timeout=220)
        if proc.returncode:
            row["status"]="build-failed"
            atomic_report(a.out,report)
            continue
        build=folder/"bin"/"x64"/"Debug"/"net8.0-windows10.0.19041.0"/"win-x64"/"MeowStartupProbe.exe"
        try:
            # Compare actual output with the actual production-style publish.
            row["layouts"].append(run_probe(build,folder/"build-status.jsonl"))
            publish=folder/"published"
            command=["dotnet","publish",str(folder/"MeowStartupProbe.csproj"),"-c","Debug","-p:Platform=x64","-r","win-x64",
                     "--self-contained","true","--no-restore","-o",str(publish),*sdk_versions()]
            if subprocess.run(command,cwd=folder,timeout=180).returncode:
                row["status"]="publish-failed"
                continue
            row["layouts"].append(run_probe(publish/"MeowStartupProbe.exe",folder/"publish-status.jsonl"))
            removed=[]
            for name in TRIM_FILES:  # only disposable probe publish files
                file=publish/name
                if file.is_file():
                    file.unlink()
                    removed.append(name)
            if removed:
                trimmed=run_probe(publish/"MeowStartupProbe.exe",folder/"trimmed-status.jsonl")
                trimmed.update(layout="publish-trimmed",removed=removed)
                row["layouts"].append(trimmed)
            row["status"]="observed"
            if slug=="controls-only":
                defaults_ok=any(x["status"]=="diagnostic-window-visible" for x in row["layouts"])
        except (OSError,subprocess.TimeoutExpired,ValueError) as e:
            row["status"]="diagnostic-error:"+type(e).__name__
        finally:
            print(json.dumps(row,ensure_ascii=False),flush=True)
            atomic_report(a.out,report)
    return int(not defaults_ok)


if __name__=="__main__":
    sys.exit(main())
