"""Opt-in silent foreground HWND video capture of the exact accepted public Beta.

No game launch, downloads, premium identity, developer routes, desktop or audio.
This records actual normal UI actions, never manufactures product footage.
"""
import argparse
import ctypes
import io
import json
import os
from pathlib import Path
import queue
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time

from ctypes import wintypes

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "windows-acceptance"))
from capture import Blocked, Desktop, full_window, guard, sha, wait_onboarding, wait_skin_preview, write_report
from routes import public_beta_routes

SOURCE = "eac161d6dc776595c7df6227e1ac2589028a30ea"
BUILD = "01226-23"
FPS = 24
SILENT = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def exact_header(pipe):
    result = queue.Queue(maxsize=1)

    def read():
        try:
            data = b""
            while len(data) < 8:
                more = pipe.read(8 - len(data))
                if not more:
                    break
                data += more
            result.put(data)
        except OSError:
            result.put(b"")

    threading.Thread(target=read, daemon=True).start()
    try:
        header = result.get(timeout=12)
    except queue.Empty as exc:
        raise Blocked("No sustained HWND capture header") from exc
    if len(header) != 8:
        raise Blocked("HWND recorder did not produce a valid header")
    width, height = struct.unpack("<II", header)
    if not (320 <= width <= 4096 and 240 <= height <= 4096):
        raise Blocked("Invalid HWND video extent")
    return width, height


def sample_frame(file, at):
    from PIL import Image, ImageStat
    frame = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(file), "-ss", str(at), "-frames:v", "1",
         "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20, creationflags=SILENT, check=True,
    ).stdout
    with Image.open(io.BytesIO(frame)) as im:
        w,h = im.size
        body = im.crop((w//4,h//6,w*9//10,h*9//10)).convert("RGB").resize((160,100))
        if max(ImageStat.Stat(body).stddev) < 5 or len(body.getcolors(16000) or []) < 32:
            raise Blocked("Recorded app frame was blank")
        return body


def verify_clip(file, seconds, changed):
    from PIL import ImageChops, ImageStat
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(file)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30, creationflags=SILENT, check=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    if len(streams) != 1 or streams[0].get("codec_type") != "video":
        raise Blocked("Clip must contain only the actual silent video stream")
    v = streams[0]
    frames = int(v.get("nb_read_frames", -1))
    if frames != FPS * seconds or abs(float(v["duration"]) - seconds) > .15:
        raise Blocked("Incomplete sustained clip")
    first = sample_frame(file, .25)
    last = sample_frame(file, seconds-.8)
    diff = max(ImageStat.Stat(ImageChops.difference(first,last)).mean)
    if changed and diff < .5:
        raise Blocked("Actual recorded source did not visibly change across normal navigation")
    return {"file":file.name,"sha256":sha(file),"width":v["width"],"height":v["height"],
            "fps":FPS,"frames":frames,"duration":seconds,"silent":True,
            "sample_frame_difference":round(diff,3)}


def record(ui, out, name, seconds, action=None):
    target = out / (name + ".mp4")
    helper = Path(os.environ["RUNNER_TEMP"]) / "meow-record-window.exe"
    if not helper.is_file() or ui.foreground() != ui.h:
        raise Blocked("Foreground main launcher HWND recorder unavailable")
    recorder = encoder = None
    try:
        with tempfile.TemporaryFile() as log, tempfile.TemporaryFile() as ff_log:
            recorder = subprocess.Popen(
                [str(helper), str(ui.h), str(ui.pid), str(ui.h), str(FPS), str(seconds)],
                stdout=subprocess.PIPE, stderr=log, bufsize=0, creationflags=SILENT,
            )
            assert recorder.stdout is not None
            width,height = exact_header(recorder.stdout)
            # Padded by at most one pixel for the encoder's even dimensions.
            # The actual launcher client pixels are not re-rendered or cropped.
            encoder = subprocess.Popen(
                ["ffmpeg", "-hide_banner", "-v", "error", "-f", "rawvideo", "-pixel_format", "bgra",
                 "-video_size", f"{width}x{height}", "-framerate", str(FPS), "-i", "pipe:0",
                 "-an", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264",
                 "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
                 "-movflags", "+faststart", "-y", str(target)],
                stdin=recorder.stdout, stdout=subprocess.DEVNULL, stderr=ff_log, creationflags=SILENT,
            )
            recorder.stdout.close()
            started = time.monotonic()
            if action is not None:
                time.sleep(.9)
                action()  # real selection via the foreground UI, no injected state
                if time.monotonic()-started >= seconds-.6:
                    raise Blocked("Navigation did not settle within the recorded clip")
            if recorder.wait(timeout=40) != 0 or encoder.wait(timeout=40) != 0:
                raise Blocked("HWND recording/encoding incomplete or lost foreground")
            log.seek(0)
            count = re.fullmatch(rb"frames=(\d+) compositor_updates=(\d+)\s*",log.read())
            if not count or int(count[1]) != seconds*FPS or int(count[2]) < 1:
                raise Blocked("Native recorder did not prove actual compositor frames")
            result=verify_clip(target,seconds,action is not None)
            result.update(source_width=width,source_height=height,compositor_updates=int(count[2]),
                          provider="sustained-WGC-HWND")
            return result
    except Exception:
        if target.exists():
            # Clean up only an incomplete disposable clip, never a good output.
            for p in (recorder,encoder):
                if p is not None and p.poll() is None:
                    p.kill()
                    p.wait(timeout=10)
            target.unlink(missing_ok=True)
        raise
    finally:
        for p in (recorder,encoder):
            if p is not None and p.poll() is None:
                p.kill()
                p.wait(timeout=10)


def actual_beta_launch(exe,report):
    if not exe.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve()) or exe.name != "MeowLauncher.WinUI.exe":
        raise Blocked("Expected disposable ordinary Beta publish")
    report["desktop"] = guard()
    permitted={"PATH","PATHEXT","SYSTEMROOT","WINDIR","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMW6432",
               "COMMONPROGRAMFILES","COMMONPROGRAMFILES(X86)","PROGRAMDATA","ALLUSERSPROFILE","SYSTEMDRIVE",
               "USERPROFILE","USERNAME","COMPUTERNAME","HOMEDRIVE","HOMEPATH","APPDATA","LOCALAPPDATA",
               "TEMP","TMP","COMSPEC","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","PUBLIC","DOTNET_ROOT"}
    env={k:v for k,v in os.environ.items() if k.upper() in permitted}
    env.update(MEOW_UI_ACCEPTANCE="1",MEOW_PYTHON=sys.executable,PYTHONUTF8="1",
               WEBVIEW2_USER_DATA_FOLDER=str(Path(os.environ["RUNNER_TEMP"])/"preview-webview"),
               WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--force-renderer-accessibility")
    report.update(exe_sha256=sha(exe),app_dll_sha256=sha(exe.with_suffix(".dll")))
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    return subprocess.Popen([str(exe)],cwd=exe.parent,env=env)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("candidate",type=Path)
    parser.add_argument("exe",type=Path)
    parser.add_argument("out",type=Path)
    a=parser.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    report=dict(source=SOURCE,beta_version="1.0.0-"+BUILD,source_role="accepted public Beta source, not promoted",
                run_id=os.getenv("GITHUB_RUN_ID"),tooling_commit=os.getenv("GITHUB_SHA"),
                status="running",clips=[],scope="actual UI, silent, no premium identity/gameplay/Doctor/install")
    proc=None
    try:
        actual=subprocess.check_output(["git","-C",str(a.candidate),"rev-parse","HEAD"],text=True).strip()
        if actual!=SOURCE or os.getenv("ACCEPTED_SHA")!=SOURCE or os.getenv("ACCEPTED_BETA_BUILD")!=BUILD:
            raise Blocked("Source/build does not match accepted public Beta")
        proc=actual_beta_launch(a.exe.resolve(strict=True),report)
        child_session=wintypes.DWORD()
        if not ctypes.windll.kernel32.ProcessIdToSessionId(proc.pid,ctypes.byref(child_session)) or child_session.value!=report["desktop"]["session_id"]:
            raise Blocked("Launcher not in same confirmed input desktop")
        ui=Desktop(full_window(proc,report))
        report["monitor_geometry"]=ui.monitor_geometry()
        # Ordinary visible OOBE, including switching update check off and
        # allowing its initial normal notice to expire before video.
        for phase,slug,clicks,marker,after in public_beta_routes():
            for click in clicks:
                ui.click(click)
            if slug=="home":
                wait_onboarding()
                ui.find(report["beta_version"],15)
                prefs=Path(os.environ["LOCALAPPDATA"])/"MeowLauncher.WinUI"/"app.json"
                if json.loads(prefs.read_text(encoding="utf8")).get("CheckUpdatesOnStartup") is not False:
                    raise Blocked("Actual OOBE did not save auto-update off")
            ui.marker(marker,45)
            if slug=="home-clean":
                break
        report["actual_public_version_observed"]=True

        def clip(name, seconds, preparation, action=None, meaning=""):
            row={"id":name,"status":"recording","meaning":meaning}
            report["clips"].append(row)
            try:
                preparation()
                ui.foreground()
                row.update(record(ui,a.out,name,seconds,action),status="recorded")
            except Exception as e:
                row.update(status="blocked",reason=str(e) if isinstance(e,Blocked) else type(e).__name__)
            write_report(a.out,report)

        def widgets():
            ui.click("切换到组件板")
            ui.marker("+切换到组件板",3)
        clip("01-home-widgets",6,lambda: ui.marker("切换到组件板",5),widgets,
             "Clean Home and real component-board transition")

        def versions_setup():
            ui.click("#NavGet")
            ui.click("下载版本")
            ui.find("#VersionList",35)
            ui.marker("正式版",5)
        def version_detail():
            ui.click("FIRST_LIST:VersionList")
            ui.marker("开始下载并安装此版本",4)
        clip("02-version-catalogue-detail",7,versions_setup,version_detail,
             "Actual public Mojang catalogue and real version detail, no download clicked")

        def online_setup():
            ui.click("#NavGet")
            ui.click("在线资源")
            ui.click("数据源：Modrinth")
            ui.click("官方")
            ui.click("分类：Mod")
            ui.online_terminal()
            ui.find("#ResultsList",12)
        def project_detail():
            ui.click("FIRST_LIST:ResultsList")
            ui.marker("在浏览器打开项目页",5)
        clip("03-public-modrinth-detail",8,online_setup,project_detail,
             "Actual live official public Modrinth results and project detail, no install")

        def settings_setup():
            ui.click("#NavSettings")
            ui.click("外观设置")
            ui.marker("主题模式",8)
        def game_settings():
            ui.click("游戏与进程设置")
            ui.marker("Java 管理…|Java 运行时",4)
        clip("04-settings-transition",6,settings_setup,game_settings,
             "Actual appearance and game/Java settings, no setting changes")

        def skin_setup():
            ui.click("#NavAccount")
            ui.marker("添加账户&&未登录",10)
            for click in ["添加账户","添加离线账户","TYPE_OFFLINE_NAME","@Button:添加"]:
                ui.click(click)
            ui.marker("MeowGuest",12)
            trace=Path(os.environ["LOCALAPPDATA"])/"MeowLauncher.WinUI"/"trace.log"
            offset=trace.stat().st_size if trace.is_file() else 0
            ui.click("皮肤与披风")
            result=wait_skin_preview(ui,trace,offset)
            if result.get("skin_preview_mode")!="interactive-3D" or result.get("actual_skin_render_trace") is not True:
                raise Blocked("Actual request-correlated 3D renderer did not acknowledge the local skin")
            ui.marker("返回账户",10)
            # Account-created notice is transient; wait for its legitimate auto-dismiss.
            ui.wait_startup_toast()
        clip("05-actual-local-skin",5,skin_setup,None,
             "Actual default local Steve 3D renderer on disposable offline MeowGuest; no real account credentials")
        if proc.poll() is not None:
            raise Blocked("App exited before recorder cleanup")
        report["status"]="recorded" if all(x["status"]=="recorded" for x in report["clips"]) else "partial"
    except Exception as e:
        report.update(status="blocked",reason=str(e) if isinstance(e,Blocked) else type(e).__name__)
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: proc.kill()
        write_report(a.out,report)
    print("Actual public Beta clip capture:",report["status"],flush=True)
    return int(report["status"]!="recorded")


if __name__=="__main__":
    sys.exit(main())
