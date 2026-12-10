# -*- coding: utf-8 -*-
"""app_exe.py - 便携模式入口：起服务 + 打开应用窗口（不依赖 pywebview）"""
import sys, os, socket, threading, time, ctypes, subprocess, pathlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ctypes import wintypes as wt

import core_server as S

TITLE = "特殊奇波标记"
PORT = int(os.environ.get("KIBO_PORT", "8770"))


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    """用 UAC 提权重启自己。返回 True=已拉起提权实例(本进程应退出)"""
    try:
        params = subprocess.list2cmdline(sys.argv[1:] if getattr(sys, 'frozen', False) else sys.argv)
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params,
            os.path.dirname(os.path.abspath(__file__)), 1)
        log("ShellExecuteW runas rc=%s" % rc)
        if rc == 1223 or rc == 5:
            ctypes.windll.user32.MessageBoxW(
                None,
                "读取游戏内存需要管理员权限。\n\n"
                "请重新双击图标，并在 UAC 弹窗里点「是」。\n"
                "标准账户需要输入管理员密码，\n"
                "或右键快捷方式 → 以管理员身份运行。",
                "蓝色星原 奇波地图", 0x30)
            return False
        if rc > 32:
            log("elevated instance launched")
            return True
        ctypes.windll.user32.MessageBoxW(
            None, "无法提权重启（错误码 %s）。\n请右键快捷方式 → 以管理员身份运行。" % rc,
            "蓝色星原 奇波地图", 0x10)
    except Exception as e:
        log("elevate failed: %r" % (e,))
    return False


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def ensure_admin():
    """ACE 只允许管理员句柄克隆进程；不是管理员就自我提权重启"""
    if is_admin():
        return True
    try:
        params = subprocess.list2cmdline(sys.argv[1:] if getattr(sys, 'frozen', False) else sys.argv)
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params,
            os.path.dirname(os.path.abspath(__file__)), 1)
        if rc > 32:
            return False
        ctypes.windll.user32.MessageBoxW(
            None, "读取游戏内存需要管理员权限。\n请在 UAC 弹窗中选 是，或右键以管理员身份运行。",
            "蓝色星原 奇波地图", 0x10)
    except Exception as e:
        log("elevate failed: %r" % (e,))
    return False

u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, ctypes.c_uint]
u32.SetWindowPos.restype = wt.BOOL
u32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
u32.GetWindowLongW.restype = ctypes.c_long
u32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
u32.SetWindowLongW.restype = ctypes.c_long
u32.SetLayeredWindowAttributes.argtypes = [wt.HWND, wt.DWORD, wt.BYTE, wt.DWORD]
u32.SetLayeredWindowAttributes.restype = wt.BOOL

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE = 0x0002, 0x0001, 0x0010


def log(msg):
    try:
        d = S.DATA_DIR
        d.mkdir(parents=True, exist_ok=True)
        with open(str(d / "app.log"), "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


def port_in_use(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


def pick_port(start=PORT):
    for p in range(start, start + 30):
        if not port_in_use(p):
            return p
    return start


def find_window():
    """找标题匹配的浏览器应用窗口"""
    hits = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _cb(h, l):
        n = u32.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 2)
            u32.GetWindowTextW(h, b, n + 2)
            if b.value == TITLE and u32.IsWindowVisible(h):
                cls = ctypes.create_unicode_buffer(256)
                u32.GetClassNameW(h, cls, 256)
                if cls.value.startswith("Chrome_WidgetWin"):
                    hits.append(h)
        return True

    u32.EnumWindows(_cb, 0)
    return hits[0] if hits else 0


class WinApi:
    def __init__(self):
        self.hwnd = 0
        self.on_top = False

    def _h(self):
        if not self.hwnd or not u32.IsWindow(self.hwnd):
            self.hwnd = find_window()
        return self.hwnd

    def toggle_top(self, on=None):
        self.on_top = (not self.on_top) if on is None else bool(on)
        h = self._h()
        if h:
            r = u32.SetWindowPos(h, ctypes.c_void_p(-1 if self.on_top else -2), 0, 0, 0, 0,
                                 SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            log("top %s -> hwnd=%s ret=%s" % (self.on_top, h, r))
        return self.on_top

    def set_opacity(self, v):
        h = self._h()
        if not h:
            return False
        st = u32.GetWindowLongW(h, GWL_EXSTYLE)
        u32.SetWindowLongW(h, GWL_EXSTYLE, st | WS_EX_LAYERED)
        ok = u32.SetLayeredWindowAttributes(h, 0, max(40, min(255, int(float(v) * 255))), 2)
        log("alpha %.2f -> hwnd=%s ok=%s" % (float(v), h, ok))
        return bool(ok)

    def elevate(self):
        if relaunch_as_admin():
            os._exit(0)
        return False

    def shutdown(self):
        """收到退出请求：先关掉我们开的窗口，再退出进程"""
        h = self._h()
        if h:
            u32.PostMessageW(h, 0x0010, 0, 0)   # WM_CLOSE
        log("shutdown requested hwnd=%s" % h)

    def show_normal(self):
        h = self._h()
        if h:
            u32.ShowWindow(h, 9)
            u32.SetForegroundWindow(h)
            return True
        return False

    def keep_top(self):
        while True:
            try:
                if self.on_top:
                    h = self._h()
                    if h:
                        u32.SetWindowPos(h, ctypes.c_void_p(-1), 0, 0, 0, 0,
                                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                time.sleep(0.8)
            except Exception:
                time.sleep(1)


def find_browser():
    """优先 Chrome（Edge 的 app 模式在某些机器上会白屏），其次 Edge，再次系统默认"""
    local = os.environ.get("LOCALAPPDATA", "")
    pf, pf86 = os.environ.get("PROGRAMFILES", r"C:\Program Files"), os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    cands = [
        os.path.join(pf, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(local, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(local, r"Microsoft\Edge\Application\msedge.exe"),
    ]
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def wait_server(url, timeout=25):
    """等服务真正可访问再开窗口，否则会加载成错误页"""
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            opener.open(url, timeout=1.5).read(16)
            log("server ready in %.1fs" % (time.time() - t0))
            return True
        except Exception:
            time.sleep(0.3)
    log("server NOT ready after %ss" % timeout)
    return False


def close_bad_window():
    """关掉加载失败（标题是 URL）的窗口"""
    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _cb(h, l):
        cls = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(h, cls, 256)
        if cls.value.startswith("Chrome_WidgetWin"):
            n = u32.GetWindowTextLengthW(h)
            b = ctypes.create_unicode_buffer(n + 2)
            u32.GetWindowTextW(h, b, n + 2)
            if b.value.startswith("127.0.0.1"):
                u32.PostMessageW(h, 0x0010, 0, 0)   # WM_CLOSE
        return True
    u32.EnumWindows(_cb, 0)


def open_app_window(url):
    br = find_browser()
    log("browser=%r" % br)
    if not br:
        try:
            import webbrowser
            webbrowser.open(url)
            log("fallback default browser")
            return False
        except Exception as e:
            log("fallback failed %r" % (e,))
            return False

    for attempt in range(1, 4):
        prof = S.DATA_DIR / ("browser" if attempt == 1 else "browser%d" % attempt)
        args = [br, "--app=" + url, "--user-data-dir=" + str(prof),
                "--window-size=1420,920", "--window-position=120,80",
                "--no-first-run", "--no-default-browser-check",
                "--disable-sync", "--disable-background-networking"]
        try:
            pr = subprocess.Popen(args, creationflags=0x00000008)
            log("attempt %d spawned pid=%s prof=%s" % (attempt, pr.pid, prof.name))
        except Exception as e:
            log("attempt %d spawn failed %r" % (attempt, e))
            continue
        for _ in range(16):
            if find_window():
                log("attempt %d OK" % attempt)
                return True
            time.sleep(0.5)
        log("attempt %d timeout, closing bad windows" % attempt)
        close_bad_window()
        time.sleep(1.5)

    try:
        import webbrowser
        webbrowser.open(url)
        log("all attempts failed -> default browser")
    except Exception:
        pass
    return False


def try_pywebview(url):
    """有 pywebview 就用原生窗口（需要 .NET / pythonnet），否则返回 False"""
    try:
        import webview
    except Exception as e:
        log("pywebview unavailable: %r" % (e,))
        return False
    try:
        import threading as _th
        win = webview.create_window(TITLE, url, width=1420, height=900,
                                    min_size=(900, 600), resizable=True)
        api = WinApi()
        win.js_api = api
        S.WIN_HOOK = api
        _th.Thread(target=api.keep_top, daemon=True).start()
        webview.start(debug=False)
        return True
    except Exception as e:
        log("pywebview failed: %r" % (e,))
        return False


def watch_life():
    """窗口关了 -> 退出。
    心跳只用于"没有自己窗口"的兜底模式（默认浏览器标签），
    因为 Chrome 会把后台窗口的定时器限流到 ~1 次/分钟，
    按 45 秒判死会把正在挂机看图的用户误杀。
    """
    miss = 0
    started = False
    have_window = False
    while True:
        time.sleep(2)
        try:
            if find_window():
                started = True
                have_window = True
                miss = 0
            elif started:
                miss += 1
                if miss >= 2:
                    log("window closed -> exit")
                    os._exit(0)
            if not have_window:
                ping = S.STATE.get("ping")
                if ping and time.time() - ping > 180:
                    log("no heartbeat 180s -> exit (tab fallback)")
                    os._exit(0)
        except Exception:
            pass


def main():
    log("start pid=%s admin=%s" % (os.getpid(), is_admin()))
    port = pick_port(PORT)
    if port != PORT:
        log("port %s busy -> using %s" % (PORT, port))
    S.load_areas(); S.load_totals(); S.load_mapdata(); S.load_landmarks(); S.load_blocks()
    srv = S.ExclusiveHTTPServer(("127.0.0.1", port), S.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = WinApi()
    S.WIN_HOOK = api
    threading.Thread(target=api.keep_top, daemon=True).start()

    url = "http://127.0.0.1:%d/" % port
    wait_server(url)
    if os.environ.get("KIBO_NO_BROWSER") == "1":
        log("KIBO_NO_BROWSER=1, window skipped (debug)")
    elif try_pywebview(url):
        log("pywebview window closed -> exit")
        os._exit(0)
    else:
        open_app_window(url)

    threading.Thread(target=watch_life, daemon=True).start()
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
