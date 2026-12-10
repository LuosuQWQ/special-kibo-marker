# -*- coding: utf-8 -*-
"""app_gui.py -- 独立窗口版（pywebview + WebView2，支持置顶 / 缩放 / 透明）"""
import sys, os
os.environ.setdefault("PYTHONNET_RUNTIME", "netfx")
os.environ.setdefault("PYTHONNET_PYDLL", sys.base_prefix + r"\python314.dll")
import threading, time, ctypes, pathlib as _pl
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ctypes import wintypes as wt

import core_server as S
import webview

TITLE = "特殊奇波标记"

_user32 = ctypes.WinDLL("user32", use_last_error=True)
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x2
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE = 0x0002, 0x0001, 0x0010

# 关键：64 位下必须声明 argtypes，否则 HWND_TOPMOST(-1) 会被截断
_user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_uint]
_user32.SetWindowPos.restype = wt.BOOL
_user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
_user32.GetWindowLongW.restype = ctypes.c_long
_user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
_user32.SetWindowLongW.restype = ctypes.c_long
_user32.SetLayeredWindowAttributes.argtypes = [wt.HWND, wt.DWORD, wt.BYTE, wt.DWORD]
_user32.SetLayeredWindowAttributes.restype = wt.BOOL


def find_hwnd(timeout=12.0):
    """按本进程 + WindowsForms 窗口类找主窗口句柄"""
    target = os.getpid()
    deadline = time.time() + timeout
    while time.time() < deadline:
        hits = []

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def _cb(h, l):
            pid = wt.DWORD()
            _user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value == target and _user32.IsWindowVisible(h):
                cls = ctypes.create_unicode_buffer(256)
                _user32.GetClassNameW(h, cls, 256)
                if cls.value.startswith("WindowsForms"):
                    hits.append(h)
            return True

        _user32.EnumWindows(_cb, 0)
        if hits:
            return hits[0]
        time.sleep(0.25)
    return 0


def set_opacity(hwnd, alpha):
    st = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, st | WS_EX_LAYERED)
    _user32.SetLayeredWindowAttributes(hwnd, 0, max(40, min(255, int(alpha * 255))), LWA_ALPHA)


WM_SETICON = 0x0080
ICON_SMALL, ICON_BIG = 0, 1
IMAGE_ICON = 1
LR_LOADFROMFILE, LR_DEFAULTSIZE = 0x0010, 0x0040


def set_window_icon(hwnd, ico_path):
    """把窗口/任务栏图标换成自定义 ico"""
    try:
        _user32.LoadImageW.restype = wt.HANDLE
        for idx, size in ((ICON_BIG, 32), (ICON_SMALL, 16)):
            h = _user32.LoadImageW(None, str(ico_path), IMAGE_ICON, size, size, LR_LOADFROMFILE)
            if h:
                _user32.SendMessageW(hwnd, WM_SETICON, idx, h)
        return True
    except Exception:
        return False


def set_on_top(hwnd, on):
    ins = ctypes.c_void_p(-1 if on else -2)
    return _user32.SetWindowPos(hwnd, ins, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


class Api:
    def __init__(self):
        self.hwnd = 0
        self.on_top = False

    def _h(self):
        if not self.hwnd:
            self.hwnd = find_hwnd(3)
        return self.hwnd

    def set_opacity(self, v):
        h = self._h()
        if h:
            try:
                set_opacity(h, float(v))
                return True
            except Exception:
                return False
        return False

    def keep_top(self):
        """后台线程：持续维持置顶（WinForms 会重置 Z 序）"""
        import time as _t
        while True:
            try:
                if self.on_top:
                    h = self._h()
                    if h:
                        set_on_top(h, True)
                _t.sleep(0.8)
            except Exception:
                _t.sleep(1)

    def toggle_top(self, on=None):
        h = self._h()
        self.on_top = (not self.on_top) if on is None else bool(on)
        if h:
            try:
                ok = set_on_top(h, self.on_top)
                ex = _user32.GetWindowLongW(h, GWL_EXSTYLE)
                with open(str(S.D("gui.log")), "a", encoding="utf-8") as f:
                    f.write("toggle_top on=%s hwnd=0x%X ret=%s exstyle=0x%X topmost_bit=%s\n"
                            % (self.on_top, h, ok, ex & 0xFFFFFFFF, bool(ex & 0x8)))
            except Exception as e:
                with open(str(S.D("gui.log")), "a", encoding="utf-8") as f:
                    f.write("toggle_top err %r\n" % e)
        return self.on_top

    def show_normal(self):
        h = self._h()
        if h:
            _user32.ShowWindow(h, 9)
            _user32.SetForegroundWindow(h)
            return True
        return False

    def elevate(self):
        try:
            import subprocess
            params = subprocess.list2cmdline(sys.argv)
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
            if rc > 32 and rc != 1223:
                os._exit(0)
            ctypes.windll.user32.MessageBoxW(None, "需要管理员权限，请在 UAC 弹窗点「是」。", "蓝色星原 奇波地图", 0x30)
        except Exception:
            pass
        return False

    def quit_app(self):
        os._exit(0)


def main():
    port = 8770
    from http.server import ThreadingHTTPServer
    S.load_areas(); S.load_totals(); S.load_mapdata(); S.load_landmarks(); S.load_blocks()
    threading.Thread(target=lambda: ThreadingHTTPServer(("127.0.0.1", port), S.H).serve_forever(),
                     daemon=True).start()
    time.sleep(1.0)
    api = Api()
    S.WIN_HOOK = api
    threading.Thread(target=api.keep_top, daemon=True).start()
    window = webview.create_window(TITLE, "http://127.0.0.1:%d/" % port,
                          width=1420, height=900, min_size=(900, 600),
                          resizable=True, js_api=api)

    SW_RESTORE = 9

    def nudge():
        """确保窗口正常显示（快捷方式可能以最小化启动），并触发一次重排"""
        import time as _t
        _t.sleep(1.2)
        h = find_hwnd(15)
        if h:
            try:
                _user32.ShowWindow(h, SW_RESTORE)
                _user32.SetForegroundWindow(h)
                set_window_icon(h, _pl.Path(__file__).with_name("app.ico"))
            except Exception:
                pass
        _t.sleep(1.2)
        try:
            window.resize(1421, 901)
            _t.sleep(0.3)
            window.resize(1420, 900)
        except Exception:
            pass

    import threading as _th
    _th.Thread(target=nudge, daemon=True).start()
    webview.start(debug=False)


if __name__ == "__main__":
    main()
