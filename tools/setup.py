# -*- coding: utf-8 -*-
"""setup.py - 自动检测 + 自动安装 + 自动启动"""
import os, sys, subprocess, struct, pathlib, time, json

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = pathlib.Path(__file__).resolve().parent.parent   # kibo_app
LOG = HERE / "data" / "setup.log"
OK, WARN, BAD = "[ OK ]", "[WARN]", "[FAIL]"
lines = []


def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def ensure_admin():
    """ACE 只允许管理员读进程内存；安装/启动前先提权"""
    if is_admin():
        say(OK, "管理员权限已启用")
        return True
    try:
        import ctypes
        script = str(pathlib.Path(__file__).resolve())
        params = subprocess.list2cmdline([script])
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params,
                                                 str(HERE), 1)
        if rc > 32:
            return False
        ctypes.windll.user32.MessageBoxW(
            None, "读取游戏内存需要管理员权限。\n请在 UAC 弹窗中选 是，或右键以管理员身份运行。",
            "蓝色星原 奇波地图", 0x10)
    except Exception as e:
        say(WARN, "提权失败: %r" % (e,))
    return False


def say(tag, msg):
    line = "%s %s" % (tag, msg)
    print(line, flush=True)
    lines.append(line)


def flush_log():
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        LOG.write_text("\n".join(lines), encoding="utf-8")
    except Exception:
        pass


def py_info():
    return dict(ver="%d.%d.%d" % sys.version_info[:3],
                bits=struct.calcsize("P") * 8,
                exe=sys.executable,
                pip_ok=_pip_ok())


def _pip_ok():
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "--version"],
                           capture_output=True, timeout=30)
        return r.returncode == 0
    except Exception:
        return False


def check_python():
    info = py_info()
    okver = sys.version_info >= (3, 10)
    okbits = info["bits"] == 64
    say(OK if okver else BAD, "Python %s (%d 位)" % (info["ver"], info["bits"]))
    if not okver:
        say(BAD, "版本过低，需要 3.10 以上： https://www.python.org/downloads/")
    if not okbits:
        say(BAD, "当前是 32 位 Python，无法读取 64 位游戏进程，请装 64 位版本")
    return okver and okbits


def have(mod):
    try:
        __import__(mod)
        return True
    except Exception:
        return False


def pip_install(pkg, mirrors=("", "https://pypi.tuna.tsinghua.edu.cn/simple")):
    for i, m in enumerate(mirrors):
        cmd = [sys.executable, "-m", "pip", "install", "--upgrade", pkg]
        if m:
            cmd += ["-i", m]
        label = "默认源" if not m else ("镜像 " + m.split("/")[2])
        say("-------", "pip install %s（%s）…" % (pkg, label))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            if r.returncode == 0:
                return True
            tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] 
            say(WARN, "失败: %s" % (tail[0] if tail else "未知错误"))
        except Exception as e:
            say(WARN, "失败: %r" % (e,))
    return False


def check_webview2():
    """WebView2 运行时检测（注册表）"""
    import winreg
    keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
    ]
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as k:
                v, _ = winreg.QueryValueEx(k, "pv")
                if v and v != "0.0.0.0":
                    say(OK, "WebView2 运行时 %s" % v)
                    return True
        except Exception:
            continue
    say(WARN, "没检测到 WebView2 运行时（Win11 一般自带；缺了窗口打不开）")
    say(WARN, "下载: https://developer.microsoft.com/microsoft-edge/webview2/")
    return False


def check_deps():
    ok = True
    if have("webview"):
        say(OK, "pywebview 已安装")
    else:
        say(WARN, "pywebview 缺失，开始自动安装")
        ok = pip_install("pywebview")
        if ok and have("webview"):
            say(OK, "pywebview 安装完成")
        else:
            say(BAD, "pywebview 装不上，窗口模式不可用（可用 tools 里的浏览器模式）")
    return ok


def make_shortcut():
    r = subprocess.run([sys.executable, str(HERE / "tools" / "make_shortcut.py")],
                       capture_output=True, text=True, cwd=str(HERE))
    if r.returncode == 0:
        say(OK, "快捷方式已生成")
        return True
    say(WARN, "快捷方式生成失败: %s" % (r.stderr or r.stdout)[:200])
    return False


def clear_cache():
    n = 0
    for name in ("azur_static_cache.json", "gui.log", "exe.log"):
        p = HERE / "data" / name
        if p.exists():
            try:
                p.unlink()
                n += 1
            except Exception:
                pass
    say(OK, "已清理 %d 个旧缓存文件" % n)


def find_game():
    try:
        import ctypes
        from ctypes import wintypes as wt
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wt.HANDLE
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR,
                                                   ctypes.POINTER(wt.DWORD)]
        arr = (ctypes.c_ulong * 8192)()
        need = ctypes.c_ulong()
        psapi = ctypes.WinDLL("psapi")
        if psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(need)):
            for i in range(need.value // 4):
                pid = int(arr[i])
                if pid <= 4:
                    continue
                h = k32.OpenProcess(0x1000, False, pid)
                if not h:
                    continue
                try:
                    buf = ctypes.create_unicode_buffer(1024)
                    n = wt.DWORD(1024)
                    if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                        p = pathlib.Path(buf.value)
                        if p.name.lower() == "azurpromilia.exe" and p.exists():
                            say(OK, "游戏正在运行: %s" % p)
                            return p.parent
                finally:
                    k32.CloseHandle(h)
    except Exception:
        pass
    try:
        r = subprocess.run(["wmic", "process", "where", "name='AzurPromilia.exe'",
                            "get", "ExecutablePath", "/value"],
                           capture_output=True, text=True, encoding="gbk", errors="replace", timeout=30)
        for line in r.stdout.splitlines():
            if "ExecutablePath=" in line:
                p = line.split("=", 1)[1].strip()
                if p:
                    say(OK, "游戏正在运行: %s" % p)
                    return pathlib.Path(p).parent
    except Exception:
        pass
    for c in (r"E:\Program Files\AzurPromilia\AzurPromilia_Game",
              r"D:\Program Files\AzurPromilia\AzurPromilia_Game",
              r"C:\Program Files\AzurPromilia\AzurPromilia_Game"):
        if pathlib.Path(c).exists():
            say(OK, "游戏目录: %s" % c)
            return pathlib.Path(c)
    say(WARN, "没找到游戏（不影响安装，运行时会自动再找）")
    return None


def self_test():
    """拉一遍服务端逻辑，确认能起服务"""
    try:
        sys.path.insert(0, str(HERE / "program"))
        os.chdir(str(HERE))
        import core_server as S
        S.load_areas(); S.load_totals(); S.load_mapdata()
        say(OK, "数据加载正常（区域 %d 个）" % (len(S.AREAS.get("100", [])) + len(S.AREAS.get("101", []))))
        return True
    except Exception as e:
        say(BAD, "数据加载失败: %r" % (e,))
        return False


def launch():
    pyw = pathlib.Path(sys.executable).with_name("pythonw.exe")
    exe = pyw if pyw.exists() else pathlib.Path(sys.executable)
    # 内置运行时用 app_exe（会自动选窗口方式）；系统 Python 用 app_gui（pywebview 原生窗口）
    entry = HERE / "program" / ("app_exe.py" if (HERE / "runtime" / "python.exe").exists() and
                                str(sys.executable).lower().find("runtime") >= 0 else "app_gui.py")
    try:
        subprocess.Popen([str(exe), str(entry)],
                         cwd=str(HERE), creationflags=0x00000008)
        say(OK, "已启动 %s" % entry)
        return True
    except Exception as e:
        say(BAD, "启动失败: %r" % (e,))
        return False


def main():
    if not ensure_admin():
        return
    os.system("")   # 开启 ANSI
    print("=" * 46)
    print("  特殊奇波标记 (SKM) · 自动检测 / 安装")
    print("=" * 46)
    print()
    import sys as _s
    bundled = (_s.executable.replace("\\", "/").lower().find("/runtime/") >= 0)
    if bundled:
        say(OK, "使用内置运行时 %s" % _s.version.split()[0])
        ok = (struct.calcsize("P") * 8 == 64)
        say(OK if ok else BAD, "64 位" if ok else "运行时是 32 位，无法读取游戏")
        deps_ok = True
    else:
        ok = check_python()
        check_webview2()
        deps_ok = check_deps()
    find_game()
    if not self_test():
        ok = False
    make_shortcut()
    clear_cache()
    print()
    if ok and deps_ok:
        print("=" * 46)
        print("  安装完成，正在启动…")
        print("=" * 46)
        flush_log()
        time.sleep(1)
        launch()
        time.sleep(2)
    else:
        print("=" * 46)
        print("  有问题没解决，请看上面的 [FAIL] 提示")
        print("  日志: %s" % LOG)
        print("=" * 46)
        flush_log()
        input("按回车关闭…")
    flush_log()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        flush_log()
        input("出错，按回车关闭…")
