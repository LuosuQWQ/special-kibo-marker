# -*- coding: utf-8 -*-
"""diag_elev.py - 权限/完整性诊断：判断到底是不是需要提权"""
import ctypes, os, sys, subprocess
from ctypes import wintypes as wt

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import core_mem as K

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32")
k32.GetCurrentProcess.restype = wt.HANDLE
k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.CloseHandle.argtypes = [ctypes.c_void_p]
adv.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
adv.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]

LEVELS = {0x0000: "Untrusted", 0x1000: "Low", 0x2000: "Medium", 0x2100: "Medium+",
          0x3000: "High", 0x4000: "System", 0x5000: "Protected"}


def integrity_of_handle(h):
    tok = wt.HANDLE()
    if not adv.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):
        return None
    try:
        buf = ctypes.create_string_buffer(512)
        need = wt.DWORD()
        if not adv.GetTokenInformation(tok, 25, buf, 512, ctypes.byref(need)):
            return None
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        if not sid:
            return None
        cnt = ctypes.cast(sid, ctypes.POINTER(ctypes.c_ubyte))[1]
        rid = ctypes.cast(sid + 8 + 4 * (cnt - 1), ctypes.POINTER(wt.DWORD))[0] & 0xFFFFFFFF
        return rid
    finally:
        k32.CloseHandle(tok)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def has_admin_group():
    """当前账户是否属于管理员组（即使没提权）"""
    try:
        out = subprocess.run(["whoami", "/groups"], capture_output=True, text=True,
                             encoding="gbk", errors="replace").stdout
        return "S-1-5-32-544" in out
    except Exception:
        return None


def access_test(pid, mask, name):
    h = k32.OpenProcess(mask, False, pid)
    err = ctypes.get_last_error()
    if h:
        k32.CloseHandle(ctypes.c_void_p(h))
        return "OK"
    return "拒绝 (err=%d)" % err


def main():
    print("=" * 56)
    print(" 权限诊断")
    print("=" * 56)

    my_level = integrity_of_handle(k32.GetCurrentProcess())
    print("工具进程完整性 : %s" % LEVELS.get(my_level & 0xFFFF, hex(my_level or 0)))
    print("是否已提权     : %s" % ("是（管理员令牌）" if is_admin() else "否（标准令牌）"))
    print("账户在管理员组 : %s" % ("是" if has_admin_group() else "否（提权也没用，需要换账户/输入管理员密码）"))
    print("Python 位数    : %d" % (ctypes.sizeof(ctypes.c_void_p) * 8))

    pids = K.list_game_pids()
    print("\n找到游戏进程   : %s" % (pids or "无"))
    if not pids:
        print("  → 游戏没开，或权限不足看不到进程")
        return

    pid = pids[0]
    lvl = integrity_of_handle(k32.OpenProcess(0x1000, False, pid))
    print("游戏进程完整性 : %s" % LEVELS.get((lvl or 0) & 0xFFFF, hex(lvl or 0)))
    if my_level and lvl and my_level < lvl:
        print("  ⚠ 工具完整性 < 游戏完整性 → 必须提权才能读")

    print("\n访问权限测试：")
    for mask, name in ((0x1000, "QUERY_LIMITED_INFORMATION"),
                       (0x0400, "PROCESS_QUERY_INFORMATION"),
                       (0x0010, "VM_READ"),
                       (0x1F0FFF, "ALL_ACCESS")):
        print("  %-26s %s" % (name, access_test(pid, mask, name)))

    print("\n克隆测试（真正决定能不能读）：")
    try:
        m = K.snapshot(pid)
        try:
            ok = bool(getattr(m, "clone", None))
            print("  NtCreateProcessEx : %s" % ("成功" if ok else "失败"))
            if ok:
                print("  读测试 0x10000    : %s" % ("成功" if m.rd(0x10000, 4) else "失败"))
        finally:
            K.close_mem(m)
    except Exception as e:
        print("  异常: %r" % (e,))

    print("\n结论：")
    if my_level and lvl and my_level >= lvl:
        print("  完整性级别够，不需要提权；如果仍读不到，是 ACE 拦截（重启游戏）")
    else:
        print("  需要以管理员身份运行本工具")


if __name__ == "__main__":
    main()
