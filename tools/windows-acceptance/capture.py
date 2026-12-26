"""Real HWND/UI Automation acceptance; intended ONLY for ephemeral GitHub-hosted Windows."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import time
from ctypes import wintypes
from datetime import datetime, timezone

from routes import gates, routes, scope, public_beta_routes
from startup_diagnostics import snapshot
from local_fixture import seed, seed_nested

ROOT = Path(__file__).resolve().parents[2]


class Blocked(RuntimeError):
    pass


class NoControl(Blocked):
    pass


class PrerequisiteAbsent(Blocked):
    pass


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_report(out, report):
    data = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    tmp = out / "report.tmp"
    tmp.write_text(data, encoding="utf-8")
    tmp.replace(out / "report.json")


def guard():
    env = os.environ
    if sys.platform != "win32" or env.get("GITHUB_ACTIONS") != "true" or env.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise Blocked("Not a disposable GitHub-hosted Windows runner")
    # Paths read by native .NET KnownFolders aren't necessarily redirected by environment overrides.
    for parent, names in [("APPDATA", ["MeowLauncher", ".minecraft"]),
                          ("LOCALAPPDATA", ["MeowLauncher", "MeowLauncher.WinUI", "Packages/Microsoft.MinecraftUWP_8wekyb3d8bbwe"])]:
        if any((Path(env[parent]) / name).exists() for name in names):
            raise Blocked("Launcher/game profile already present; refusing to use it")
    flags = wintypes.DWORD()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(flags)) or flags.value == 0:
        raise Blocked("Runner has no interactive session (session 0)")
    user = ctypes.windll.user32
    user.OpenInputDesktop.restype = wintypes.HANDLE
    user.GetThreadDesktop.restype = wintypes.HANDLE
    handle = user.OpenInputDesktop(0, False, 0x0101)  # DESKTOP_READOBJECTS | DESKTOP_SWITCHDESKTOP
    if not handle:
        raise Blocked("No unlocked input desktop")
    try:
        def desktop_name(h):
            buf=ctypes.create_unicode_buffer(256)
            needed=wintypes.DWORD()
            if not user.GetUserObjectInformationW(wintypes.HANDLE(h),2,buf,ctypes.sizeof(buf),ctypes.byref(needed)):
                raise Blocked("Cannot confirm active desktop")
            return buf.value
        thread=user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
        if not thread or desktop_name(thread) != desktop_name(handle):
            raise Blocked("Runner thread is not attached to the input desktop")
        if not user.SwitchDesktop(wintypes.HANDLE(handle)):
            raise Blocked("Input desktop is locked or unavailable")
    finally:
        user.CloseDesktop(wintypes.HANDLE(handle))
    return dict(session_id=flags.value, input_desktop_confirmed=True, windows_build=sys.getwindowsversion().build)


def ancestor(hwnd,flag=2):
    api=ctypes.windll.user32.GetAncestor
    api.restype=wintypes.HWND
    return api(wintypes.HWND(hwnd),flag)


def full_window(proc, report):
    import win32gui as wg
    import win32process as wp
    end = time.monotonic() + 75
    while time.monotonic() < end:
        if proc.poll() is not None:
            raise Blocked(f"Launcher exited before showing a window: 0x{proc.returncode & 0xFFFFFFFF:08x}")
        matches, owned = [], []
        def visit(h, _):
            if wp.GetWindowThreadProcessId(h)[1] != proc.pid:
                return True
            try:
                l,t,r,b=wg.GetClientRect(h)
                cls=wg.GetClassName(h)
                visible=bool(wg.IsWindowVisible(h))
                root=ancestor(h)==h
                owned.append(dict(class_name=cls[:120],visible=visible,extent=[r-l,b-t],root=root))
                if visible and root and r-l>=480 and b-t>=320:
                    matches.append((cls=="WinUIDesktopWin32WindowClass",(r-l)*(b-t),h))
            except Exception:
                pass  # The process can close a helper HWND during enumeration.
            return True
        wg.EnumWindows(visit,None)
        report["own_windows_last_observed"]=owned[:20]
        if matches:
            return max(matches)[2]
        time.sleep(.3)
    raise Blocked("Launcher process alive but no usable window on confirmed input desktop")


class Desktop:
    def __init__(self, h):
        import win32gui as wg
        import win32process as wp
        from pywinauto import Desktop as UIA
        self.h, self.wg = h, wg
        self.wp=wp
        self.pid=wp.GetWindowThreadProcessId(h)[1]
        self.root = UIA(backend="uia").window(handle=h).wrapper_object()
        self.root.set_focus()
        self.foreground()
        self.previous = None
        self.home_original_rect=None

    def app_surface(self,h):
        if not h: return False
        try:
            if self.wp.GetWindowThreadProcessId(h)[1]!=self.pid: return False
            if h==self.h: return True
            # WinUI MenuFlyout may have its own native popup root. Require the
            # same test process plus a native owner relationship or a popup class.
            return ancestor(h,3)==self.h or self.wg.GetWindow(h,4)==self.h or "popup" in self.wg.GetClassName(h).lower()
        except Exception:
            return False

    def foreground(self):
        h=self.wg.GetForegroundWindow()
        if not self.app_surface(h):
            raise Blocked("Launcher is not foreground; no input or pixels taken")
        return h

    def marker(self,selectors,time_limit=25):
        for selector in selectors.split("&&"):
            self.find(selector,time_limit)

    def online_terminal(self):
        self.find("#ResultsList|重试搜索|当前处于离线状态|没有找到结果|这个来源需要先选分类",35)
        time.sleep(.8)

    def find(self, selectors, seconds=10, parent=None):
        from pywinauto.findwindows import find_elements
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.foreground()
            for query in selectors.split("|"):
                selected = query.startswith("+")
                disabled = query.startswith("!")
                query = query.lstrip("+!")
                opts = {}
                if query.startswith("@"):
                    kind, query = query[1:].split(":", 1)
                    opts["control_type"] = kind
                if query.startswith("#"):
                    opts["auto_id"] = query[1:]
                else:
                    opts["title"] = query
                from pywinauto.controls.uiawrapper import UIAWrapper
                for info in find_elements(backend="uia", parent=(parent or self.root).element_info, top_level_only=False, **opts):
                    el = UIAWrapper(info)
                    if not el.is_visible() or not el.rectangle().width() or not el.rectangle().height():
                        continue
                    if disabled and el.is_enabled(): continue
                    if selected:
                        elem = el.element_info.element
                        if not (elem.CurrentItemStatus == "已选中" or elem.GetCurrentPropertyValue(30079) is True
                                or elem.GetCurrentPropertyValue(30086) == 1):  # SelectionItemIsSelected, ToggleState
                            continue
                    return el
            time.sleep(.25)
        raise NoControl("Expected visible control not found: " + selectors)

    def element_surface(self,el):
        self.foreground()
        r=el.rectangle()
        pos=((r.left+r.right)//2,(r.top+r.bottom)//2)
        h=ancestor(self.wg.WindowFromPoint(pos))
        if not self.app_surface(h):
            raise Blocked("Click target is not an unobscured app-owned surface")
        return h,pos

    def click_diagnostics(self,el):
        info=el.element_info
        box=el.rectangle()
        surface,pos=self.element_surface(el)
        def read(property_):
            try: return getattr(info.element,property_)
            except Exception: return "unavailable"
        details=dict(name=info.name,automation_id=info.automation_id,control_type=info.control_type,
                     rect=[box.left,box.top,box.right,box.bottom],point=list(pos),
                     enabled=el.is_enabled(),visible=el.is_visible(),
                     item_status=read("CurrentItemStatus"),offscreen=read("CurrentIsOffscreen"),
                     native_class=self.wg.GetClassName(surface))
        try:
            from pywinauto.uia_element_info import UIAElementInfo
            hit=UIAElementInfo.from_point(*pos)
            if hit.process_id==self.pid:
                details["uia_hit"]={"name":hit.name,"automation_id":hit.automation_id,"control_type":hit.control_type}
            else:
                details["uia_hit"]="not app-owned"
        except Exception as e:
            details["uia_hit"]="unavailable: "+type(e).__name__
        return details

    def monitor_geometry(self):
        import win32api as wa
        self.foreground()
        monitor=wa.GetMonitorInfo(wa.MonitorFromWindow(self.h,2))
        return {"window":list(self.wg.GetWindowRect(self.h)), "monitor":list(monitor["Monitor"]),
                "work_area":list(monitor["Work"]),
                "virtual_desktop_xywh":[wa.GetSystemMetrics(i) for i in (76,77,78,79)]}

    def home_pointer_attempt(self,el,event):
        import win32api as wa
        from pywinauto import mouse
        _,requested=self.element_surface(el)
        event["monitor_geometry"]=self.monitor_geometry()
        try:
            event["requested_point_on_monitor"]=bool(wa.MonitorFromPoint(requested,0))
        except Exception:
            event["requested_point_on_monitor"]=False
        # Windows may clamp an off-screen SetCursorPos to the real monitor.
        # Full HWND WGC and UIA can misleadingly include that off-screen region.
        # Record the physical cursor, and don't click a different control.
        try:
            wa.SetCursorPos(requested)
        except Exception as e:
            event["cursor_move_error"]=type(e).__name__
        time.sleep(.18)
        actual=wa.GetCursorPos()
        event["actual_cursor_after_move"]=list(actual)
        event["cursor_clamped"]=tuple(requested)!=tuple(actual)
        box=el.rectangle()
        inside=box.left<=actual[0]<box.right and box.top<=actual[1]<box.bottom
        event["actual_cursor_inside_target"]=inside
        self.foreground()
        owner=ancestor(self.wg.WindowFromPoint(actual))
        if not inside or not self.app_surface(owner):
            event["pointer_result"]="physical cursor cannot reach the requested control; no other control clicked"
            return False
        if not el.is_enabled():
            raise Blocked("Home edit control not enabled")
        mouse.click(coords=actual)
        event["actual_cursor_after_click"]=list(wa.GetCursorPos())
        time.sleep(.38)
        return True

    def home_edit_action(self,before,expected,row_,out,entering):
        label="enter" if entering else "exit"
        el=self.find(before,15)
        event=self.click_diagnostics(el)
        row_.setdefault("edit_interactions",{})[label]=event
        if self.home_pointer_attempt(el,event):
            try:
                self.marker(expected,5)
                event["input_method"]="physical-pointer"
                return
            except NoControl:
                event["pointer_result"]="requested edit state was not observed after actual click"
        try:
            proof=self.capture(out/("diagnostic-home-edit-"+label+"-mouse.png"),require_distinct=False)
            event["pointer_attempt_image"]=proof
        except Blocked as e:
            event["pointer_attempt_capture"]=str(e)
        # Invoke the same visible enabled production button through normal UI
        # accessibility. This does not establish physical pointer acceptance.
        el=self.find(before,5)
        event["before_invoke"]=self.click_diagnostics(el)
        if not el.is_enabled() or not el.is_visible():
            raise Blocked("Visible enabled edit control was not available for accessibility invocation")
        try:
            el.iface_invoke.Invoke()
        except Exception as e:
            raise Blocked("Normal UIA Invoke failed on the edit control: "+type(e).__name__) from e
        self.marker(expected,10)
        event["input_method"]="native-UIA-Invoke"
        row_["interaction_limitation"]="Home edit worked via real accessibility Invoke, but physical-pointer result remains unverified."

    def mouse_element(self,el,query):
        if not el.is_enabled():
            raise Blocked("Disabled control: " + query)
        _,pos=self.element_surface(el)
        from pywinauto import mouse
        mouse.click(coords=pos)
        time.sleep(.38)

    def resize_home(self):
        import win32api as wa
        self.foreground()
        l,t,r,b=self.wg.GetWindowRect(self.h)
        old=(l,t,r,b)
        before=self.wg.GetClientRect(self.h)
        work=wa.GetMonitorInfo(wa.MonitorFromWindow(self.h,2))["Work"]
        wl,wt,wr,wb=work
        width=min(r-l+160,wr-wl-16)
        height=min(b-t+100,wb-wt-16)
        if width<r-l+32 and height<b-t+32:
            raise PrerequisiteAbsent("Hosted work area has no room for an observable larger window")
        x=max(wl,min(l,wr-width))
        y=max(wt,min(t,wb-height))
        self.home_original_rect=old
        # Actual HWND resize invokes the production window/layout events;
        # only this disposable test app's own window may be resized.
        self.wg.SetWindowPos(self.h,0,x,y,width,height,0x14)
        time.sleep(1.2)
        after=self.wg.GetClientRect(self.h)
        if after==before:
            self.restore_home()
            raise Blocked("Native HWND resize did not change the app client size")
        return {"before_client":[before[2]-before[0],before[3]-before[1]],
                "after_client":[after[2]-after[0],after[3]-after[1]]}

    def restore_home(self):
        if self.home_original_rect is None: return
        self.foreground()
        l,t,r,b=self.home_original_rect
        self.wg.SetWindowPos(self.h,0,l,t,r-l,b-t,0x14)
        self.home_original_rect=None
        time.sleep(.8)

    def assert_absent(self,selectors):
        for selector in selectors.split("|"):
            try: self.find(selector,2)
            except NoControl: continue
            raise Blocked("Unexpected control visible: "+selector)

    def public_failed_task_gate(self,fixture_id):
        # Require a visible *failed task row*, not just the drawer/chip.
        # The fixture title, failed-row copy button and no-account detail must
        # all be under the task-list's own accessible subtree.
        # The ItemsControl may itself have no peer on some WinUI builds.
        # In that case climb the actual visible copy button's UIA ancestors
        # until the fixture title and exact no-account failure share its row.
        reason="还没有登录 Minecraft 账号，请先在账户页添加账户。"
        copy=self.find("复制诊断信息",20)
        try:
            scope=self.find("#FailedTasksList",4)
            self.find(fixture_id,10,parent=scope)
            self.find(reason,15,parent=scope)
        except NoControl:
            matched=False
            scope=copy
            for _ in range(7):
                scope=scope.parent()
                if scope is None or scope.element_info==self.root.element_info: break
                try:
                    self.find(fixture_id,1,parent=scope)
                    self.find(reason,1,parent=scope)
                    matched=True
                    break
                except NoControl: continue
            if not matched:
                raise Blocked("Could not correlate the genuine failed row to the expected no-account fixture")
        self.assert_absent("诊断这次游戏启动|Meow Doctor|#DoctorButton")
        return {"failed_row":fixture_id,"failure_reason":"signed-out account guard (no game/client install)",
                "positive_markers":["copy diagnostics","no-account failure message"],"doctor_entry_visible":False}

    def wait_startup_toast(self):
        import win32api as wa
        self.foreground()
        r=self.root.rectangle()
        safe=(r.left+100,r.top+20)
        if not self.app_surface(ancestor(self.wg.WindowFromPoint(safe))):
            raise Blocked("Cannot park the pointer on the launcher header")
        wa.SetCursorPos(safe)
        actual=wa.GetCursorPos()
        if not self.app_surface(ancestor(self.wg.WindowFromPoint(actual))):
            raise Blocked("Physical cursor could not reach launcher header")
        # Keep the original first-run notification screenshot. The second Home
        # evidence waits for the normal informational toast timer; no editing
        # pixels or changing persisted preferences / notification history.
        deadline=time.monotonic()+18
        time.sleep(6.8)
        while time.monotonic()<deadline:
            try:
                self.find("@Button:关闭通知",1)
            except NoControl:
                time.sleep(.7)
                try: self.find("@Button:关闭通知",1)
                except NoControl: return
            time.sleep(.4)
        raise Blocked("Startup notification has not automatically dismissed")

    def click(self, query):
        self.foreground()
        if query=="WAIT_STARTUP_TOAST":
            self.wait_startup_toast()
            return
        if query=="DISABLE_UPDATE_CHECK":
            checkbox=self.find("@CheckBox:自动检查更新",20)
            value=checkbox.element_info.element.GetCurrentPropertyValue(30086)
            if value==1: self.mouse_element(checkbox,query)
            if checkbox.element_info.element.GetCurrentPropertyValue(30086)!=0:
                raise Blocked("Could not confirm automatic update check switched off in actual OOBE")
            return
        if query=="ASSERT_SIGNED_OUT":
            self.marker("未登录&&添加账户",10)
            return
        if query=="OPEN_FAILED_TASK":
            # Real task center interaction after the real failed fixture launch.
            # It is forbidden to proceed through login, download or Java dialogs.
            self.click("#Trigger")
            self.click("@RadioButton:任务")
            return
        if query.startswith("SCROLL_TO:"):
            name=query.split(":",1)[1]
            for _ in range(5):
                try:
                    self.mouse_element(self.find(name,2),query)
                    return
                except NoControl:
                    self.foreground()
                    r=self.root.rectangle()
                    pos=(r.right-100,(r.top+r.bottom)//2)
                    if ancestor(self.wg.WindowFromPoint(pos))!=self.h:
                        raise Blocked("Cannot scroll unobscured app content")
                    from pywinauto import mouse
                    mouse.scroll(coords=pos,wheel_dist=-5)
                    time.sleep(.4)
            raise NoControl("Control not visible after scrolling: "+name)
        if query.startswith("FIRST_LIST:"):
            scope=self.find("#"+query.split(":",1)[1],35)
            from pywinauto.findwindows import find_elements
            from pywinauto.controls.uiawrapper import UIAWrapper
            rows=[UIAWrapper(x) for x in find_elements(parent=scope.element_info,backend="uia",
                                                      top_level_only=False,control_type="ListItem")]
            for el in rows:
                if el.is_visible() and el.rectangle().width()>0 and el.rectangle().height()>0:
                    self.mouse_element(el,query)
                    return
            raise NoControl("No visible result in "+query)
        if query.startswith("TYPE_EDIT:"):
            _,selector,value=query.split(":",2)
            el=self.find(selector)
            self.mouse_element(el,query)
            from pywinauto.keyboard import send_keys
            self.foreground()
            send_keys("^a"+value,with_spaces=True)
            return
        if query.startswith("TYPE_IN:"):
            _,id_,value=query.split(":",2)
            scope=self.find("#"+id_)
            from pywinauto.findwindows import find_elements
            from pywinauto.controls.uiawrapper import UIAWrapper
            for item in find_elements(parent=scope.element_info,backend="uia",top_level_only=False,control_type="Edit"):
                el=UIAWrapper(item)
                if el.is_visible() and el.is_enabled():
                    self.mouse_element(el,query)
                    from pywinauto.keyboard import send_keys
                    self.foreground()
                    send_keys("^a"+value+"{ENTER}",with_spaces=True)
                    time.sleep(.5)
                    return
            raise NoControl("No visible native page query edit: "+id_)
        if query == "TYPE_OFFLINE_NAME":
            from pywinauto.keyboard import send_keys
            self.find("购买 Minecraft")
            el=self.find("@Edit:请输入玩家名|@Edit:")
            el.set_focus()
            self.foreground()
            send_keys("MeowGuest")
            return
        if query == "ESC":
            from pywinauto.keyboard import send_keys
            send_keys("{ESC}")
            time.sleep(.35)
            return
        if query.startswith("?"):
            try: el=self.find(query[1:],2)
            except NoControl: return
        else:
            el=self.find(query,20)
        self.mouse_element(el,query)

    def window_pixels(self,hwnd):
        from PIL import Image
        helper = Path(os.environ["RUNNER_TEMP"]) / "meow-capture-window.exe"
        if helper.is_file():
            import win32process
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            try:
                frame = subprocess.run([str(helper), str(hwnd), str(pid),str(self.foreground())], stdout=subprocess.PIPE,
                                       timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            except (OSError, subprocess.TimeoutExpired):
                frame = None
            if frame is not None and frame.returncode == 0 and len(frame.stdout) > 8:
                width, height = struct.unpack("<II", frame.stdout[:8])
                if 24 <= min(width,height) and max(width,height) <= 8192 and len(frame.stdout) == 8+4*width*height:
                    yield Image.frombytes("RGB", (width,height), frame.stdout[8:], "raw", "BGRX"), "WGC-HWND"
        wg = self.wg
        _, _, width, height = wg.GetClientRect(hwnd)
        if min(width, height) < 24 or max(width, height) > 8192:
            raise Blocked("Invalid launcher surface extent")
        rawdc = wg.GetDC(hwnd)
        # Use static Win32 DC/bitmap APIs: a window DC must be ReleaseDC'ed, never DeleteDC'ed.
        gdi = ctypes.windll.gdi32
        gdi.CreateCompatibleDC.restype = wintypes.HDC
        gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        gdi.SelectObject.restype = wintypes.HGDIOBJ
        raw = wintypes.HDC(rawdc)
        mem = wintypes.HDC(gdi.CreateCompatibleDC(raw))
        bitmap = wintypes.HBITMAP(gdi.CreateCompatibleBitmap(raw, width, height))
        if not mem or not bitmap:
            if mem: gdi.DeleteDC(mem)
            if bitmap: gdi.DeleteObject(bitmap)
            wg.ReleaseDC(hwnd, rawdc)
            raise Blocked("Cannot allocate window capture bitmap")
        old = wintypes.HGDIOBJ(gdi.SelectObject(mem, bitmap))
        try:
            ok = ctypes.windll.user32.PrintWindow(wintypes.HWND(hwnd), mem, 3)
            if not ok:
                raise Blocked("PrintWindow refused this client surface")
            # GetDIBits normalizes device pixel format to a top-down 32-bit image.
            gdi.SelectObject(mem, old)
            header = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0))
            pixels = ctypes.create_string_buffer(width * height * 4)
            if gdi.GetDIBits(raw, bitmap, 0, height, pixels, header, 0) != height:
                raise Blocked("Cannot read launcher bitmap")
            img = Image.frombytes("RGB", (width, height), pixels.raw, "raw", "BGRX")
        finally:
            gdi.SelectObject(mem, old)
            gdi.DeleteObject(bitmap)
            gdi.DeleteDC(mem)
            wg.ReleaseDC(hwnd, rawdc)
        yield img, "PrintWindow-client"

    def capture(self,target,popup_marker=None,require_distinct=True):
        from PIL import ImageStat
        hwnd=self.h
        if popup_marker is not None:
            hwnd,_=self.element_surface(self.find(popup_marker,10))
        deadline=time.monotonic()+14
        while time.monotonic()<deadline:
            self.foreground()
            try:
                for img,provider in self.window_pixels(hwnd):
                    width,height=img.size
                    body=(img if hwnd!=self.h else img.crop((width//4,height//6,width*9//10,height*9//10))).resize((160,100))
                    if max(ImageStat.Stat(body).stddev)<5 or len(body.getcolors(16000) or [])<32:
                        continue
                    sig=hashlib.sha256(img.tobytes()).hexdigest()
                    if require_distinct and sig==self.previous:
                        # Never substitute a different provider just to disguise a repeated frame.
                        break
                    self.foreground()
                    img.save(target,format="PNG")
                    if require_distinct: self.previous=sig
                    return dict(image=target.name,sha256=sha(target),width=width,height=height,provider=provider,surface="owned-popup" if hwnd!=self.h else "main-window")
            except Blocked:
                # A transient compositor/PrintWindow failure is not a pass.
                # Recheck foreground on the next real capture attempt.
                pass
            time.sleep(.65)
        raise Blocked("No distinct nonblank app client frame after render wait")


def wait_onboarding():
    # MainWindow's normal OOBE finish overlays an animated 1.9s sketch, with a
    # final 520ms crossfade. Underlying UIA controls can be visible before then.
    trace=Path(os.environ["LOCALAPPDATA"])/"MeowLauncher.WinUI"/"trace.log"
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        if trace.is_file() and "Onboarding: finished" in trace.read_text(encoding="utf8",errors="replace")[-100000:]:
            time.sleep(.7)
            return
        time.sleep(.3)
    raise Blocked("Normal onboarding finish marker not reached")


SKIN_STATIC = "3D 预览不可用 · 本地皮肤头像（静态）"
SKIN_ERROR = "3D 预览加载失败"
SKIN_SHOWN_TRACE = "[SkinViewer3D] Showing skin view"
SKIN_RENDER_TRACE = "[SkinViewer3D] 实际皮肤 3D 渲染完成"
SKIN_STATIC_RENDER_TRACE = "[SkinViewer3D] 已显示实际本地皮肤静态头像（非交互 3D）"


def skin_trace_since(trace, offset):
    try:
        with trace.open("rb") as f:
            f.seek(offset)
            return f.read(524288).decode("utf8", errors="replace").split(SKIN_SHOWN_TRACE, 1)[1]
    except (OSError, IndexError):
        return ""


def wait_skin_preview(ui, trace, offset):
    # The successful request-correlated JS skin ACK is logged by production
    # after the actual render. The ready TextBlock can be collapsed/occluded
    # by the WebView UIA subtree. Never depend on finding a stale ready label.
    # Read ONLY new route-scoped records after Showing skin view.
    deadline = time.monotonic() + 35
    error_deadline = None
    while time.monotonic() < min(deadline, error_deadline or deadline):
        ui.foreground()
        current = skin_trace_since(trace, offset)
        if SKIN_RENDER_TRACE in current:
            return dict(skin_preview_mode="interactive-3D", actual_skin_render_trace=True)
        if SKIN_STATIC_RENDER_TRACE in current:
            ui.marker(SKIN_STATIC, 10)
            return dict(skin_preview_mode="static-head-fallback", static_head_render_trace=True,
                        limitation="Actual local static skin avatar rendered; interactive WebGL/3D unavailable.")
        if "[SkinViewer3D] 3D 预览不可用：" in current or "[SkinViewer3D] 皮肤未完成 3D 渲染：" in current:
            if error_deadline is None:
                error_deadline = time.monotonic() + 10
        time.sleep(.3)
    # Capture this actual page even if its renderer reports an error or never
    # acknowledges. The report stays blocked, and other routes still run.
    current = skin_trace_since(trace, offset)
    error_reported = "[SkinViewer3D] 3D 预览不可用：" in current or "[SkinViewer3D] 皮肤未完成 3D 渲染：" in current
    return dict(skin_preview_mode="error", renderer_error_trace=error_reported,
                limitation="No actual skin render acknowledgement; interactive 3D not verified.")


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", type=Path)
    parser.add_argument("out", type=Path)
    a = parser.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    channel=os.getenv("CANDIDATE_CHANNEL","review")
    if channel not in {"review","beta"}: raise Blocked("Unknown CI build channel")
    candidate_routes=public_beta_routes() if channel=="beta" else routes
    rows = [dict(id=slug, phase=phase, status="not-run", **({"review_only_feature":True} if slug in {"doctor-empty","fixture-doctor"} else {})) for phase, slug, *_ in candidate_routes]
    report = dict(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  run_id=os.getenv("GITHUB_RUN_ID"), run_attempt=os.getenv("GITHUB_RUN_ATTEMPT"),
                  status="running", layout=os.getenv("CANDIDATE_LAYOUT","publish"), channel=channel,
                  network="public-catalog read-only" if os.getenv("CANDIDATE_PUBLIC_CATALOG")=="1" else "offline",
                  profile="fresh; no signed-in accounts or installed game; later clearly-labelled local fixtures",
                  inventory={key:dict(phases=phases, not_covered=gap) for key,(phases,gap) in scope.items()},
                  review_only_features={"Meow Doctor":"Owner deferred from public 1.0; Review-only diagnostic evidence, not a public release feature."},
                  release_blockers={
                      "premium_microsoft_oauth_and_social":{"status":"not-run","reason":"No authorized premium test credentials, friends or real social account."},
                      "minecraft_install_and_real_launch":{"status":"not-run","reason":"No licensed game/runtime fixture or actual gameplay; local fixture is metadata-only. Public Beta intentional no-account failed task is not game launch or install certification."},
                      "valid_world_and_gameplay_screenshot":{"status":"not-run","reason":"Local disposable world/preview fixtures are not gameplay data."},
                      "signed_online_component_and_room":{"status":"not-run","reason":"No authorized online identity pair, signed service config or room endpoint fixture."},
                      "production_installer_and_installed_upgrade":{"status":"not-run","reason":"Private installer/signing recipe and installed production baseline unavailable; portable rehearsal is separate."},
                      "client_OS_gpu_and_accessibility_matrix":{"status":"not-run","reason":"Hosted Windows Server images not equivalent to every Windows 10/11 client/GPU/DPI/accessibility environment."}},

                  capture="Windows Graphics Capture(HWND) or PrintWindow(client only); visible UI Automation + foreground mouse input", routes=rows)
    proc = None
    launched_at = None
    try:
        write_report(a.out, report)
        report["desktop"] = guard()
        if report["layout"]=="publish-xbf-diagnostic":
            report["diagnostic_only"]=True
            report["compiled_xbf"]=json.loads((Path(os.environ["RUNNER_TEMP"])/"compiled-xbf-summary.json").read_text(encoding="utf8"))
        exe = a.exe.resolve(strict=True)
        if not exe.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve()) or exe.name != "MeowLauncher.WinUI.exe":
            raise Blocked("Executable must be from the disposable candidate output")
        if not re.fullmatch(r"[0-9a-f]{40}", report["commit"]) or os.environ.get("CANDIDATE_SHA") != report["commit"]:
            raise Blocked("Checkout does not match the requested PR head")
        # Limit launch environment. Never hand the app runner credentials or writable GitHub command files.
        permitted = {"PATH","PATHEXT","SYSTEMROOT","WINDIR","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMW6432",
                     "COMMONPROGRAMFILES","COMMONPROGRAMFILES(X86)","PROGRAMDATA","ALLUSERSPROFILE","SYSTEMDRIVE",
                     "USERPROFILE","USERNAME","COMPUTERNAME","HOMEDRIVE","HOMEPATH","APPDATA","LOCALAPPDATA",
                     "TEMP","TMP","COMSPEC","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","PUBLIC","DOTNET_ROOT"}
        env = {k:v for k,v in os.environ.items() if k.upper() in permitted}
        env.update(MEOW_UI_ACCEPTANCE="1", MEOW_PYTHON=sys.executable, PYTHONUTF8="1",
                   COREHOST_TRACE="1", COREHOST_TRACEFILE=str(Path(os.environ["RUNNER_TEMP"])/"meow-host.log"),
                   WEBVIEW2_USER_DATA_FOLDER=str(Path(os.environ["RUNNER_TEMP"]) / "meow-webview"),
                   WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--force-renderer-accessibility")
        if report["network"]=="offline": env["MEOW_TEST_OFFLINE"]="1"
        report["exe_sha256"] = sha(exe)
        report["app_dll_sha256"] = sha(exe.with_suffix(".dll"))
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        report["publish_layout"]={name:(exe.parent/name).is_file() for name in
            ("coreclr.dll","hostfxr.dll","Microsoft.UI.Xaml.dll","Microsoft.WindowsAppRuntime.Bootstrap.dll",
             "MeowLauncher.WinUI.pri","MeowLauncher.WinUI.runtimeconfig.json","Assets/Onboarding/oobe.html","Backend/sidecar.py")}
        report["publish_layout"]["resource_files"]=sorted(
            p.relative_to(exe.parent).as_posix() for p in exe.parent.rglob("*")
            if p.is_file() and p.suffix.lower() in {".pri",".xbf"})[:200]
        launched_at = datetime.now(timezone.utc)
        proc = subprocess.Popen([str(exe)], cwd=exe.parent, env=env)
        child_session=wintypes.DWORD()
        if not ctypes.windll.kernel32.ProcessIdToSessionId(proc.pid,ctypes.byref(child_session)) or child_session.value!=report["desktop"]["session_id"]:
            raise Blocked("Launcher is not in the confirmed interactive session")
        ui = Desktop(full_window(proc,report))
        report["windows_build"] = sys.getwindowsversion().build
        report["window_dpi"] = ctypes.windll.user32.GetDpiForWindow(wintypes.HWND(ui.h))
        report["monitor_geometry"] = ui.monitor_geometry()
        for row_, (phase, slug, clicks, marker, after) in zip(rows, candidate_routes):
            try:
                if proc.poll() is not None:
                    row_.update(status="blocked",reason="Launcher exited in an earlier route: "+f"0x{proc.returncode&0xffffffff:08x}")
                    continue
                if slug in gates:
                    selector, reason = gates[slug]
                    try:
                        if not ui.find(selector, 3).is_enabled(): raise NoControl("Required control disabled")
                    except NoControl:
                        row_.update(status="prerequisite-absent", reason=reason)
                        continue
                if slug=="account-offline-skin":
                    trace=Path(os.environ["LOCALAPPDATA"])/"MeowLauncher.WinUI"/"trace.log"
                    trace_offset=trace.stat().st_size if trace.is_file() else 0
                for click in clicks:
                    if slug=="home-edit":
                        ui.home_edit_action(click,marker,row_,a.out,True)
                    elif click=="FIXTURE":
                        report["local_fixture"]=seed(exe)
                    elif click=="NESTED_FIXTURE":
                        report["nested_fixture"]=seed_nested(exe)
                    elif click=="RESIZE_HOME":
                        row_["native_resize"]=ui.resize_home()
                    else:
                        if click=="FIRST_LIST:ResultsList":
                            ui.online_terminal()
                            try: ui.find("#ResultsList",3)
                            except NoControl as e:
                                raise PrerequisiteAbsent("Public provider ended without a visible project result") from e
                        if click=="FIRST_LIST:VersionList":
                            try: ui.find("#VersionList",35)
                            except NoControl as e:
                                ui.find("读取版本清单失败|重新读取 Mojang 版本清单",3)
                                raise PrerequisiteAbsent("Real Mojang catalogue is unavailable") from e
                        ui.click(click)
                if slug=="home":
                    wait_onboarding()
                    if channel=="beta":
                        expected_version="1.0.0-"+os.environ["CANDIDATE_BETA_BUILD"]
                        ui.find(expected_version,15)
                        prefs=Path(os.environ["LOCALAPPDATA"])/"MeowLauncher.WinUI"/"app.json"
                        if json.loads(prefs.read_text(encoding="utf8")).get("CheckUpdatesOnStartup") is not False:
                            raise Blocked("Public Beta OOBE automatic update setting was not saved off")
                        report["public_beta_version_observed"]=expected_version
                if slug=="account-offline-skin":
                    row_.update(wait_skin_preview(ui,trace,trace_offset))
                if slug=="get-online" and report["network"]!="offline":
                    # Normal visible source control; use the public official
                    # provider rather than assuming the default mirror responds.
                    ui.click("数据源：Modrinth")
                    ui.click("官方")
                if slug=="get-online" or (slug.startswith("online-") and slug not in {"online-project-detail","online-source-menu"}):
                    ui.online_terminal()
                ui.marker(marker,45 if phase.startswith(("oobe","download","online")) else 25)
                if slug in {"fixture-nested-row","fixture-nested-hint"}:
                    ui.assert_absent("CI-Inner|查看实例日志|#DetailLaunch")
                    row_["nested_directory_gate"]={"inner_profile_imported":False,"instance_details_visible":False}
                if slug in {"java-install-system-choice", "java-install-custom-choice"}:
                    row_["java_destination_choice"]={"scope":"system" if slug.endswith("system-choice") else "custom", "download_or_elevation_started":False}
                if channel=="beta" and slug in {"instance-mods","fixture-mods"}:
                    ui.assert_absent("Meow Doctor 诊断当前实例|Meow Doctor|#DoctorButton")
                    row_["public_doctor_gate"]={"entry":"empty instance" if slug=="instance-mods" else "populated fixture instance","doctor_entry_visible":False}
                if channel=="beta" and slug=="public-failed-launch-doctor-absent":
                    from local_fixture import INSTANCE
                    row_["public_doctor_gate"]=ui.public_failed_task_gate(INSTANCE)
                time.sleep(2.0 if slug in {"home-widgets","home-edit","get-download","task-island"} else .8)
                ui.marker(marker)
                popup={"account-menu":"添加离线账户","online-source-menu":"官方"}.get(slug)
                row_.update(ui.capture(a.out / (slug + ".png"),popup), marker=marker, status="captured")
                if slug=="home-edit" and after:
                    ui.home_edit_action("@Button:完成布局编辑","@Button:切换布局编辑",row_,a.out,False)
                    if "interaction_limitation" in row_:
                        row_["status"]="captured-accessibility-only"
                elif after=="RESTORE_HOME":
                    ui.restore_home()
                elif after:
                    ui.click(after)
                    if slug=="java-install-custom-choice":
                        ui.marker("#JavaManageDialog&&@Button:关闭",15)
                        ui.click("@Button:关闭")
                    if slug=="account-offline-skin":
                        ui.marker("皮肤与披风&&MeowGuest")
                if row_.get("skin_preview_mode") in {"error", "static-head-fallback"}:
                    row_.update(status="blocked",reason="Skin page reached; " + row_.get("limitation","3D preview explicitly reports load failure; interactive 3D not verified."))

            except PrerequisiteAbsent as e:
                row_.update(status="prerequisite-absent",reason=str(e))
            except Exception as e:
                row_.update(status="failed", reason=str(e) if isinstance(e, Blocked) else type(e).__name__)
                print("Route failed:",slug,row_.get("reason",""),flush=True)
                if phase!="oobe":
                    try: ui.click("ESC")
                    except Exception: pass
                if phase == "oobe":
                    raise Blocked("Cannot continue past genuine onboarding: " + slug) from e
            finally:
                if slug=="home-widget-resize" and ui.home_original_rect is not None:
                    try: ui.restore_home()
                    except Exception as e:
                        row_.update(status="failed",reason="App window resize restoration failed: "+type(e).__name__)
                write_report(a.out, report)
        if any(r["status"] not in {"captured","prerequisite-absent"} for r in rows if not r.get("review_only_feature")):
            raise Blocked("Some UI routes failed; inspect route status, not just the image count")
        report["status"] = "captured-defined-routes"
    except Exception as e:
        report.update(status="blocked", reason=str(e) if isinstance(e, Blocked) else type(e).__name__)
    finally:
        if proc is not None:
            # Give WER a short chance to report the *test process* if it crashed.
            if proc.poll() is not None:
                time.sleep(3)
            try:
                report["startup_diagnostics"] = snapshot(proc, launched_at, exe, Path(env["COREHOST_TRACEFILE"]))
            except Exception as e:
                report["startup_diagnostics"] = {"unavailable":type(e).__name__}
            failures=report["startup_diagnostics"].get("managed_exception_types",[])
            if failures:
                report.update(status="blocked",reason="App recorded managed exception(s) during UI acceptance")
            elif report["startup_diagnostics"].get("exit_before_cleanup") is not None:
                report.update(status="blocked",reason="Launcher exited before the UI driver cleaned it up")
            print("Startup diagnostics:",json.dumps(report["startup_diagnostics"],ensure_ascii=False),flush=True)
            print("Candidate layout and windows:",json.dumps({k:report.get(k) for k in ("desktop","publish_layout","own_windows_last_observed")}),flush=True)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                report["cleanup"]="launcher termination timed out"
        write_report(a.out, report)
    print("WinUI acceptance:", report["status"], report.get("reason", ""), flush=True)
    return int(report["status"] != "captured-defined-routes")


if __name__ == "__main__":
    sys.exit(main())
