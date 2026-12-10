# -*- coding: utf-8 -*-
"""core_locate.py -- 从 GameAssembly 代码段定位 AzurWorld.static_fields"""
import ctypes, struct, sys, time, json, pathlib
import core_mem as K
from core_mem import D

PAT = __import__("re").compile(rb"\x48\x8B\x05(.{4})\x48\x8B\x80\xB8\x00\x00\x00", __import__("re").S)


def _game_dir():
    """从运行中的游戏进程推出安装目录（QueryFullProcessImageName 优先，wmic 兜底）"""
    import ctypes
    from ctypes import wintypes as wt
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wt.HANDLE
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR,
                                                   ctypes.POINTER(wt.DWORD)]
        for pid in K.list_game_pids():
            h = k32.OpenProcess(0x1000, False, pid)
            if not h:
                continue
            try:
                buf = ctypes.create_unicode_buffer(1024)
                n = wt.DWORD(1024)
                if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                    p = pathlib.Path(buf.value)
                    if p.exists():
                        return p.parent
            finally:
                k32.CloseHandle(h)
    except Exception:
        pass
    import subprocess
    try:
        out = subprocess.run(["wmic", "process", "where", "name='AzurPromilia.exe'", "get", "ExecutablePath", "/value"],
                             capture_output=True, text=True, encoding="gbk", errors="replace").stdout
        for line in out.splitlines():
            if "ExecutablePath=" in line:
                p = pathlib.Path(line.split("=", 1)[1].strip())
                if p.exists():
                    return p.parent
    except Exception:
        pass
    for cand in (r"E:\Program Files\AzurPromilia\AzurPromilia_Game",
                 r"D:\Program Files\AzurPromilia\AzurPromilia_Game",
                 r"C:\Program Files\AzurPromilia\AzurPromilia_Game"):
        if pathlib.Path(cand).exists():
            return pathlib.Path(cand)
    return None


def locate(verbose=False):
    """返回 static_fields 地址（找不到返回 None）"""
    gd = _game_dir()
    if not gd:
        return None
    asm = gd / "GameAssembly.dll"
    if not asm.exists():
        return None
    disk = asm.read_bytes()[:0x200]
    m = K.snapshot()
    try:
        base = None
        for b, s in m.regions():
            d = m.rd(b, 0x200)
            if d and d[:0x100] == disk[:0x100]:
                base = b
                break
        if not base:
            return None
        text = m.rd(base + 0x1000, 24 << 20)
        if not text:
            return None
        for mt in PAT.finditer(text):
            rip = 0x1000 + mt.start() + 7
            disp = struct.unpack("<i", mt.group(1))[0]
            slot = base + rip + disp
            cls = m.u64(slot)
            if not (0x10000 < cls < 0x7FFFFFFFFFFF):
                continue
            st = m.u64(cls + 0xB8)
            if not (0x10000 < st < 0x7FFFFFFFFFFF):
                continue
            wmm = m.u64(st + 0xA0)
            if wmm and m.typename(wmm) == "WorldMapMgr":
                try:
                    D("azur_static_cache.json").write_text(
                        json.dumps({"pid": m.pid, "static": st, "cls": cls, "ts": time.time()}), encoding="utf-8")
                except Exception:
                    pass
                return st
        return None
    finally:
        K.close_mem(m)


if __name__ == "__main__":
    print(hex(locate() or 0))
