# -*- coding: utf-8 -*-
"""diag_report.py - 一键诊断报告，出问题让用户把这个文件发回来"""
import ctypes, os, sys, time, json, platform, subprocess, hashlib, traceback
from ctypes import wintypes as wt

HERE = __import__("pathlib").Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

OUT = None
LINES = []


def w(s=""):
    LINES.append(str(s))


def sh(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="gbk",
                           errors="replace", timeout=timeout)
        return (r.stdout or "").strip()
    except Exception as e:
        return "命令失败: %r" % (e,)


LEVELS = {0x0000: "Untrusted", 0x1000: "Low", 0x2000: "Medium", 0x2100: "Medium+",
          0x3000: "High", 0x4000: "System"}


def integrity(handle):
    adv = ctypes.WinDLL("advapi32")
    k32 = ctypes.WinDLL("kernel32")
    adv.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
    adv.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]
    tok = wt.HANDLE()
    if not adv.OpenProcessToken(handle, 0x0008, ctypes.byref(tok)):
        return "取不到 (err=%d)" % ctypes.get_last_error()
    try:
        buf = ctypes.create_string_buffer(512)
        need = wt.DWORD()
        if not adv.GetTokenInformation(tok, 25, buf, 512, ctypes.byref(need)):
            return "取不到"
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        cnt = ctypes.cast(sid, ctypes.POINTER(ctypes.c_ubyte))[1]
        rid = ctypes.cast(sid + 8 + 4 * (cnt - 1), ctypes.POINTER(wt.DWORD))[0] & 0xFFFF
        return LEVELS.get(rid, hex(rid))
    finally:
        k32.CloseHandle(tok)


def section(title):
    w()
    w("=" * 62)
    w(" %s" % title)
    w("=" * 62)


def make_report(tag="manual"):
    global LINES
    LINES = []
    t0 = time.time()

    section("基本信息")
    w("时间        : %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    w("触发方式    : %s" % tag)
    w("系统        : %s" % platform.platform())
    w("Python      : %s (%d 位)" % (sys.version.split()[0], ctypes.sizeof(ctypes.c_void_p) * 8))
    w("可执行文件  : %s" % sys.executable)
    w("程序目录    : %s" % HERE.parent)
    def ps(cmd):
        return sh(["powershell", "-NoProfile", "-Command", cmd])

    ram = ps("(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory")
    if ram.isdigit():
        w("内存        : %.1f GB" % (int(ram) / 1073741824))
    else:
        w("内存        : %s" % (ram[:60] or "?"))
    cpu = ps("(Get-CimInstance Win32_Processor | Select-Object -First 1).Name")
    w("CPU         : %s" % (cpu[:60] or "?"))

    section("权限")
    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wt.HANDLE
    w("当前是否管理员 : %s" % bool(ctypes.windll.shell32.IsUserAnAdmin()))
    w("工具完整性     : %s" % integrity(k32.GetCurrentProcess()))
    grp = sh(["whoami", "/groups", "/fo", "csv"])
    w("在管理员组     : %s" % ("是" if "S-1-5-32-544" in grp else "否"))
    w("UAC 相关       : %s" % sh('reg query "HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System" /v EnableLUA'))

    section("游戏进程")
    try:
        import core_mem as K
        pids = K.list_game_pids()
    except Exception:
        pids = []
        w("导入 core_mem 失败:")
        w(traceback.format_exc())
    w("找到的 pid: %s" % (pids or "无"))
    if pids:
        for pid in pids[:3]:
            info = sh('wmic process where processid=%d get ExecutablePath,CreationDate,WorkingSetSize /value' % pid)
            for line in info.splitlines():
                if "=" in line and line.split("=", 1)[1].strip():
                    w("  pid %-6d %s" % (pid, line.strip()))
            h = ctypes.WinDLL("kernel32").OpenProcess(0x1000, False, pid)
            if h:
                w("  pid %-6d 完整性: %s" % (pid, integrity(h)))
                ctypes.WinDLL("kernel32").CloseHandle(h)
            else:
                w("  pid %-6d 完整性: 打不开 (err=%d)" % (pid, ctypes.get_last_error()))

    section("内存访问测试")
    if pids:
        pid = pids[0]
        k32.OpenProcess.restype = wt.HANDLE
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        for mask, name in ((0x1000, "QUERY_LIMITED"), (0x0400, "QUERY_INFORMATION"),
                           (0x0010, "VM_READ"), (0x0008, "VM_WRITE"), (0x1F0FFF, "ALL_ACCESS")):
            h = k32.OpenProcess(mask, False, pid)
            err = ctypes.get_last_error()
            w("  %-18s %s" % (name, "OK" if h else "拒绝 err=%d" % err))
            if h:
                k32.CloseHandle(ctypes.c_void_p(h))
        w()
        w("克隆测试（关键，失败就说明 ACE 在拦）:")
        for i in range(2):
            t = time.time()
            try:
                m = K.snapshot(pid)
                try:
                    w("  第%d次: clone=%s status=0x%X %dms"
                      % (i + 1, bool(getattr(m, "clone", None)),
                         getattr(m, "clone_status", 0), int((time.time() - t) * 1000)))
                    regions = m.regions()
                    w("         可读区域 %d 个" % len(regions))
                    if regions:
                        probe = m.rd(regions[0][0], 16)
                        w("         读首个区域: %s" % ("OK" if probe else "失败"))
                finally:
                    K.close_mem(m)
            except Exception as e:
                w("  第%d次: 异常 %r" % (i + 1, e))
            time.sleep(0.4)
    else:
        w("没有游戏进程，跳过")

    section("静态地址定位")
    try:
        import core_locate
        t = time.time()
        if not pids:
            w("跳过（当前没找到游戏进程）")
            st = None
        else:
            st = core_locate.locate()
        w("locate() -> %s  耗时 %dms" % (hex(st) if st else "失败/跳过", int((time.time() - t) * 1000)))
        import core_server as S
        w("缓存文件   -> %s" % (S.cached_static() or "无"))
    except Exception:
        w("定位过程异常:")
        w(traceback.format_exc())

    section("近期日志")
    import core_mem as K2
    data = K2.DATA_DIR
    for name, keep in (("mem.log", 40), ("app.log", 40), ("errlog.txt", 60), ("setup.log", 20)):
        f = data / name
        w()
        w("---- %s (%s) ----" % (name, "存在" if f.exists() else "不存在"))
        if f.exists():
            try:
                tail = f.read_text(encoding="utf-8", errors="replace").splitlines()[-keep:]
                for line in tail:
                    w("  " + line)
            except Exception as e:
                w("  读取失败 %r" % (e,))

    section("代码指纹")
    for f in sorted((HERE).glob("*.py")):
        w("  %-18s %s" % (f.name, hashlib.sha256(f.read_bytes()).hexdigest()[:16]))

    w()
    w("报告生成耗时 %.1f 秒" % (time.time() - t0))

    data = K2.DATA_DIR if "K2" in dir() else HERE.parent / "data"
    data.mkdir(parents=True, exist_ok=True)
    path = data / ("diag_%s_%s.txt" % (tag, time.strftime("%Y%m%d_%H%M%S")))
    path.write_text("\n".join(LINES), encoding="utf-8")
    return path


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    p = make_report("manual")
    print("诊断报告已生成：")
    print(p)
    try:
        subprocess.Popen(["explorer", "/select,", str(p)])
    except Exception:
        pass
