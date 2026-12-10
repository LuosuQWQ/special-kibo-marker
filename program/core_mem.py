# -*- coding: utf-8 -*-
"""kibo_special.py -- 《蓝色星原》特殊奇波扫描器（独立工具，自动定位静态地址）

用法:
  python tools/kibo_special.py            # 单次扫描
  python tools/kibo_special.py --watch    # 持续监控，变化时提醒
  python tools/kibo_special.py --json out.json
  python tools/kibo_special.py --radius 120 --interval 10
"""
import ctypes, struct, subprocess, sys, json, time, math, argparse, pathlib
import sys as _sys, pathlib as _pl
_FROZEN = getattr(_sys, "frozen", False)
_HERE = _pl.Path(__file__).resolve().parent
_BASE = _pl.Path(getattr(_sys, "_MEIPASS", _HERE if (_HERE / "assets").exists() else _HERE.parent))
ASSET_DIR = _BASE / "assets"
DATA_DIR = _pl.Path(_sys.executable).resolve().parent / "kibo_data" if _FROZEN else _BASE / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def A(name):
    return ASSET_DIR / name


def T(name):
    return ASSET_DIR / "tables" / name


def D(name):
    return DATA_DIR / name


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
from ctypes import wintypes as wt

SPT = {0: "\u666e\u901a", 1: "\u5f02\u8272", 2: "\u95ea\u5149", 3: "\u95ea\u5149\u5f02\u8272",
       4: "\u661f\u5f69", 5: "\u95ea\u5149\u661f\u5f69"}
SCENE = {100: "\u5c71\u8c37", 101: "\u57ce\u90a6"}






def enable_debug_privilege():
    """启用 SeDebugPrivilege（否则看不到受保护的游戏进程）"""
    import ctypes
    from ctypes import wintypes as wt

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wt.DWORD), ("HighPart", ctypes.c_long)]

    class LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wt.DWORD)]

    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wt.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]

    adv = ctypes.WinDLL("advapi32")
    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wt.HANDLE
    tok = wt.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(tok)):
        return False
    try:
        luid = LUID()
        if not adv.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = 0x00000002  # SE_PRIVILEGE_ENABLED
        if not adv.AdjustTokenPrivileges(tok, False, ctypes.byref(tp), 0, None, None):
            return False
        return ctypes.get_last_error() == 0
    finally:
        k32.CloseHandle(tok)


try:
    enable_debug_privilege()
except Exception:
    pass




def list_game_pids_by_window():
    """窗口反查游戏 pid（当进程枚举被安全软件限制时使用）"""
    import ctypes
    from ctypes import wintypes as wt
    u = ctypes.WinDLL("user32")
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    hits = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _cb(h, l):
        cls = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, cls, 256)
        c = cls.value
        if c.startswith("UnityWndClass") or "AzurPromilia" in c:
            pid = wt.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value and pid.value not in hits:
                hits.append(pid.value)
        return True

    u.EnumWindows(_cb, 0)
    if not hits:
        return []
    # 用镜像名过滤（就算枚举受限，QueryFullProcessImageName 通常仍可用）
    out = []
    for pid in hits:
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            continue
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wt.DWORD(1024)
            if k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size)):
                if buf.value.lower().endswith("azurpromilia.exe"):
                    out.append(pid)
            else:
                out.append(pid)   # 名字查不到也先用
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    if not out:
        out = list_game_pids_by_window()
    return out


def list_game_pids():
    """用 psapi 枚举进程，找 AzurPromilia.exe（不依赖 tasklist）"""
    import ctypes
    psapi = ctypes.WinDLL("psapi")
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    arr = (ctypes.c_ulong * 8192)()
    need = ctypes.c_ulong()
    if not psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(need)):
        return []
    n = need.value // 4
    out = []
    for i in range(n):
        pid = int(arr[i])
        if pid <= 4:
            continue
        h = k32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
        if not h:
            continue
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(1024)
            if k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size)):
                if buf.value.lower().endswith("azurpromilia.exe"):
                    out.append(pid)
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    if not out:
        out = list_game_pids_by_window()
    return out


def memlog(msg):
    """把每次克隆结果记到 data/mem.log（用于排查"跑着跑着就读不到"）"""
    try:
        f = DATA_DIR / "mem.log"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if f.exists() and f.stat().st_size > 4 * 1024 * 1024:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-2000:]
            f.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with open(str(f), "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


class Mem:
    def __init__(self, pid=None):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
        k32.OpenProcess.restype = wt.HANDLE
        k32.ReadProcessMemory.argtypes = [wt.HANDLE, wt.LPCVOID, wt.LPVOID, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.VirtualQueryEx.argtypes = [wt.HANDLE, wt.LPCVOID, ctypes.c_void_p, ctypes.c_size_t]
        ntdll.NtCreateProcessEx.restype = ctypes.c_long
        ntdll.NtCreateProcessEx.argtypes = [ctypes.POINTER(wt.HANDLE), wt.DWORD, ctypes.c_void_p, wt.HANDLE,
                                            wt.ULONG, wt.HANDLE, wt.HANDLE, wt.HANDLE, wt.ULONG]
        pids = list_game_pids()
        cands = [(0, p) for p in pids]
        if not cands:
            raise RuntimeError("game_not_running")
        cands.sort(reverse=True)
        self.pid = int(pid) if pid else cands[0][1]
        self.raw = k32.OpenProcess(0x80, False, self.pid)
        self.q = k32.OpenProcess(0x0410, False, self.pid) or self.raw
        if not self.raw and not self.q:
            raise RuntimeError("access_denied_need_admin")
        clone = wt.HANDLE()
        _t0 = time.time()
        _st = ntdll.NtCreateProcessEx(ctypes.byref(clone), 0x1F0FFF, None, self.raw, 0, None, None, None, 0)
        self.clone_status = _st & 0xFFFFFFFF
        self.clone = bool(clone.value)
        self.clone_ms = int((time.time() - _t0) * 1000)
        self.h = clone if clone.value else self.q
        memlog("pid=%s clone=%s status=0x%X raw=%s q=%s %dms"
               % (self.pid, "OK" if self.clone else "FAIL", self.clone_status,
                  bool(self.raw), bool(self.q), self.clone_ms))
        self.clone = clone if clone.value else None
        self.k = k32
        # 读测试：clone 不可用就退回 query 句柄
        probe = (self.regions() or [(0, 0)])[0][0]
        if probe and not self.rd(probe, 16):
            self.h = self.q

    def rd(self, addr, n):
        b = ctypes.create_string_buffer(n)
        g = ctypes.c_size_t(0)
        if self.k.ReadProcessMemory(self.h, ctypes.c_void_p(addr), b, n, ctypes.byref(g)):
            return b.raw[:g.value]
        return None

    def u64(self, a):
        d = self.rd(a, 8)
        return struct.unpack("<Q", d)[0] if d and len(d) == 8 else 0

    def i32(self, a):
        d = self.rd(a, 4)
        return struct.unpack("<i", d)[0] if d and len(d) == 4 else 0

    def cs(self, a, n=64):
        d = self.rd(a, n)
        if not d:
            return None
        z = d.find(b"\x00")
        return d[:z if z >= 0 else n].decode("utf-8", "replace")

    def typename(self, o):
        k = self.u64(o)
        if not (0x10000 < k < 0x7FFFFFFFFFFF):
            return None
        np = self.u64(k + 0x10)
        if not (0x10000 < np < 0x800000000000):
            return None
        return self.cs(np)

    def regions(self, min_size=4096):
        out, addr, mbi = [], 0, _MBI()
        while addr < 0x7FFFFFFFFFFF:
            if not self.k.VirtualQueryEx(self.q, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
                break
            b, s = mbi.BaseAddress or 0, mbi.RegionSize
            if not s:
                break
            if mbi.State == 0x1000 and mbi.Protect in (0x02, 0x04, 0x06, 0x08, 0x20, 0x40, 0x60, 0x80):
                out.append((b, s))
            addr = b + s
        return out


class _MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("PartitionId", wt.WORD), ("__pad", wt.WORD),
                ("RegionSize", ctypes.c_size_t), ("State", wt.DWORD), ("Protect", wt.DWORD),
                ("Type", wt.DWORD)]


def locate_static(m):
    """扫 AzurWorld 字符串 -> 指针引用 -> class(-0x10) -> static_fields(+0xB8)"""
    needle = b"AzurWorld\x00"
    strs = []
    for b, s in m.regions():
        if s > 400 << 20:
            continue
        for off in range(0, s, 8 << 20):
            d = m.rd(b + off, min(8 << 20, s - off))
            if not d:
                continue
            i = d.find(needle)
            while i >= 0:
                strs.append(b + off + i)
                i = d.find(needle, i + 1)
    for sa in strs[:24]:
        pat = struct.pack("<Q", sa)
        for b, s in m.regions():
            if s > 400 << 20:
                continue
            for off in range(0, s, 8 << 20):
                d = m.rd(b + off, min(8 << 20, s - off))
                if not d:
                    continue
                i = d.find(pat)
                while i >= 0:
                    cls = b + off + i - 0x10
                    st = m.u64(cls + 0xB8)
                    if st and 0x10000 < st < 0x7FFFFFFFFFFF:
                        wmm = m.u64(st + 0xA0)
                        if wmm and m.typename(wmm) == "WorldMapMgr":
                            return st, cls
                    i = d.find(pat, i + 1)
    return None, None


def build_species():
    def L(p):
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    pet = L(str(T("pet.json")))
    ptx = pet["texts"]["zh-CN"] if "zh-CN" in pet.get("texts", {}) else {}
    en = L(str(T("enemy.json")))
    ep = L(str(T("enemy_pack.json")))
    weg = L(str(T("world_enemy_group.json")))
    pn = {r["id"]: ptx.get(str(r.get("name")), str(r["id"])) for r in pet["rows"]}
    epet = {r["id"]: r.get("petId") for r in en["rows"]}
    pen = {r["id"]: r.get("enemyId") for r in ep["rows"]}
    gs = {}
    for r in weg["rows"]:
        sp = []
        for x in str(r.get("enemyList") or "").split("|"):
            if not x.strip().isdigit():
                continue
            pid = epet.get(pen.get(int(x)))
            if pid is not None:
                sp.append(pid)
        gs[r["id"]] = sp
    return gs, pn


def dict_entries(m, mgr, off):
    dic = m.u64(mgr + off)
    if not dic:
        return []
    dh = m.rd(dic, 0x40)
    if not dh:
        return []
    e = struct.unpack_from("<Q", dh, 0x18)[0]
    d2 = m.rd(e, 0x40)
    if not d2:
        return []
    a = struct.unpack_from("<Q", d2, 0x18)[0]
    if not (0 < a < 200000):
        return []
    data = m.rd(e + 0x20, a * 24)
    out = []
    if not data:
        return out
    for i in range(a):
        o = i * 24
        if o + 24 > len(data):
            break
        hc = struct.unpack_from("<i", data, o)[0]
        val = struct.unpack_from("<Q", data, o + 16)[0]
        if hc >= 0 and val:
            out.append(val)
    return out


def read_list(m, lst_ptr, cap=64):
    """读取 il2cpp List<T>，返回 T 指针列表"""
    if not (0x10000 < lst_ptr < 0x7FFFFFFFFFFF):
        return []
    items = m.u64(lst_ptr + 0x10)
    sz = m.i32(lst_ptr + 0x18)
    if not (0 < sz < cap) or not (0x10000 < items < 0x7FFFFFFFFFFF):
        return []
    data = m.rd(items, sz * 8)
    if not data:
        return []
    return [struct.unpack_from("<Q", data, i * 8)[0] for i in range(sz)]


def scan(m, static, gs, pn, radius):
    """扫描特殊奇波组。
    组 -> +0x1B0 EnemyGroupUnit -> +0x118 m_EnemyUnitList 取真实个体。
    """
    wmm = m.u64(static + 0xA0)
    aoi = m.u64(static + 0x88)
    scene = None
    aoi_info = {}
    d = m.rd(aoi, 0x150) if aoi else None
    if d:
        scene = struct.unpack_from("<i", d, 0x48)[0]
        # m_ProbePos (+0x68) 是坐标，不是半径
        try:
            aoi_info["probe"] = [round(v, 1) for v in struct.unpack_from("<fff", d, 0x68)]
        except struct.error:
            pass
        aoi_info["load_state"] = struct.unpack_from("<i", d, 0x70)[0]
        aoi_info["loaded_num"] = struct.unpack_from("<i", d, 0x78)[0]
        try:
            aoi_info["load_dist"] = round(struct.unpack_from("<f", d, 0xE8)[0], 1)
        except struct.error:
            pass
        # 真实范围：m_DefRangeGetter(+0x138) -> AOIQualityData(内联 struct, +0x10)
        rg = struct.unpack_from("<Q", d, 0x138)[0]
        if 0x10000 < rg < 0x7FFFFFFFFFFF:
            q = m.rd(rg + 0x10, 0x20)
            if q:
                vis, evis, itime, iheight = struct.unpack_from("<iiii", q, 0)
                aoi_info.update(visible_range=vis, enemy_visible_range=evis,
                                invisible_time=itime, invisible_height=iheight)
    rows = []
    all_pos = []
    n_units = 0
    for val in dict_entries(m, wmm, 0x40):
        if m.typename(val) != "WorldEnemyGroup":
            continue
        u = m.rd(val, 0x200)
        if not u:
            continue
        st = 0
        sync = struct.unpack_from("<Q", u, 0x1C0)[0]
        if sync:
            s = m.rd(sync, 0x40)
            if s:
                st = (struct.unpack_from("<Q", s, 0x30)[0] >> 32) & 0xFFFFFFFF
        _p = struct.unpack_from("<fff", u, 0x5C)
        all_pos.append((_p[0], _p[2], struct.unpack_from("<i", u, 0x3C)[0], st))
        if st == 0:
            continue
        gid = struct.unpack_from("<i", u, 0x1C8)[0]
        wmid = struct.unpack_from("<i", u, 0x3C)[0]
        gu = struct.unpack_from("<Q", u, 0x1B0)[0]
        pos = None
        units = []
        if gu:
            gb = m.rd(gu, 0x140)
            if gb:
                pos = struct.unpack_from("<fff", gb, 0xA0)
                for up in read_list(m, m.u64(gu + 0x118)):
                    ub = m.rd(up, 0xA0)
                    if ub:
                        units.append(dict(
                            pos=struct.unpack_from("<fff", ub, 0x60),
                            spec=struct.unpack_from("<i", ub, 0x7C)[0],
                            colorful=struct.unpack_from("<i", ub, 0x84)[0],
                            state=struct.unpack_from("<i", ub, 0x90)[0],
                            presence=ub[0x40]))
        n_units += len(units)
        if pos is None:
            pos = struct.unpack_from("<fff", u, 0x60)
        alive = [x for x in units if x["state"] < 4 and x["presence"] != 2]
        rows.append(dict(scene=scene, group=gid, map=wmid,
                         x=round(pos[0], 1), y=round(pos[1], 1), z=round(pos[2], 1),
                         special=st, special_name=SPT.get(st, str(st)),
                         total=len(units), near=len(units), alive=len(alive),
                         species=[pn.get(x, str(x)) for x in gs.get(gid, [])][:4],
                         status=("\u8fd8\u6709%d\u53ea" % len(alive)) if alive else
                                ("\u5df2\u6e05\u5b8c" if units else "AOI\u5916\u672a\u751f\u6210")))
    return scene, n_units, rows, all_pos, aoi_info



scan_full = scan


def fmt(rows, n_units, scene):
    lines = []
    lines.append("\u573a\u666f=%s  \u5b9e\u4f53=%d  \u7279\u6b8a\u914d\u7f6e\u7ec4=%d" % (
        SCENE.get(scene, scene), n_units, len(rows)))
    if not rows:
        return lines
    lines.append("%-6s %-8s %-18s %-8s %-6s %-6s %s" % (
        "\u7ec4ID", "\u573a\u666f", "\u5750\u6807(x,z)", "\u7c7b\u578b", "\u9644\u8fd1", "\u8fd8\u5728", "\u5947\u6ce2"))
    for r in sorted(rows, key=lambda r: (r["scene"] or 0, -r["alive"], r["group"])):
        alive = r["alive"]
        mark = "\u2705" if alive else "\u274c"
        lines.append("%-6d %-8s (%8.1f,%8.1f) %-8s %-6d %-6d %s %s" % (
            r["group"], SCENE.get(r["scene"], r["scene"]), r["x"], r["z"],
            r["special_name"], r["near"], alive, mark, "/".join(r["species"])[:28]))
    return lines


def print_group_level(m, rows):
    import json as _j, pathlib as _p, collections
    d = _j.loads(_p.Path(str(T("world_area.json"))).read_text(encoding="utf-8"))
    zh = d.get("texts", {}).get("zh-CN", {})
    roots = set(r["id"] for r in d["rows"] if r.get("mainArea") == 0)
    info = {}
    for r in d["rows"]:
        if r.get("mainArea") == 0:
            lv = 0
        elif r.get("mainArea") in roots:
            lv = 1
        elif r.get("type") == 1:
            lv = 3
        else:
            lv = 2
        info[r["id"]] = (lv, zh.get(str(r.get("name")), str(r.get("id"))))
    hist = collections.Counter()
    print("%-8s %-8s %-6s %s" % ("group", "worldMap", "level", "area"))
    for g in rows:
        lv, nm = info.get(g["map"], (None, "?"))
        hist[lv] += 1
        print("%-8d %-8d %-6s %s" % (g["group"], g["map"], lv, nm))
    print("\n\u843d\u5728\u5404\u5c42\u7684\u7ec4\u6570: %s" % dict(hist))
    for lv in (3, 2, 1):
        if hist.get(lv):
            print("=> \u6700\u5c0f\u52a0\u8f7d\u533a\u57df\u5c42\u7ea7: L%d" % lv)
            break
    else:
        print("=> \u6ca1\u6709\u4efb\u4f55\u7ec4\u5339\u914d\u5230\u5df2\u77e5\u533a\u57df id")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", action="store_true", help="\u6301\u7eed\u76d1\u63a7")
    ap.add_argument("--interval", type=int, default=15)
    ap.add_argument("--radius", type=float, default=80.0)
    ap.add_argument("--json", default=None)
    ap.add_argument("--probe", action="store_true", help="\u68c0\u6d4b\u7ec4\u843d\u5728\u54ea\u4e00\u5c42\u533a\u57df")
    args = ap.parse_args()
    gs, pn = build_species()
    m = Mem()
    print("\u5df2\u9644\u52a0 pid=%d\uff0c\u6b63\u5728\u5b9a\u4f4d AzurWorld static_fields\u2026" % m.pid, flush=True)
    static, cls = locate_static(m)
    if not static:
        sys.exit("\u5b9a\u4f4d\u5931\u8d25\uff08\u5efa\u8bae\u5148\u8fdb\u5165\u6e38\u620f\u4e16\u754c\uff09")
    print("static_fields = 0x%X  (Il2CppClass = 0x%X)" % (static, cls), flush=True)
    prev = {}
    while True:
        try:
            scene, nu, rows, _units, _rad = scan(m, static, gs, pn, args.radius)
        except Exception as e:
            print("[err] %r" % e, flush=True)
            time.sleep(args.interval)
            continue
        if args.probe:
            print_group_level(m, rows)
            break
        if not args.watch:
            print("\n".join(fmt(rows, nu, scene)), flush=True)
            if args.json:
                pathlib.Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
                print("\u5df2\u5199\u5165 %s" % args.json, flush=True)
            break
        cur = {r["group"]: r["alive"] for r in rows}
        changed = {k: v for k, v in cur.items() if prev.get(k) != v}
        ts = time.strftime("%H:%M:%S")
        print("[%s] %s \u7279\u6b8a\u7ec4=%d \u5176\u4e2d\u6709\u5b9e\u4f53=%d" % (
            ts, SCENE.get(scene, scene), len(rows), sum(1 for v in cur.values() if v)), flush=True)
        for k in changed:
            r = [x for x in rows if x["group"] == k][0]
            print("   * \u7ec4%-6d %s (%0.1f,%0.1f) -> %d \u53ea  %s" % (
                k, r["special_name"], r["x"], r["z"], cur[k], "/".join(r["species"])[:24]), flush=True)
        prev = cur
        time.sleep(args.interval)


if __name__ == "__main__":
    main()



# ---------------- 单例克隆：一个会话只创建一次克隆进程 ----------------
_MEM_SINGLETON = None
_MEM_PID = None


def clone_processes():
    """列出所有 AzurPromilia 进程 (pid, 内存MB, CPU秒)"""
    import subprocess
    out = []
    try:
        txt = subprocess.run(["tasklist", "/fo", "csv", "/nh", "/fi", "IMAGENAME eq AzurPromilia.exe"],
                             capture_output=True, text=True, encoding="gbk", errors="replace").stdout
        for line in txt.splitlines():
            c = line.strip('"').split('","')
            if len(c) < 5:
                continue
            try:
                out.append(int(c[1]))
            except ValueError:
                pass
    except Exception:
        pass
    res = []
    for pid in out:
        try:
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED
            if not h:
                continue
            class PMC(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC(); pmc.cb = ctypes.sizeof(PMC)
            ok = ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
            ctypes.windll.kernel32.CloseHandle(h)
            if ok:
                res.append((pid, pmc.WorkingSetSize // 1048576))
        except Exception:
            pass
    return res


def cleanup_clones(keep_pid=None, threshold_mb=100):
    """关闭我们自己创建的克隆进程（内存很低的 AzurPromilia）"""
    import subprocess
    killed = []
    for pid, mb in clone_processes():
        if pid == keep_pid:
            continue
        if mb < threshold_mb:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            killed.append((pid, mb))
    return killed


def close_mem(m):
    """销毁克隆进程，避免累积"""
    if m is None:
        return
    try:
        if getattr(m, "clone", None):
            m.k.TerminateProcess(m.clone, 0)
            m.k.CloseHandle(m.clone)
            m.clone = None
        if getattr(m, "raw", None):
            m.k.CloseHandle(m.raw)
    except Exception:
        pass


def snapshot(pid=None):
    """每次调用新建一个克隆（拿最新快照），用完调用 close_mem()"""
    return Mem(pid)


def get_mem(pid=None, force=False):
    """返回共享的克隆连接；相同目标进程只克隆一次"""
    global _MEM_SINGLETON, _MEM_PID
    cached = None
    try:
        import json as _j, pathlib as _p
        cached = _j.loads(_p.Path(str(D("azur_static_cache.json"))).read_text(encoding="utf-8"))["static"]
    except Exception:
        cached = None
    if _MEM_SINGLETON is not None and not force:
        try:
            if cached and _MEM_SINGLETON.typename(_MEM_SINGLETON.u64(cached + 0xA0)) == "WorldMapMgr":
                return _MEM_SINGLETON
        except Exception:
            pass
    _MEM_SINGLETON = Mem(pid)
    _MEM_PID = _MEM_SINGLETON.pid
    return _MEM_SINGLETON
