# -*- coding: utf-8 -*-
"""probe_source.py - 验证"远处点位的数据是否也在内存里"

用法：
  runtime\\python.exe program\\probe_source.py            # 默认测表里第一个未加载点
  runtime\\python.exe program\\probe_source.py --x 665 --z 1037

原理：取一个点位的世界坐标 (x,z)，在游戏内存里按 float32 搜这一对值，
      统计命中数量与所在区域。未加载时命中 = 静态表副本；
      加载后再搜一次，命中增多 = 实体结构。差值说明数据源有几个。
"""
import sys, time, struct, json, pathlib, argparse

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import core_mem as K


def load_points():
    """返回 [(name, x, z), ...]"""
    p = HERE.parent / "assets" / "map_data.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    out = []
    for key, arr in (d.get("scenes") or {}).items():
        for it in (arr or [])[:2]:
            if isinstance(it, dict) and "x" in it:
                out.append((str(it.get("name") or key), float(it["x"]), float(it["z"])))
    return out


def floats_around(v, tol=0.02):
    """坐标可能有精度误差，允许 tol"""
    return (v - tol, v + tol)


def scan(m, x, z, max_mb=2000, tol=0.05):
    """在可写区域里找 float32 x 与 z 成对出现（相隔 0~16 字节）"""
    xb = struct.pack("<f", x)
    zb = struct.pack("<f", z)
    hits = []
    scanned = 0
    total = 0
    regions = [r for r in m.regions() if r[1] > 4096]
    for base, size in regions:
        if scanned > max_mb * 1048576:
            break
        data = m.rd(base, min(size, 32 << 20))
        if not data:
            continue
        scanned += len(data)
        total += 1
        i = data.find(xb)
        while i >= 0:
            for off in (-8, -4, 0, 4, 8, 12, 16):
                j = i + off
                if 0 <= j < len(data) - 4 and data[j:j + 4] == zb:
                    try:
                        v = struct.unpack_from("<fff", data, max(0, i - 4))
                    except Exception:
                        v = ()
                    hits.append((base + i, off, v))
                    break
            i = data.find(xb, i + 1)
    return hits, scanned, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--x", type=float)
    ap.add_argument("--z", type=float)
    ap.add_argument("--max-mb", type=int, default=2000)
    a = ap.parse_args()

    if a.x is None:
        samples = load_points()
        if not samples:
            print("没有点位数据")
            return
        name, a.x, a.z = samples[0]
        print("使用样例点位: %s  (%.1f, %.1f)" % (name, a.x, a.z))

    print("扫描坐标 x=%.2f z=%.2f（最多 %d MB）…" % (a.x, a.z, a.max_mb))
    t0 = time.time()
    try:
        m = K.snapshot()
    except Exception as e:
        print("拿不到游戏进程：%r（先把游戏开起来）" % (e,))
        return
    try:
        if not getattr(m, "clone", None):
            print("⚠ 克隆失败，扫描的是活进程句柄，结果可能不可靠")
        hits, scanned, nreg = scan(m, a.x, a.z, a.max_mb)
    finally:
        K.close_mem(m)
    dt = time.time() - t0

    print("扫描 %.1f MB / %d 个区域，耗时 %.1fs" % (scanned / 1048576, nreg, dt))
    print("命中 %d 处" % len(hits))
    for addr, off, v in hits[:12]:
        print("  0x%X  相隔 %+d 字节  附近浮点 %s" % (addr, off, ["%.2f" % x for x in v]))
    if not hits:
        print("  → 这个点位在内存里**完全不存在**（连静态副本都没有）")
    elif len(hits) <= 4:
        print("  → 只有少量副本，大概率是静态表（不含状态）")
    else:
        print("  → 副本较多，可能同时存在实体结构，需要对比加载前后数量")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
