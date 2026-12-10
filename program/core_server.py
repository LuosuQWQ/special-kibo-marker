# -*- coding: utf-8 -*-
"""kibo_map_server.py -- 特殊奇波可视化（区块覆盖 + 地图标记）

用法:
  python tools/kibo_map_server.py                 # 真实数据
  python tools/kibo_map_server.py --mock          # 假数据看界面
  python tools/kibo_map_server.py --port 8770
"""
import json, sys, os, time, threading, argparse, webbrowser, pathlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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



import core_mem as K

class ExclusiveHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False


STATE = {"mem": None, "static": None, "gs": None, "pn": None, "ts": 0, "err": None}
SEEN_PATH = D("area_seen.json")
LOCK = threading.Lock()
MOCK = False
AREAS = {"100": [], "101": []}


def load_areas():
    d = json.loads(T("world_area.json").read_text(encoding="utf-8"))
    zh = d.get("texts", {}).get("zh-CN", {})
    raw = {}
    for r in d["rows"]:
        sid = r.get("sceneId")
        if sid not in (100, 101):
            continue
        poly = []
        for seg in str(r.get("vertices") or "").split("|"):
            p = seg.split("#")
            if len(p) >= 3:
                try:
                    poly.append([float(p[0]), float(p[2])])
                except ValueError:
                    pass
        pos = str(r.get("areaPos") or "0|0|0").split("|")
        try:
            cx, cz = float(pos[0]), float(pos[2])
        except (IndexError, ValueError):
            cx, cz = 0.0, 0.0
        raw.setdefault(str(sid), []).append(dict(
            id=r.get("id"), scene=sid, main=r.get("mainArea"), typ=r.get("type"),
            name=zh.get(str(r.get("name")), str(r.get("id"))), center=[cx, cz], poly=poly))
    for sid, lst in raw.items():
        roots = set(a["id"] for a in lst if a["main"] == 0)
        for a in lst:
            if a["main"] == 0:
                a["level"] = 0
            elif a["main"] in roots:
                a["level"] = 1
            elif a["typ"] == 1:
                a["level"] = 3
            else:
                a["level"] = 2
        AREAS[sid] = lst
    # 刷新绑定的最小区域 = enemy_pack.levelAreaParameter 里引用的那些 id
    spawn_ids = set()
    try:
        ep = json.loads(T("enemy_pack.json").read_text(encoding="utf-8"))
        for r in ep.get("rows", []):
            for seg in str(r.get("levelAreaParameter") or "").split("|"):
                a = seg.split("#")[0].strip()
                if a.isdigit():
                    spawn_ids.add(int(a))
    except Exception:
        pass
    for lst in AREAS.values():
        for a in lst:
            a["spawn"] = a["id"] in spawn_ids



LANDMARKS = {"100": [], "101": []}


def load_landmarks():
    try:
        arr = json.loads(pathlib.Path(str(A("world_markers.json"))).read_text(encoding="utf-8"))
    except Exception:
        return
    for m in arr:
        if m.get("type") != 44:
            continue
        pos = m.get("position")
        if not pos or len(pos) < 3:
            continue
        mid = str(m.get("id"))
        if not mid.startswith("1000"):
            continue
        nm = (m.get("name") or {}).get("zh-CN") or mid
        LM_ALL.append(dict(id=mid, name=nm, x=float(pos[0]), z=float(pos[2]), kind="tele"))
    # 再把 L3 小场景（有名地点）也当地标，带上场景
    for sid, lst in AREAS.items():
        for a in lst:
            if a.get("level") in (1, 2, 3) and a.get("name"):
                kind = {1: "area1", 2: "area2", 3: "poi"}[a["level"]]
                LM_ALL.append(dict(id=str(a["id"]), name=a["name"], x=a["center"][0],
                                   z=a["center"][1], kind=kind, scene=int(sid)))
    # 传送点按坐标归属到场景
    for lm in LM_ALL:
        if "scene" in lm:
            continue
        best, bd = None, 1e18
        for sid, lst in AREAS.items():
            for a in lst:
                dx = a["center"][0] - lm["x"]; dz = a["center"][1] - lm["z"]
                d2 = dx * dx + dz * dz
                if a["poly"] and point_in_poly(lm["x"], lm["z"], a["poly"]):
                    d2 = -1
                if d2 < bd:
                    bd, best = d2, int(sid)
        lm["scene"] = best if best is not None else 100


LM_ALL = []


TOTALS = {}


def load_totals():
    try:
        weg = json.loads(T("world_enemy_group.json").read_text(encoding="utf-8"))
        ep = json.loads(T("enemy_pack.json").read_text(encoding="utf-8"))
    except Exception:
        return
    packs = {r["id"]: r for r in ep["rows"]}
    v = c = 0
    for r in weg["rows"]:
        lst = [int(x) for x in str(r.get("enemyList") or "").split("|") if x.strip().isdigit()]
        hv = hc = False
        for pk in lst:
            pr = packs.get(pk)
            if not pr:
                continue
            for seg in str(pr.get("levelAreaParameter") or "").split("|"):
                a = seg.split("#")[0].strip()
                if not a.isdigit():
                    continue
                a = int(a)
                if 100000 <= a < 101000:
                    hv = True
                elif 101000 <= a < 102000:
                    hc = True
        v += 1 if hv else 0
        c += 1 if hc else 0
    TOTALS["100"] = v
    TOTALS["101"] = c


BLOCKS = {"100": [], "101": []}


def block_of(scene, x, z):
    """返回该坐标归属的子块 id（最近的 L2 区块中心）"""
    lst = BLOCKS.get(str(scene)) or []
    if not lst:
        return None
    best, bd = None, 1e18
    for aid, cx, cz in lst:
        d = (cx - x) ** 2 + (cz - z) ** 2
        if d < bd:
            bd, best = d, aid
    return best


def load_blocks():
    for sid, lst in AREAS.items():
        BLOCKS[sid] = [(a["id"], a["center"][0], a["center"][1]) for a in lst if a.get("level") == 2]


def load_seen():
    try:
        return set(str(x) for x in json.loads(SEEN_PATH.read_text(encoding="utf-8")))
    except Exception:
        return set()


def save_seen(s):
    try:
        SEEN_PATH.write_text(json.dumps(sorted(str(x) for x in s), ensure_ascii=False, indent=0), encoding="utf-8")
    except Exception:
        pass


def point_in_poly(x, z, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x1, z1 = poly[i]
        x2, z2 = poly[(i + 1) % n]
        if (z1 > z) != (z2 > z):
            xi = (x2 - x1) * (z - z1) / (z2 - z1 + 1e-12) + x1
            if x < xi:
                inside = not inside
    return inside


def game_pids():
    """真实游戏进程（内存 > 300MB，排除克隆）"""
    out = []
    for pid in K.list_game_pids():
        try:
            m = K.Mem(pid)
            try:
                ws = getattr(m, "ws_mb", None)
            finally:
                K.close_mem(m)
        except Exception:
            pass
        out.append(pid)
    return out


def cached_static():
    try:
        return json.loads(D("azur_static_cache.json").read_text(encoding="utf-8"))["static"]
    except Exception:
        return None


def ensure_conn():
    try:
        return _ensure_conn()
    except BaseException as _e:
        STATE["err"] = repr(_e)
        return False


def _ensure_conn():
    """确定 (pid, static)；每次读取会新建快照，这里只做识别验证"""
    if STATE.get("pid") and STATE.get("static"):
        m = K.snapshot(STATE["pid"])
        try:
            ok = m.typename(m.u64(STATE["static"] + 0xA0)) == "WorldMapMgr"
        except Exception:
            ok = False
        finally:
            K.close_mem(m)
        if ok:
            return True
        STATE.update(pid=None)
    st = cached_static()
    for pid in (game_pids() or [None]):
        m = K.snapshot(pid)
        try:
            ok = bool(st) and m.typename(m.u64(st + 0xA0)) == "WorldMapMgr"
        except Exception:
            ok = False
        finally:
            K.close_mem(m)
        if ok:
            gs, pn = STATE["gs"], STATE["pn"]
            if gs is None:
                gs, pn = K.build_species()
            STATE.update(pid=pid, static=st, gs=gs, pn=pn, err=None)
            return True
    try:
        import core_locate
        st = core_locate.locate()
    except Exception:
        st = None
    if st:
        for pid in (game_pids() or [None]):
            m = K.snapshot(pid)
            try:
                ok = m.typename(m.u64(st + 0xA0)) == "WorldMapMgr"
            except Exception:
                ok = False
            finally:
                K.close_mem(m)
            if ok:
                gs, pn = STATE["gs"], STATE["pn"]
                if gs is None:
                    gs, pn = K.build_species()
                STATE.update(pid=pid, static=st, gs=gs, pn=pn, err=None)
                return True
    STATE["err"] = "game_not_running"
    return False


def get_state():
    with LOCK:
        if MOCK:
            return mock_state()
        if not ensure_conn():
            return {"ok": False, "err": STATE["err"], "rows": [], "areas": [], "scene": None}
        all_pos = []
        aoi_info = {}
        scene = None
        nu = 0
        rows = []
        try:
            m = K.snapshot(STATE["pid"])
            try:
                scene, nu, rows, all_pos, aoi_info = K.scan_full(m, STATE["static"], STATE["gs"], STATE["pn"], 80.0)
                if not all_pos:
                    time.sleep(0.05)
                    scene, nu, rows, all_pos, aoi_info = K.scan_full(m, STATE["static"], STATE["gs"], STATE["pn"], 80.0)
            finally:
                K.close_mem(m)
            if all_pos:
                STATE["last_xy"] = all_pos
            elif STATE.get("last_xy"):
                all_pos = STATE["last_xy"]
        except Exception as e:
            STATE.update(pid=None, err=repr(e))
            return {"ok": False, "err": repr(e), "rows": [], "areas": [], "scene": None}

        seen = load_seen()
        ids_by_level = {}
        for a in AREAS.get(str(scene), []):
            ids_by_level.setdefault(a.get("level"), set()).add(a["id"])
        lv_hits = {}
        for r in rows:
            w = r["map"]
            for lv in (3, 2, 1):
                if w in ids_by_level.get(lv, ()):
                    lv_hits[lv] = lv_hits.get(lv, 0) + 1
                    r["area_level"] = lv
                    break
            seen.add(w)
        group_level = None
        for lv in (3, 2, 1):
            if lv_hits.get(lv):
                group_level = lv
                break
        for _p in all_pos:
            px, pz = _p[0], _p[1]
            for a in AREAS.get(str(scene), []):
                if a["poly"] and point_in_poly(px, pz, a["poly"]):
                    seen.add(a["id"])
        areas = []
        gcount = {}
        for r in rows:
            gcount[r["map"]] = gcount.get(r["map"], 0) + 1
        for a in AREAS.get(str(scene), []):
            areas.append(dict(id=a["id"], name=a["name"], level=a.get("level", 1), spawn=a.get("spawn", False),
                              center=a["center"], poly=a["poly"],
                              active=a["id"] in seen, groups=gcount.get(a["id"], 0)))
        STATE["ts"] = time.time()
        loaded_blocks = {}
        for _p in all_pos:
            px, pz = _p[0], _p[1]
            b = block_of(scene, px, pz)
            if b:
                loaded_blocks[b] = loaded_blocks.get(b, 0) + 1
        for b in loaded_blocks:
            seen.add("blk:%d" % b)
        save_seen(seen)
        pts = []
        for lm in LM_ALL:
            if lm.get("scene") not in (None, scene):
                continue
            lb = block_of(scene, lm["x"], lm["z"])
            near = ("blk:%d" % lb) in seen if lb else False
            lit = near
            lit = near or lm["id"] in seen
            if lit:
                seen.add(lm["id"])
            pts.append(dict(id=lm["id"], name=lm["name"], x=lm["x"], z=lm["z"], kind=lm.get("kind"), lit=lit))
        STATE["ts"] = time.time()
        return {"ok": True, "scene": scene, "units": nu, "rows": rows, "areas": areas,
                "landmarks": pts, "aoi": aoi_info,
                "points": build_points(all_pos, scene, loaded_blocks)[0], "extra_points": build_points(all_pos, scene, loaded_blocks)[1],
                
                "total_groups": TOTALS.get(str(scene), 0), "pid": STATE.get("pid"),
                "blocks": [{"id": b["id"], "name": b["name"], "center": b["center"], "poly": b["poly"],
                            "groups": loaded_blocks.get(b["id"], 0),
                            "entered": ("blk:%d" % b["id"]) in seen}
                           for b in [x for x in AREAS.get(str(scene), []) if x.get("level") == 2]],
                "group_level": group_level, "lv_hits": lv_hits, "ts": STATE["ts"]}




STATE["snap"] = None
SNAP_INTERVAL = 20


def build_points(all_pos):
    """合并历史点位：已知点=暗，本次加载=亮，特殊点单独标记"""
    known = load_points()
    cur = {}
    for p in all_pos:
        if len(p) >= 4:
            x, z, wmid, sp = p[0], p[1], p[2], p[3]
        else:
            x, z = p[0], p[1]
            wmid, sp = 0, 0
        key = str(wmid) if wmid else ("%.1f_%.1f" % (x, z))
        cur[key] = [round(x, 1), round(z, 1), int(sp)]
        known[key] = [round(x, 1), round(z, 1), int(sp)]
    save_points(known)
    out = []
    for k, v in known.items():
        out.append(dict(x=v[0], z=v[1], sp=v[2], loaded=(k in cur)))
    return out




WIN_HOOK = None
MAPDATA = {}
CHEST_TAKEN = {}


def load_mapdata():
    try:
        d = json.loads(A("map_data.json").read_text(encoding="utf-8"))
    except Exception:
        return
    for sid, ms in d.get("scenes", {}).items():
        MAPDATA[str(sid)] = ms


def build_points(all_pos, scene, loaded_blocks=None):
    """静态点位 + 内存快照匹配：命中=已加载"""
    markers = MAPDATA.get(str(scene), [])
    if not markers:
        markers = MAPDATA.get("100", [])
    kibo = [m for m in markers if m["cat"] == "kibo"]
    hits = set()
    extra = []
    for p in all_pos:
        x, z = p[0], p[1]
        best, bd = -1, 25.0
        for i, m in enumerate(kibo):
            d2 = (m["x"] - x) ** 2 + (m["z"] - z) ** 2
            if d2 < bd * bd:
                bd = d2 ** 0.5
                best = i
        if best >= 0:
            hits.add(best)
        else:
            extra.append([round(x, 1), round(z, 1)])
    # 相邻 10m 内的点视为同一刷新点（昼/夜变体等），一起点亮
    hit_xy = [(kibo[i]["x"], kibo[i]["z"]) for i in hits]
    pts = []
    for i, m in enumerate(kibo):
        if m.get("sub") == "kibo_egg":
            continue
        on = i in hits
        if not on:
            for hx, hz in hit_xy:
                if (m["x"] - hx) ** 2 + (m["z"] - hz) ** 2 < 100:
                    on = True
                    break
        _b = block_of(scene, m["x"], m["z"])
        pts.append(dict(x=m["x"], z=m["z"], name=m.get("name") or "", sub=m.get("sub") or "",
                        loaded=on, area_loaded=(_b in (loaded_blocks or {}))))
    return pts, extra


CHEST_STATE = D("chest_state.json")


def load_chest_state():
    try:
        return json.loads(CHEST_STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_chest_state(d):
    try:
        CHEST_STATE.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def build_chests(scene, loaded_blocks=None):
    """只取银宝箱；loaded = 所在子块已加载"""
    markers = MAPDATA.get(str(scene), []) or MAPDATA.get("100", [])
    lb = loaded_blocks or {}
    out = []
    CHEST_TAKEN.update(load_chest_state())
    for m in markers:
        if m.get("cat") != "chest" or m.get("sub") != "chest_silver":
            continue
        b = block_of(scene, m["x"], m["z"])
        cid = "%d_%d" % (round(m["x"]), round(m["z"]))
        out.append(dict(id=cid, x=m["x"], z=m["z"], name=m.get("name") or "",
                        loaded=(b in lb), gone=(cid in CHEST_TAKEN)))
    return out



POINTS_PATH = D("kibo_points.json")


def load_points():
    try:
        return json.loads(POINTS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_points(d):
    try:
        POINTS_PATH.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _run_diag(tag):
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import diag_report
        p = diag_report.make_report(tag)
        STATE["diag"] = p.name
        STATE["diag_path"] = str(p)
    except Exception as e:
        STATE["diag"] = "生成失败: %r" % (e,)


def auto_diag(tag="fail", force=False):
    """读取失败时自动生成诊断报告（60 秒内只生成一次）"""
    last = STATE.get("diag_ts") or 0
    if not force and time.time() - last < 60:
        return
    STATE["diag_ts"] = time.time()
    STATE["diag"] = "生成中…"
    threading.Thread(target=_run_diag, args=(tag,), daemon=True).start()


def get_state_cached():
    s = STATE.get("snap")
    if s:
        age = time.time() - s[0]
        d = dict(s[1])
        d["age"] = round(age, 1)
        if age > SNAP_INTERVAL * 2.5:
            d["stale"] = True
        return d
    return {"ok": False, "err": "no_snapshot", "rows": [], "points": [], "areas": [], "scene": None,
            "blocks": [], "landmarks": [], "aoi": {}, "age": None}


def snapshot_worker():
    global SNAP_INTERVAL
    while True:
        try:
            d = get_state()
            STATE["snap"] = (time.time(), d)
        except Exception as e:
            print("snapshot worker: %r" % e, flush=True)
        time.sleep(max(5, SNAP_INTERVAL))


def mock_state():
    areas = []
    for i, a in enumerate(AREAS.get("100", [])):
        areas.append(dict(id=a["id"], name=a["name"], level=a.get("level", 1), spawn=a.get("spawn", False),
                          center=a["center"], poly=a["poly"],
                          active=(i % 3 != 0), groups=(1 if i % 3 == 2 else 0)))
    rows = [
        dict(scene=100, group=100234, map=AREAS["100"][1]["id"] if len(AREAS["100"]) > 1 else 0,
             x=-423.0, y=0, z=-13.0, special=2, special_name="\u95ea\u5149", near=4, alive=2,
             species=["\u54a9\u55f7\u4ed4"], status="ok"),
        dict(scene=100, group=100511, map=AREAS["100"][2]["id"] if len(AREAS["100"]) > 2 else 0,
             x=176.0, y=0, z=237.0, special=4, special_name="\u661f\u5f69", near=0, alive=0,
             species=["\u5ca9\u7532\u8725"], status="aoi"),
    ]
    for i, a in enumerate(areas):
        if a["active"] and i % 4 == 1:
            rows.append(dict(scene=100, group=900000 + i, map=a["id"], x=a["center"][0], y=0, z=a["center"][1],
                             special=[1, 2, 3, 4, 5][i % 5],
                             special_name=["\u5f02\u8272", "\u95ea\u5149", "\u95ea\u5149\u5f02\u8272", "\u661f\u5f69", "\u95ea\u5149\u661f\u5f69"][i % 5],
                             near=3, alive=1, species=["\u5947\u6ce2"], status="ok"))
    pts = [dict(id=l["id"], name=l["name"], x=l["x"], z=l["z"], lit=(i % 3 != 0)) for i, l in enumerate([x for x in LM_ALL if x.get("scene") == 100])]
    return {"ok": True, "scene": 100, "units": 87, "rows": rows, "areas": areas, "landmarks": pts,
            "group_level": 2, "lv_hits": {2: len(rows)}, "ts": time.time()}


HTML = r"""<!doctype html><html><head><meta charset="utf-8"><link rel="icon" type="image/png" href="/favicon.png"><title>特殊奇波标记</title>
<style>
:root{
  --ink:#22335a; --ink-2:#4c5c80; --ink-3:#8792ab; --ink-4:#b7bfd0;
  --paper:#fdfaf3; --paper-2:#f5efe1; --paper-3:#ece3cf;
  --glass:rgba(253,250,243,.92); --glass-2:rgba(253,250,243,.78);
  --line:rgba(190,158,96,.38); --line-soft:rgba(190,158,96,.2);
  --gold:#d9a441; --gold-2:#f3d58a; --gold-3:#fbedc4; --gold-deep:#a5772a;
  --sky:#3d9be0; --sky-2:#86cbf7; --sky-3:#dff1fd; --sky-deep:#23649f;
  --navy:#1f2e52; --green:#4fb36c; --red:#e0605c;
  --shadow-1:0 2px 6px rgba(42,52,84,.12);
  --shadow-2:0 10px 30px rgba(36,48,84,.18), 0 2px 6px rgba(36,48,84,.1);
  --shadow-3:0 18px 50px rgba(30,42,78,.22), 0 4px 12px rgba(30,42,78,.1);
  --r-lg:20px; --r-md:14px; --r-sm:10px;
  --font:"PingFang SC","HarmonyOS Sans SC","MiSans","Microsoft YaHei UI","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif;
  --font-title:"Noto Serif SC","Source Han Serif SC","Songti SC","STZhongsong","STSong","SimSun",serif;
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%}
body{
  font-family:var(--font); color:var(--ink); overflow:hidden;
  display:flex; flex-direction:column;
  background:
    radial-gradient(1200px 600px at 12% -8%, #fffdf7 0%, rgba(255,253,247,0) 60%),
    radial-gradient(900px 500px at 92% 108%, #efe4cd 0%, rgba(239,228,205,0) 62%),
    linear-gradient(160deg,#fdfaf3 0%,#f6efdf 52%,#eee4cf 100%);
}
/* ================= 顶栏 ================= */
header{
  flex:none; display:flex; align-items:center; flex-wrap:wrap; gap:8px 12px;
  padding:10px 16px; background:var(--glass);
  backdrop-filter:blur(18px) saturate(1.2);
  border-bottom:1px solid var(--line-soft);
  box-shadow:0 1px 0 rgba(255,255,255,.9) inset, var(--shadow-1);
  position:relative; z-index:20;
}
header::after{
  content:""; position:absolute; left:0; right:0; bottom:-1px; height:1px;
  background:linear-gradient(90deg,transparent,var(--line) 18%,var(--gold) 50%,var(--line) 82%,transparent);
  opacity:.7;
}
.brand{display:flex; align-items:center; gap:10px; margin-right:6px}
.emblem{
  width:32px; height:32px; border-radius:9px; flex:none; position:relative;
  background:linear-gradient(150deg,#fff 0%,var(--gold-3) 45%,var(--gold-2) 100%);
  border:1px solid var(--gold); box-shadow:0 2px 6px rgba(165,119,42,.28), 0 1px 0 #fff inset;
}
.emblem::before{
  content:""; position:absolute; inset:8px; background:var(--navy);
  clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%);
}
.emblem::after{
  content:""; position:absolute; inset:12.5px; background:var(--gold-2);
  clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%);
}
.bt h1{font-family:var(--font-title); font-size:18px; font-weight:900; letter-spacing:2.5px; color:var(--navy); line-height:1.1}
.bt p{font-size:9.5px; letter-spacing:3px; color:var(--gold-deep); font-weight:700; margin-top:1px}
.ctrl{display:flex; align-items:center; flex-wrap:wrap; gap:7px}

/* 按钮 */
.btn-primary{
  height:34px; padding:0 20px; border-radius:11px; border:1px solid var(--gold-deep);
  font-family:var(--font); font-size:13.5px; font-weight:800; letter-spacing:1px; color:#fff; cursor:pointer;
  background:linear-gradient(180deg,#e9b757 0%,var(--gold) 55%,#c08e2f 100%);
  box-shadow:0 2px 0 #fff inset, 0 4px 12px rgba(165,119,42,.36);
  transition:transform .16s, box-shadow .16s, filter .16s;
}
.btn-primary:hover{transform:translateY(-1px); filter:brightness(1.05); box-shadow:0 2px 0 #fff inset, 0 7px 18px rgba(165,119,42,.42)}
.btn-primary:active{transform:translateY(0)}
.btn-primary:disabled{filter:grayscale(.4) brightness(.95); cursor:default; transform:none}
.btn-ghost{
  height:30px; padding:0 13px; border-radius:10px; cursor:pointer;
  font-family:var(--font); font-size:12.5px; font-weight:700; color:var(--ink-2);
  background:linear-gradient(180deg,#fff,var(--paper-2)); border:1px solid var(--line);
  box-shadow:0 1px 0 #fff inset, var(--shadow-1); transition:all .16s;
}
.btn-ghost:hover{border-color:var(--gold); color:var(--gold-deep); transform:translateY(-1px)}

/* 筛选胶囊 */
.chip{
  display:inline-flex; align-items:center; gap:6px; height:30px; padding:0 11px; cursor:pointer;
  border-radius:99px; font-size:12.5px; font-weight:700; color:var(--ink-2); user-select:none;
  background:linear-gradient(180deg,#fff,var(--paper-2)); border:1px solid var(--line-soft);
  transition:all .15s; white-space:nowrap;
}
.chip:hover{border-color:var(--line); color:var(--ink); transform:translateY(-1px)}
.chip input[type=checkbox]{
  appearance:none; -webkit-appearance:none; width:15px; height:15px; border-radius:5px; margin:0;
  border:1.5px solid var(--ink-4); background:#fff; position:relative; cursor:pointer; transition:all .15s; flex:none;
}
.chip input[type=checkbox]:checked{
  background:linear-gradient(180deg,var(--gold-2),var(--gold)); border-color:var(--gold-deep);
}
.chip input[type=checkbox]:checked::after{
  content:""; position:absolute; left:4px; top:0.5px; width:4px; height:8px;
  border:solid #fff; border-width:0 2px 2px 0; transform:rotate(45deg);
}
.chip.on{background:linear-gradient(180deg,#fff,var(--gold-3)); border-color:var(--gold)}

/* 透明度滑块 */
input[type=range]{
  -webkit-appearance:none; width:76px; height:4px; border-radius:99px; background:var(--paper-3);
  border:1px solid var(--line-soft); outline:none; cursor:pointer;
}
input[type=range]::-webkit-slider-thumb{
  -webkit-appearance:none; width:14px; height:14px; border-radius:50%;
  background:linear-gradient(180deg,#fff,var(--gold-2)); border:1.5px solid var(--gold-deep);
  box-shadow:0 1px 3px rgba(165,119,42,.4);
}

/* 状态文字 */
.status{font-size:12px; color:var(--ink-3); white-space:nowrap}
.status b{color:var(--navy); font-weight:800}
#grp{color:var(--ink-2); font-weight:700}
#aoi{font-size:11.5px; color:var(--ink-3); padding-left:10px; border-left:1px solid var(--line-soft)}
#lv{display:none}
.err{color:var(--red); font-weight:700}

/* ================= 主体 ================= */
.wrap{flex:1; display:flex; gap:14px; padding:14px 16px 12px; min-height:0}
.map{
  flex:1; position:relative; min-width:0; overflow:hidden; border-radius:var(--r-lg);
  background:var(--paper-3); cursor:grab;
  border:1px solid rgba(255,255,255,.95);
  box-shadow:0 0 0 1px var(--line-soft), var(--shadow-3);
}
.map::after{
  content:""; position:absolute; inset:5px; border-radius:15px;
  border:1px solid var(--line-soft); pointer-events:none; z-index:5;
}
canvas#cv{position:absolute; inset:0; width:100%; height:100%; display:block}
.mapbox{position:absolute; left:0; top:0; width:100%; height:100%}
svg.ov{position:absolute; inset:0; width:100%; height:100%; pointer-events:none; --labfs:26px}
svg.ov text{font-size:var(--labfs)!important; stroke-width:calc(var(--labfs) * 0.19)!important}
#mask{display:none}

/* 右侧面板 */
aside{
  width:352px; flex:none; display:flex; flex-direction:column; min-height:0;
  border-radius:var(--r-lg); padding:12px 6px 12px 14px; position:relative;
  background:var(--glass); backdrop-filter:blur(20px) saturate(1.25);
  border:1px solid rgba(255,255,255,.95);
  box-shadow:0 0 0 1px var(--line-soft), var(--shadow-2);
}
aside::before{
  content:""; position:absolute; inset:6px; border-radius:15px;
  border:1px solid var(--line-soft); pointer-events:none;
}
aside::after{
  content:""; position:absolute; top:-6px; left:50%; width:11px; height:11px; margin-left:-5.5px;
  transform:rotate(45deg); pointer-events:none;
  background:linear-gradient(135deg,var(--gold-2),var(--gold));
  border:2px solid #fff; box-shadow:0 1px 3px rgba(165,119,42,.4);
}
#rows{overflow-y:auto; padding-right:8px; position:relative; z-index:1}
#rows::-webkit-scrollbar{width:8px}
#rows::-webkit-scrollbar-thumb{background:var(--paper-3); border-radius:99px; border:2px solid transparent; background-clip:content-box}
#rows::-webkit-scrollbar-thumb:hover{background:var(--gold-2); background-clip:content-box}
.row{
  display:flex; align-items:flex-start; gap:9px; padding:9px 10px; border-radius:var(--r-sm);
  cursor:pointer; transition:all .15s; border:1px solid transparent;
}
.row:hover{background:rgba(255,255,255,.75); border-color:var(--line-soft)}
.row.sel{background:linear-gradient(90deg,var(--gold-3),rgba(251,237,196,.35)); border-color:var(--gold)}
.dot{width:11px; height:11px; border-radius:50%; flex:none; margin-top:4px; box-shadow:0 0 0 2.5px rgba(255,255,255,.9), 0 1px 3px rgba(35,51,90,.28)}
.g{font-size:13px; font-weight:800; color:var(--navy); letter-spacing:.3px}
.row small, .row .sub{font-size:11px; color:var(--ink-3); display:block; margin-top:2px; line-height:1.5}

/* 地图标记 */
.mk{transition:opacity .2s}
.lab, .alab{font-size:11px; font-weight:800; paint-order:stroke; stroke:#fff; stroke-width:2.6px; stroke-linejoin:round}

/* ================= 图例 ================= */
.legend{
  flex:none; margin:0 16px 12px; padding:8px 16px; display:flex; align-items:center; gap:14px; flex-wrap:wrap;
  border-radius:99px; font-size:11.5px; color:var(--ink-2); font-weight:600;
  background:var(--glass); backdrop-filter:blur(16px);
  border:1px solid var(--line-soft); box-shadow:var(--shadow-1);
}
.legend span{display:inline-flex; align-items:center; gap:5px; white-space:nowrap}
.legend i{width:9px; height:9px; border-radius:50%; display:inline-block; box-shadow:0 0 0 2px rgba(255,255,255,.85)}
.legend b{font-family:var(--font-title); color:var(--navy); letter-spacing:1px; font-size:12.5px; margin-right:2px}
.legend .sep{width:1px; height:14px; background:var(--line-soft)}
.legend .hint{color:var(--ink-4); font-weight:600; letter-spacing:.3px}
</style></head><body>
<header>
  <div class="brand">
    <div class="bt"><h1>特殊奇波标记</h1><p>SKM · Special Kibo Marker</p></div>
  </div>
  <div class="ctrl">
    <button id="re" class="btn-primary">读取</button>
    <label class="chip"><input type="checkbox" id="fWild" checked><span>野外</span></label>
    <label class="chip"><input type="checkbox" id="fSpecial"><span>仅特殊</span></label>
    <label class="chip"><input type="checkbox" id="hSpec"><span>▲特殊</span></label>
    <label class="chip"><input type="checkbox" id="hUnl"><span>▲未加载</span></label>
    <label class="chip" id="win-ctl" style="display:none"><input type="checkbox" id="winTop"><span>置顶</span></label>
    <label class="chip" id="win-ctl2" style="display:none"><span>透明</span><input type="range" id="opa" min="40" max="100" value="100"></label>
    <button id="diagbtn" class="btn-ghost" title="生成诊断报告">诊断</button>
    <button id="quit" class="btn-ghost">退出</button>
  </div>
  <div class="status" id="st">连接中…</div>
  <div class="status" id="grp"></div>
  <div class="status" id="aoi"></div>
  <div id="lv"><button data-l="1" class="on">大区</button><button data-l="2">子块</button><button data-l="3">小场景</button></div>
</header>
<div id="elevbar" style="display:none;flex:none;align-items:center;gap:12px;padding:8px 16px;background:linear-gradient(180deg,#fff4e5,#ffe9d1);border-bottom:1px solid #e0b070;color:#8a5a1a;font-size:13px"><b>需要管理员权限</b><span>读取游戏内存需要比游戏更高的权限。点右边按钮会弹 UAC，点「是」即可。</span><button id="elevbtn" class="btn-primary" style="height:30px;padding:0 16px">以管理员重启</button></div>
<div class="wrap">
  <div class="map" id="viewport">
    <canvas id="cv"></canvas>
    <div class="mapbox" id="box">
      <svg class="ov" id="ov" viewBox="0 0 2048 2048" preserveAspectRatio="none"></svg>
    </div>
  </div>
  <aside id="list"><div id="rows"></div></aside>
</div>
<div class="legend">
  <b>特殊奇波</b>
  <span><i style="background:#ff9a9a"></i>异色</span>
  <span><i style="background:#ffd479"></i>闪光</span>
  <span><i style="background:#a97bff"></i>闪光异色</span>
  <span><i style="background:#7ee787"></i>星彩</span>
  <span><i style="background:#35d0ba"></i>闪光星彩</span>
  <span class="sep"></span>
  <span><i style="background:#e0605c"></i>已加载</span>
  <span><i style="background:#aab2c2"></i>未加载</span>
  <span><i style="background:#e08a4a"></i>精英</span>
  <span class="sep"></span>
  <span class="hint">滚轮缩放 · 拖拽平移 · 双击复位</span>
</div>
<script>
const N2048=2048;
const C={1:"#ff9a9a",2:"#ffd479",3:"#a97bff",4:"#7ee787",5:"#35d0ba",0:"#b7bfd0"};
const NAME={100:"山谷",101:"城邦"};
let sel=null,data=null,LV=1,AUTO=false;
function px(scene,x,z){
  if(scene===101) return [((x+650)*3.2768)/4, ((1850-z)*3.2768)/4];
  return [((x+1039)*3.900952)/4, ((1006-z)*3.900952)/4];
}
function drawAreas(){
  const svg=document.getElementById("ov");
  svg.innerHTML="";
  if(!data||!data.areas) return;
  data.areas.filter(a=>a.level===LV && (LV!==2 || a.spawn)).forEach(a=>{
    const pts=(a.poly||[]).map(p=>px(a.scene||100,p[0],p[1]));
    if(pts.length<3){
      const [cx,cy]=px(a.scene||100,a.center[0],a.center[1]);
      const r=40;
      const c=document.createElementNS("http://www.w3.org/2000/svg","circle");
      c.setAttribute("cx",cx); c.setAttribute("cy",cy); c.setAttribute("r",r);
      c.setAttribute("fill",a.active?"rgba(88,166,255,.10)":"rgba(120,130,140,.06)");
      c.setAttribute("stroke",a.active?"#3f6ea8":"#39424d");
      c.setAttribute("stroke-width","2");
      svg.appendChild(c);
      return;
    }
    const pg=document.createElementNS("http://www.w3.org/2000/svg","polygon");
    pg.setAttribute("points",pts.map(p=>p[0]+","+p[1]).join(" "));
    if(a.active){
      pg.setAttribute("fill", a.groups? "rgba(88,166,255,.13)":"rgba(88,166,255,.07)");
      pg.setAttribute("stroke", a.groups? "#6aa9ff":"#3f6ea8"); pg.setAttribute("stroke-width", a.groups? "3":"2");
    }else{
      pg.setAttribute("fill","rgba(125,135,145,.05)");
      pg.setAttribute("stroke","#2f3944"); pg.setAttribute("stroke-width","1.2");
      pg.setAttribute("stroke-dasharray","7 7");
    }
    const ti=document.createElementNS("http://www.w3.org/2000/svg","title");
    ti.textContent=a.name+(a.active?"（已激活"+(a.groups?"，特殊组 "+a.groups+" 个":"")+"）":"（未激活）");
    pg.appendChild(ti);
    svg.appendChild(pg);
    const [lx,ly]=px(a.scene||100,a.center[0],a.center[1]);
    const t=document.createElementNS("http://www.w3.org/2000/svg","text");
    t.setAttribute("x",lx); t.setAttribute("y",ly);
    t.setAttribute("class","alab");
    t.setAttribute("opacity", a.active?"1":"0.40");
    t.setAttribute("font-size", a.active?"30":"22");
    t.textContent=(a.active?"":"· ")+a.name;
    svg.appendChild(t);
  });
}

function drawBlocks(){
  const svg=document.getElementById("ov");
  if(!data||!data.blocks) return;
  data.blocks.forEach(function(b){
    const c=px(100,b.center[0],b.center[1]);
    const g=document.createElementNS("http://www.w3.org/2000/svg","g");
    const dot=document.createElementNS("http://www.w3.org/2000/svg","circle");
    dot.setAttribute("cx",c[0]); dot.setAttribute("cy",c[1]);
    dot.setAttribute("r", b.entered?18:14);
    dot.setAttribute("fill", b.entered?"#2f81f7":"#fdfaf3");
    dot.setAttribute("stroke", b.entered?"#9ecbff":"#5b6672");
    dot.setAttribute("stroke-width","4");
    const ti=document.createElementNS("http://www.w3.org/2000/svg","title");
    ti.textContent=(b.name||b.id)+(b.entered?"\uff1a\u5df2\u8fdb\u5165\uff0c"+b.groups+" \u7ec4":"\uff1a\u672a\u8fdb\u5165");
    dot.appendChild(ti);
    g.appendChild(dot);
    const t=document.createElementNS("http://www.w3.org/2000/svg","text");
    t.setAttribute("x",c[0]); t.setAttribute("y",c[1]+ (b.entered?58:50));
    t.setAttribute("font-size", b.entered?"38":"32");
    t.setAttribute("font-weight","700");
    t.setAttribute("fill", b.entered?"#cfe4ff":"#7d8a99");
    t.setAttribute("text-anchor","middle");
    t.setAttribute("paint-order","stroke");
    t.setAttribute("stroke","#fdfaf3");
    t.setAttribute("stroke-width","7");
    t.textContent=(b.name||b.id)+(b.entered?" "+b.groups+"\u7ec4":"");
    g.appendChild(t);
    svg.appendChild(g);
  });
}
function drawPoints(){
  const svg=document.getElementById("ov");
  if(!data) return;
  ["L-wild","L-egg","L-boss","L-special","L-extra"].forEach(function(id){
    const old=document.getElementById(id); if(old) old.remove();
  });
  function layer(id){
    const g=document.createElementNS("http://www.w3.org/2000/svg","g");
    g.setAttribute("id",id); svg.appendChild(g); return g;
  }
  function circ(parent, x, y, r, fill, opa, stroke){
    const c=document.createElementNS("http://www.w3.org/2000/svg","circle");
    c.setAttribute("cx",x); c.setAttribute("cy",y); c.setAttribute("r",r);
    c.setAttribute("fill",fill); c.setAttribute("fill-opacity",opa);
    if(stroke){c.setAttribute("stroke",stroke); c.setAttribute("stroke-width","1.5");}
    parent.appendChild(c); return c;
  }
  // 奇波
  const gw=layer("L-wild"), ge=layer("L-egg"), gb=layer("L-boss");
  (data.points||[]).forEach(function(m){
    const p=px((data&&data.scene)||100,m.x,m.z);
    let g=gw, r=6, col=m.loaded?"#e0605c":"#aab2c2";
    if(m.sub==="kibo_egg"){ return; }
    else if(m.sub==="kibo_boss"){ g=gb; r=9; col=m.loaded?"#e08a4a":"#b9a6a2"; }
    const c=circ(g, p[0], p[1], r, col, m.loaded?0.95:0.8, null);
    const t=document.createElementNS("http://www.w3.org/2000/svg","title");
    t.textContent=(m.name||"奇波")+(m.loaded?"（已加载）":"（未加载）");
    c.appendChild(t);
  });
  // 特殊奇波
  const gs=layer("L-special");
  (data.rows||[]).forEach(function(r){
    const p=px((data&&data.scene)||100,r.x,r.z);
    const c=circ(gs, p[0], p[1], 14, C[r.special]||"#7ee787", 1, "#fdfaf3");
    const t=document.createElementNS("http://www.w3.org/2000/svg","title");
    t.textContent=r.special_name+" "+(r.species||[]).join("/")+" 还有"+r.alive+"只";
    c.appendChild(t);
    if(!(document.getElementById("hSpec")||{}).checked){
      const tx=document.createElementNS("http://www.w3.org/2000/svg","text");
      tx.setAttribute("x",p[0]); tx.setAttribute("y",p[1]-18);
      tx.setAttribute("font-size","26"); tx.setAttribute("text-anchor","middle");
      tx.setAttribute("fill","#fff"); tx.setAttribute("paint-order","stroke");
      tx.setAttribute("stroke","#fdfaf3"); tx.setAttribute("stroke-width","5");
      tx.textContent=r.special_name; gs.appendChild(tx);
    }
  });
  applyFilters();
  drawArrows();
}

function visibleRect(){
  const box=document.getElementById("box");
  const vp=document.getElementById("viewport");
  const b=box.getBoundingClientRect(), v=vp.getBoundingClientRect();
  const sc=(b.width||1)/2048;
  const L=Math.max(b.left,v.left), R=Math.min(b.right,v.right);
  const T=Math.max(b.top,v.top),  B=Math.min(b.bottom,v.bottom);
  return [(L-b.left)/sc, (T-b.top)/sc, (R-b.left)/sc, (B-b.top)/sc];
}
function drawArrows(){
  const svg=document.getElementById("ov");
  let g=document.getElementById("L-arrow");
  if(g) g.remove();
  const hs=document.getElementById("hSpec"), hu=document.getElementById("hUnl");
  if((!hs||!hs.checked) && (!hu||!hu.checked)) return;
  g=document.createElementNS("http://www.w3.org/2000/svg","g");
  g.setAttribute("id","L-arrow"); svg.appendChild(g);
  const [x0,y0,x1,y1]=visibleRect();
  let budget=45;
  function arrow(cx,cy,color,label){
    if(budget-- <=0) return;
    const dx=52, dy=-52;
    const sx=cx+dx, sy=cy+dy;
    const ln=document.createElementNS("http://www.w3.org/2000/svg","line");
    ln.setAttribute("x1",sx); ln.setAttribute("y1",sy);
    ln.setAttribute("x2",cx+8); ln.setAttribute("y2",cy+8);
    ln.setAttribute("stroke",color); ln.setAttribute("stroke-width","3.5");
    ln.setAttribute("stroke-dasharray","6 4");
    g.appendChild(ln);
    const hd=document.createElementNS("http://www.w3.org/2000/svg","polygon");
    const ang=Math.atan2(cy-sy, cx-sx);
    const a1=ang+2.6, a2=ang-2.6, L=18;
    hd.setAttribute("points",(cx+8)+","+(cy+8)+" "+(cx+8+L*Math.cos(a1))+","+(cy+8+L*Math.sin(a1))+" "+(cx+8+L*Math.cos(a2))+","+(cy+8+L*Math.sin(a2)));
    hd.setAttribute("fill",color);
    g.appendChild(hd);
    if(!label) return;
    const t=document.createElementNS("http://www.w3.org/2000/svg","text");
    t.setAttribute("x",sx); t.setAttribute("y",sy-8);
    t.setAttribute("font-size","26"); t.setAttribute("text-anchor","middle");
    t.setAttribute("fill",color); t.setAttribute("paint-order","stroke");
    t.setAttribute("stroke","#fdfaf3"); t.setAttribute("stroke-width","5");
    t.textContent=label;
    g.appendChild(t);
  }
  if(hs && hs.checked){
    (data.rows||[]).forEach(function(r){
      const p=px((data&&data.scene)||100,r.x,r.z);
      if(p[0]<x0-40||p[0]>x1+40||p[1]<y0-40||p[1]>y1+40) return;
      arrow(p[0],p[1], C[r.special]||"#7ee787", "");
    });
  }
  if(hu && hu.checked){
    const A=(data&&data.aoi)||{}, P=A.probe||null;
    const S0=(data&&data.scene)||100;
    const list=(data.points||[]).filter(function(m){return !m.loaded;});
    function dist(m){ if(!P) return 0; const dx=m.x-P[0], dz=m.z-P[2]; return dx*dx+dz*dz; }
    list.sort(function(a,b){ return dist(a)-dist(b); });
    budget=160;
    list.forEach(function(m){
      const p=px(S0,m.x,m.z);
      if(p[0]<x0-40||p[0]>x1+40||p[1]<y0-40||p[1]>y1+40) return;
      // 深灰=从没到过的子块（走过去才会加载）；浅灰=子块加载过但这点没刷
      arrow(p[0],p[1],"#e0605c", "");
    });
  }
}

function applyFilters(){
  const fw=document.getElementById("fWild"), fs=document.getElementById("fSpecial");
  const onlySpecial = fs && fs.checked;
  const showW = (!fw || fw.checked) && !onlySpecial;
  ["L-wild","L-egg","L-boss"].forEach(function(id){
    const g=document.getElementById(id); if(g) g.style.display = showW ? "" : "none";
  });
}

function drawVortex(){
  const svg=document.getElementById("ov");
  svg.innerHTML="";
  drawPoints();
}
function drawPoints(){
  const svg=document.getElementById("ov");
  if(!data) return;
  ["L-wild","L-egg","L-boss","L-special","L-extra"].forEach(function(id){
    const old=document.getElementById(id); if(old) old.remove();
  });
  function layer(id){
    const g=document.createElementNS("http://www.w3.org/2000/svg","g");
    g.setAttribute("id",id); svg.appendChild(g); return g;
  }
  function circ(parent, x, y, r, fill, opa, stroke){
    const c=document.createElementNS("http://www.w3.org/2000/svg","circle");
    c.setAttribute("cx",x); c.setAttribute("cy",y); c.setAttribute("r",r);
    c.setAttribute("fill",fill); c.setAttribute("fill-opacity",opa);
    if(stroke){c.setAttribute("stroke",stroke); c.setAttribute("stroke-width","1.5");}
    parent.appendChild(c); return c;
  }
  // 奇波
  const gw=layer("L-wild"), ge=layer("L-egg"), gb=layer("L-boss");
  (data.points||[]).forEach(function(m){
    const p=px((data&&data.scene)||100,m.x,m.z);
    let g=gw, r=6, col=m.loaded?"#e0605c":"#aab2c2";
    if(m.sub==="kibo_egg"){ return; }
    else if(m.sub==="kibo_boss"){ g=gb; r=9; col=m.loaded?"#e08a4a":"#b9a6a2"; }
    const c=circ(g, p[0], p[1], r, col, m.loaded?0.95:0.8, null);
    const t=document.createElementNS("http://www.w3.org/2000/svg","title");
    t.textContent=(m.name||"奇波")+(m.loaded?"（已加载）":"（未加载）");
    c.appendChild(t);
  });
  // 特殊奇波
  const gs=layer("L-special");
  (data.rows||[]).forEach(function(r){
    const p=px((data&&data.scene)||100,r.x,r.z);
    const c=circ(gs, p[0], p[1], 14, C[r.special]||"#7ee787", 1, "#fdfaf3");
    const t=document.createElementNS("http://www.w3.org/2000/svg","title");
    t.textContent=r.special_name+" "+(r.species||[]).join("/")+" 还有"+r.alive+"只";
    c.appendChild(t);
    if(!(document.getElementById("hSpec")||{}).checked){
      const tx=document.createElementNS("http://www.w3.org/2000/svg","text");
      tx.setAttribute("x",p[0]); tx.setAttribute("y",p[1]-18);
      tx.setAttribute("font-size","26"); tx.setAttribute("text-anchor","middle");
      tx.setAttribute("fill","#fff"); tx.setAttribute("paint-order","stroke");
      tx.setAttribute("stroke","#fdfaf3"); tx.setAttribute("stroke-width","5");
      tx.textContent=r.special_name; gs.appendChild(tx);
    }
  });
  applyFilters();
  drawArrows();
}

function visibleRect(){
  const box=document.getElementById("box");
  const vp=document.getElementById("viewport");
  const b=box.getBoundingClientRect(), v=vp.getBoundingClientRect();
  const sc=(b.width||1)/2048;
  const L=Math.max(b.left,v.left), R=Math.min(b.right,v.right);
  const T=Math.max(b.top,v.top),  B=Math.min(b.bottom,v.bottom);
  return [(L-b.left)/sc, (T-b.top)/sc, (R-b.left)/sc, (B-b.top)/sc];
}
function drawArrows(){
  const svg=document.getElementById("ov");
  let g=document.getElementById("L-arrow");
  if(g) g.remove();
  const hs=document.getElementById("hSpec"), hu=document.getElementById("hUnl");
  if((!hs||!hs.checked) && (!hu||!hu.checked)) return;
  g=document.createElementNS("http://www.w3.org/2000/svg","g");
  g.setAttribute("id","L-arrow"); svg.appendChild(g);
  const [x0,y0,x1,y1]=visibleRect();
  let budget=45;
  function arrow(cx,cy,color,label){
    if(budget-- <=0) return;
    const dx=52, dy=-52;
    const sx=cx+dx, sy=cy+dy;
    const ln=document.createElementNS("http://www.w3.org/2000/svg","line");
    ln.setAttribute("x1",sx); ln.setAttribute("y1",sy);
    ln.setAttribute("x2",cx+8); ln.setAttribute("y2",cy+8);
    ln.setAttribute("stroke",color); ln.setAttribute("stroke-width","3.5");
    ln.setAttribute("stroke-dasharray","6 4");
    g.appendChild(ln);
    const hd=document.createElementNS("http://www.w3.org/2000/svg","polygon");
    const ang=Math.atan2(cy-sy, cx-sx);
    const a1=ang+2.6, a2=ang-2.6, L=18;
    hd.setAttribute("points",(cx+8)+","+(cy+8)+" "+(cx+8+L*Math.cos(a1))+","+(cy+8+L*Math.sin(a1))+" "+(cx+8+L*Math.cos(a2))+","+(cy+8+L*Math.sin(a2)));
    hd.setAttribute("fill",color);
    g.appendChild(hd);
    if(!label) return;
    const t=document.createElementNS("http://www.w3.org/2000/svg","text");
    t.setAttribute("x",sx); t.setAttribute("y",sy-8);
    t.setAttribute("font-size","26"); t.setAttribute("text-anchor","middle");
    t.setAttribute("fill",color); t.setAttribute("paint-order","stroke");
    t.setAttribute("stroke","#fdfaf3"); t.setAttribute("stroke-width","5");
    t.textContent=label;
    g.appendChild(t);
  }
  if(hs && hs.checked){
    (data.rows||[]).forEach(function(r){
      const p=px((data&&data.scene)||100,r.x,r.z);
      if(p[0]<x0-40||p[0]>x1+40||p[1]<y0-40||p[1]>y1+40) return;
      arrow(p[0],p[1], C[r.special]||"#7ee787", "");
    });
  }
  if(hu && hu.checked){
    const A=(data&&data.aoi)||{}, P=A.probe||null;
    const S0=(data&&data.scene)||100;
    const list=(data.points||[]).filter(function(m){return !m.loaded;});
    function dist(m){ if(!P) return 0; const dx=m.x-P[0], dz=m.z-P[2]; return dx*dx+dz*dz; }
    list.sort(function(a,b){ return dist(a)-dist(b); });
    budget=160;
    list.forEach(function(m){
      const p=px(S0,m.x,m.z);
      if(p[0]<x0-40||p[0]>x1+40||p[1]<y0-40||p[1]>y1+40) return;
      // 深灰=从没到过的子块（走过去才会加载）；浅灰=子块加载过但这点没刷
      arrow(p[0],p[1],"#e0605c", "");
    });
  }
}

function applyFilters(){
  const fw=document.getElementById("fWild"), fs=document.getElementById("fSpecial");
  const onlySpecial = fs && fs.checked;
  const showW = (!fw || fw.checked) && !onlySpecial;
  ["L-wild","L-egg","L-boss"].forEach(function(id){
    const g=document.getElementById(id); if(g) g.style.display = showW ? "" : "none";
  });
}

function drawLandmarks_off(){
  const box=document.getElementById("box");
  box.querySelectorAll(".lm,.lmt").forEach(e=>e.remove());
  if(!data||!data.landmarks) return;
  data.landmarks.forEach(l=>{
    const [x,y]=px(100,l.x,l.z);
    const d=document.createElement("div");
    d.className="lm"; d.style.left=(x/N2048*100)+"%"; d.style.top=(y/N2048*100)+"%";
    d.style.background=l.lit?"#58a6ff":"#39424d";
    d.style.boxShadow=l.lit?"0 0 8px rgba(88,166,255,.9)":"none";
    d.title=l.name+(l.lit?"\uff08\u5df2\u83b7\u53d6\u6570\u636e\uff09":"\uff08\u65e0\u6570\u636e\uff09");
    box.appendChild(d);
    const big = l.kind==="area1";
    d.style.width = big?"14px":(l.kind==="area2"?"11px":"9px");
    d.style.height= d.style.width;
    d.style.borderRadius = l.kind==="tele"?"2px":"50%";

  });
}
function drawMarkers(){
  const box=document.getElementById("box");
  box.querySelectorAll(".mk,.lab").forEach(e=>e.remove());
  if(!data||!data.rows) return;
  data.rows.filter(r=>!data.scene||!r.scene||r.scene===data.scene).forEach(r=>{
    const [x,y]=px(r.scene||100,r.x,r.z);
    const d=document.createElement("div");
    d.className="mk"+(r.alive?"":" dead")+(sel===r.group?" sel":"");
    d.style.left=(x/N2048*100)+"%"; d.style.top=(y/N2048*100)+"%";
    d.style.background=C[r.special]||"#b7bfd0";
    d.title=(NAME[r.scene]||r.scene)+" 组"+r.group+" "+r.special_name+" 还有"+r.alive+"只";
    d.onclick=()=>{sel=r.group;drawMarkers();renderList();};
    box.appendChild(d);
    if(r.alive){
      const l=document.createElement("div"); l.className="lab";
      l.style.left=(x/N2048*100)+"%"; l.style.top=(y/N2048*100)+"%";
      l.textContent=r.special_name; box.appendChild(l);
    }
  });
}
function renderBlocks(){
  const box=document.getElementById("blk");
  if(!data||!data.blocks){box.innerHTML="";return;}
  const bs=data.blocks, done=bs.filter(b=>b.entered).length;
  let h='<div style="color:#8b949e;font-size:12.5px;margin-bottom:6px">\u5b50\u5757\u8fdb\u5ea6 '
        +done+' / '+bs.length+'</div><div style="display:grid;grid-template-columns:repeat(5,1fr);gap:4px">';
  bs.forEach(function(b){
    const on=b.entered;
    h+='<div title="'+(b.name||b.id)+'\uff08'+(on?b.groups+' \u7ec4':'\u672a\u8fdb\u5165')+'\uff09" style="text-align:center;font-size:11.5px;padding:3px 0;border-radius:4px;'
      +(on?'background:#17364f;color:#79c0ff;border:1px solid #2d6a9f':'background:#161b22;color:#4b5563;border:1px solid #21262d')+'">'
      +(b.name||b.id)+'</div>';
  });
  h+='</div>';
  box.innerHTML=h;
}
function renderList(){
  const L=document.getElementById("rows");
  if(!data||!data.ok){L.innerHTML='';return;}
  const rows=[...(data.rows||[])].sort((a,b)=>(b.alive-a.alive)||(a.group-b.group));
  L.innerHTML=
   rows.map(r=>{
    const col=C[r.special]||"#b7bfd0";
    const an=(data.areas||[]).filter(a=>a.id===r.map)[0];
    return `<div class="row ${sel===r.group?"sel":""}" onclick="sel=${r.group};renderList();">
      <div class="dot" style="background:${col};opacity:${r.alive?1:.35}"></div>
      <div style="flex:1">
        <div><b style="color:${col}">${r.special_name}</b> <span>${(r.species||[]).join(" / ")}</span></div>
        <div class="g">${an?an.name:("区块"+r.map)} 组${r.group} · (${r.x}, ${r.z}) · ${r.alive?("还有 "+r.alive+" 只"):"附近无特殊"}</div>
      </div></div>`;
  }).join("")||'<div class="row">当前没有特殊奇波</div>';
}
async function tick(){
  try{
    const r=await fetch("/api/state",{cache:"no-store"});
    data=await r.json();
    if(data.win) showWinCtl(true);
    const st=document.getElementById("st");
    if(data.ok){
      const act=(data.landmarks||[]).filter(function(l){return l.lit;}).length;
      const _pts=(data.points||[]);
      const _miss=_pts.filter(function(m){return !m.loaded;});
      const _missTxt=` 未加载 <b style="color:#e0605c">${_miss.length}</b>`;
      st.innerHTML=`场景 <b>${NAME[data.scene]||data.scene}</b> · 实体 ${data.units} · 特殊组 <b>${data.rows.length}</b> · 有实体 <b>${data.rows.filter(x=>x.alive).length}</b> · ${new Date().toLocaleTimeString()}` + _missTxt;
      var wantScene = (data.scene===101)?"city":"valley";
      if(window._curScene !== wantScene){
        window._curScene = wantScene;
        setMapImage((wantScene==="city")?"/img/city.webp":"/img/valley.webp");
        loadHiRes(wantScene);
              }
      document.getElementById("st").textContent += "";
      var G = document.getElementById("grp");
      if(G){
        var pts=(data.points||[]);
        var n=pts.filter(function(p){return p.loaded;}).length;
        var t=pts.length||0;
        var pct = t ? (n*100.0/t) : 0;
        var sp=pts.filter(function(p){return p.sp;}).length;
        G.textContent = "\u5947\u6ce2\u7fa4 " + n + " / " + t + "  (" + pct.toFixed(1) + "%)   \u7279\u6b8a " + sp + (data.age!==undefined&&data.age!==null?("   \u6570\u636e " + data.age + "s\u524d"):"");
        G.style.color = "#e0605c";
      }
      var A = data.aoi || {};
      document.getElementById("aoi").textContent = (A.visible_range !== undefined)
        ? ("AOI 可见范围 " + A.visible_range + " / 敌人 " + A.enemy_visible_range + "  ·  探测点 ("
           + (A.probe?A.probe[0]:0) + ", " + (A.probe?A.probe[2]:0) + ")  ·  已加载块 " + A.loaded_num)
        : "";
    }else{
      st.innerHTML='<span class="err">'+(data.err==="game_not_running"?"游戏未运行":"未定位到数据")+'</span>';
    }
    if(!AUTO && data.ok && data.group_level){
      AUTO=true; LV=data.group_level;
      document.querySelectorAll('#lv button').forEach(function(x){x.classList.toggle('on', parseInt(x.dataset.l,10)===LV);});
    }
    drawVortex(); renderList();
  }catch(e){ document.getElementById("st").innerHTML='<span class="err">'+e+'</span>'; }
}
window.addEventListener("resize", function(){ applyZ(); if(window.drawArrows) drawArrows(); });
if(window.ResizeObserver){
  try{
    new ResizeObserver(function(){ applyZ(); if(window.drawArrows) drawArrows(); })
      .observe(document.getElementById("viewport"));
  }catch(e){}
}

document.querySelectorAll('#lv button').forEach(function(b){b.onclick=function(){LV=parseInt(b.dataset.l,10);document.querySelectorAll('#lv button').forEach(function(x){x.classList.toggle('on',x===b);});drawAreas();};});

function showWinCtl(force){
  if(force || (window.pywebview && window.pywebview.api)){
    var a=document.getElementById("win-ctl"), b=document.getElementById("win-ctl2");
    if(a) a.style.display=""; if(b) b.style.display="";
  }
}
window.addEventListener("pywebviewready", function(){ showWinCtl(true); });
var _hiLoaded = {valley:false, city:false};
function loadHiRes(scene){
  if(_hiLoaded[scene]) return;
  var url = (scene==="city") ? "/img/city_8k.webp" : "/img/valley_8k.webp";
  var pre = new Image();
  pre.onload = function(){
    if(window._curScene !== scene) return;
    setMapImage(url);
    _hiLoaded[scene] = true;
  };
  pre.src = url;
}
function hasPyWebview(){ return !!(window.pywebview && window.pywebview.api); }
document.getElementById("winTop").onchange=function(){
  fetch("/api/win?op=top&v=" + (this.checked ? 1 : 0)).catch(function(){});
};
document.getElementById("opa").oninput=function(){
  var v=this.value;
  clearTimeout(window._opaT);
  window._opaT=setTimeout(function(){ fetch("/api/win?op=alpha&v=" + (v/100)).catch(function(){}); }, 120);
};
document.getElementById("quit").onclick=async function(){
  if(!confirm("退出奇波地图？")) return;
  try{ await fetch("/api/quit"); }catch(e){}
  document.body.innerHTML='<div style="padding:40px;font-family:sans-serif;color:#8b949e">已退出，可关闭此页面</div>';
};
document.getElementById("re").onclick=async function(){
  var b=document.getElementById("re");
  b.textContent="读取中…"; b.disabled=true;
  try{
    var r=await fetch("/api/refresh",{cache:"no-store"});
    var j=await r.json();
    b.textContent = j.ok ? "已读取" : "失败";
    setTimeout(function(){ b.textContent="重新挂载"; b.disabled=false; }, 1500);
    AUTO=false; tick();
    if(!j.ok) showDiag(j.err);
  }catch(e){ b.textContent="失败"; b.disabled=false;
    setTimeout(function(){ b.textContent="重新挂载"; }, 1500); }
};

function showDiag(err){
  var bar=document.getElementById("elevbar");
  if(!bar) return;
  var msg=String(err||"");
  var human = msg.indexOf("access_denied")>=0 ? "权限不足（需要管理员）"
            : msg.indexOf("game_not_running")>=0 ? "游戏没在运行"
            : msg.indexOf("no_snapshot")>=0 ? "还没读到数据"
            : msg;
  bar.style.display="flex";
  bar.innerHTML = '<b>读取失败</b><span>原因：'+human+'　·　正在生成诊断日志…</span>'+
                  '<span id="diagfile" style="color:#a5772a"></span>'+
                  '<button id="opendiag" class="btn-ghost" style="height:28px">打开日志目录</button>';
  var od=document.getElementById("opendiag");
  if(od) od.onclick=function(){ fetch("/api/opendiag").catch(function(){}); };
  var tries=0;
  var timer=setInterval(function(){
    tries++;
    fetch("/api/state",{cache:"no-store"}).then(function(r){return r.json();}).then(function(d){
      var el=document.getElementById("diagfile");
      if(d&&d.diag&&el){ el.textContent="日志：" + d.diag; }
      if((d&&d.diag&&d.diag.indexOf("gen")<0&&el&&el.textContent)||tries>20){ clearInterval(timer); }
    }).catch(function(){});
  },1500);
}

document.getElementById("diagbtn").onclick=function(){
  var b=this; b.disabled=true; b.textContent="生成中…";
  fetch("/api/diag",{cache:"no-store"}).then(function(){
    setTimeout(function(){ b.disabled=false; b.textContent="诊断";
      fetch("/api/state",{cache:"no-store"}).then(function(r){return r.json();}).then(function(d){
        if(d&&d.diag) alert("诊断报告已生成：\n" + d.diag + "\n\n位置：data 目录");
      }); },2500);
  }).catch(function(){ b.disabled=false; b.textContent="诊断"; });
};
var ZS=1, TX=0, TY=0;
var MAPIMG=null, _rafQ=false;
function setMapImage(url){
  var im=new Image();
  im.onload=function(){ if(MAPIMG===im) drawMap(); };
  MAPIMG=im; im.src=url; drawMap();
}
function camRect(){
  var vp=document.getElementById("viewport");
  var vw=vp.clientWidth, vh=vp.clientHeight, side=Math.min(vw,vh);
  var cw=side*ZS;
  return {x:(vw-cw)/2+TX, y:(vh-cw)/2+TY, w:cw, h:cw, vw:vw, vh:vh, side:side};
}
function drawMap(){
  if(_rafQ) return; _rafQ=true;
  requestAnimationFrame(function(){ _rafQ=false; _paintMap(); });
}
function _paintMap(){
  var cv=document.getElementById("cv"), vp=document.getElementById("viewport");
  if(!cv||!vp) return;
  var dpr=window.devicePixelRatio||1;
  var w=vp.clientWidth, h=vp.clientHeight;
  var cw=Math.round(w*dpr), ch=Math.round(h*dpr);
  if(cv.width!==cw||cv.height!==ch){ cv.width=cw; cv.height=ch; }
  var ctx=cv.getContext("2d");
  ctx.setTransform(dpr,0,0,dpr,0,0);
  ctx.clearRect(0,0,w,h);
  if(!MAPIMG||!MAPIMG.complete||!MAPIMG.naturalWidth){
    ctx.fillStyle="#ece3cf"; ctx.fillRect(0,0,w,h); return;
  }
  var r=camRect();
  ctx.imageSmoothingEnabled=true;
  ctx.imageSmoothingQuality="high";
  ctx.drawImage(MAPIMG, r.x, r.y, r.w, r.h);
}
function applyZ(){
  var r=camRect(), b=document.getElementById("box");
  var ov=document.getElementById("ov");
  if(ov) ov.style.setProperty("--labfs", (26/ZS).toFixed(2)+"px");
  b.style.left=r.x+"px"; b.style.top=r.y+"px";
  b.style.width=r.w+"px"; b.style.height=r.h+"px";
  drawMap();
}
(function(){
  var vp=document.getElementById("viewport");
  vp.addEventListener("wheel", function(e){
    e.preventDefault();
    var b=document.getElementById("box");
    var r=b.getBoundingClientRect();
    var vr=vp.getBoundingClientRect();
    var fx=(e.clientX-r.left)/Math.max(1,r.width);
    var fy=(e.clientY-r.top)/Math.max(1,r.height);
    var cx=e.clientX-vr.left, cy=e.clientY-vr.top;
    var k=Math.exp(-e.deltaY*0.0012);
    var ns=Math.min(10, Math.max(0.5, ZS*k));
    var side=Math.min(vp.clientWidth, vp.clientHeight), nw=side*ns;
    TX = cx - fx*nw - (vp.clientWidth-nw)/2;
    TY = cy - fy*nw - (vp.clientHeight-nw)/2;
    ZS=ns; applyZ(); if(window.drawArrows) drawArrows();
  }, {passive:false});
  var drag=false, lx=0, ly=0;
  vp.addEventListener("mousedown", function(e){
    if(e.button!==0) return;
    drag=true; lx=e.clientX; ly=e.clientY; vp.style.cursor="grabbing";
  });
  window.addEventListener("mouseup", function(){ drag=false; vp.style.cursor="grab"; });
  window.addEventListener("mousemove", function(e){
    if(!drag) return;
    TX+=e.clientX-lx; TY+=e.clientY-ly;
    lx=e.clientX; ly=e.clientY; applyZ(); if(window.drawArrows) drawArrows();
  });
  vp.addEventListener("dblclick", function(){ ZS=1; TX=0; TY=0; applyZ(); });
})();

document.getElementById("fWild").onchange=applyFilters;
document.getElementById("fSpecial").onchange=applyFilters;
document.getElementById("hSpec").onchange=drawArrows;
document.getElementById("hUnl").onchange=drawArrows;
setInterval(function(){ fetch('/api/ping',{cache:'no-store'}).catch(function(){}); }, 5000);
document.addEventListener('visibilitychange', function(){ if(!document.hidden){ fetch('/api/ping',{cache:'no-store'}).catch(function(){}); } });
window.addEventListener('focus', function(){ fetch('/api/ping',{cache:'no-store'}).catch(function(){}); });
setInterval(function(){ fetch("/api/state",{cache:"no-store"}).then(function(r){return r.json();}).then(function(d){ var b=document.getElementById("elevbar"); if(!b) return; var e=String((d&&d.err)||""); var needAdmin = e.indexOf("access_denied")>=0; var realFail = needAdmin || e.indexOf("game_not_running")>=0 || e.indexOf("RuntimeError")>=0; if(needAdmin){ b.style.display="flex";   if(b.getAttribute("data-kind")!=="admin"){ b.setAttribute("data-kind","admin");     b.innerHTML = '<b>需要管理员权限</b><span>读取游戏内存需要比游戏更高的权限。点右边按钮会弹 UAC，点「是」即可。</span>'                  + '<button id="elevbtn" class="btn-primary" style="height:30px;padding:0 16px">以管理员重启</button>';     var eb=document.getElementById("elevbtn");     if(eb) eb.onclick=function(){ this.disabled=true; this.textContent="正在提权…";       fetch("/api/elevate",{cache:"no-store"}).then(function(){ setTimeout(function(){location.reload();},3000); }).catch(function(){location.reload();}); };   } } else if(realFail && d.diag){ b.style.display="flex";   if(b.getAttribute("data-kind")!=="fail"){ b.setAttribute("data-kind","fail");     b.innerHTML = '<b>读取失败</b><span>诊断日志已生成，把下面这个文件发给我即可。</span>'                  + '<span id="diagfile" style="color:#a5772a;font-weight:700"></span>'                  + '<button id="opendiag" class="btn-ghost" style="height:28px">打开日志目录</button>';     var od=document.getElementById("opendiag");     if(od) od.onclick=function(){ fetch("/api/opendiag").catch(function(){}); };   }   var el=document.getElementById("diagfile"); if(el) el.textContent = d.diag; } else { b.style.display="none"; b.setAttribute("data-kind",""); }}).catch(function(){}); }, 4000);
var _eb=document.getElementById("elevbtn");
if(_eb){ _eb.onclick=function(){ this.disabled=true; this.textContent="\u6b63\u5728\u63d0\u6743\u2026"; fetch("/api/elevate",{cache:"no-store"}).then(function(){ setTimeout(function(){ location.reload(); },3000); }).catch(function(){ location.reload(); }); }; }
// elevbar_js
setMapImage("/img/valley.webp");
applyZ();
setTimeout(function(){ applyZ(); }, 300);
tick();
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            return self._do_GET_inner()
        except Exception:
            import traceback as _tb
            try:
                with open(str(D("errlog.txt")), "a", encoding="utf-8") as _f:
                    _f.write("=== %s %s\n%s\n" % (time.strftime("%H:%M:%S"), self.path, _tb.format_exc()))
            except Exception:
                pass
            raise

    def _do_GET_inner(self):
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            return self._send(200, "text/html; charset=utf-8", HTML.encode("utf-8"))
        if p == "/api/reclone":
            try:
                K.cleanup_clones(threshold_mb=100)
                K.get_mem(force=True)
                STATE.update(mem=None, static=None, err=None, last_xy=None)
                ok = ensure_conn()
                return self._send(200, "application/json", json.dumps({"ok": ok, "err": STATE.get("err")}).encode())
            except Exception as e:
                return self._send(200, "application/json", json.dumps({"ok": False, "err": repr(e)}).encode())
        if p.startswith("/api/chest"):
            try:
                from urllib.parse import urlparse, parse_qs
                q = parse_qs(urlparse(self.path).query)
                cid = (q.get("id") or [""])[0]
                d = load_chest_state()
                if cid in d:
                    del d[cid]
                else:
                    d[cid] = 1
                save_chest_state(d)
                CHEST_TAKEN.clear(); CHEST_TAKEN.update(d)
                return self._send(200, "application/json", json.dumps({"ok": True, "taken": cid in d}).encode())
            except Exception as e:
                return self._send(200, "application/json", json.dumps({"ok": False, "err": repr(e)}).encode())
        if p == "/api/selftest":
            import traceback as _tb
            out = {}
            try:
                import ctypes as _ct
                out["app"] = "kibo-v3-fixed"
                out["admin"] = bool(_ct.windll.shell32.IsUserAnAdmin())
                out["assets"] = str(ASSET_DIR)
                out["data"] = str(DATA_DIR)
                out["tables_ok"] = (ASSET_DIR / "tables" / "world_area.json").exists()
                out["pids"] = game_pids()
                m = K.snapshot()
                out["pid"] = m.pid
                out["regions"] = len(m.regions())
                st = cached_static()
                out["static"] = st
                out["type"] = m.typename(m.u64(st + 0xA0)) if st else None
                K.close_mem(m)
            except Exception:
                out["error"] = _tb.format_exc()
            return self._send(200, "application/json", json.dumps(out, default=str).encode())
        if p == "/api/win":
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            op = (q.get("op") or [""])[0]
            val = (q.get("v") or ["1"])[0]
            out = {"ok": False, "op": op}
            if WIN_HOOK is not None:
                try:
                    if op == "top":
                        out["on_top"] = bool(WIN_HOOK.toggle_top(val not in ("0", "false", "")))
                        out["ok"] = True
                    elif op == "alpha":
                        out["ok"] = bool(WIN_HOOK.set_opacity(float(val)))
                    elif op == "restore":
                        out["ok"] = bool(WIN_HOOK.show_normal())
                except Exception as e:
                    out["err"] = repr(e)
            return self._send(200, "application/json", json.dumps(out).encode())
        if p == "/api/elevate":
            ok = False
            if WIN_HOOK is not None and hasattr(WIN_HOOK, "elevate"):
                try:
                    ok = bool(WIN_HOOK.elevate())
                except Exception:
                    ok = False
            return self._send(200, "application/json", json.dumps({"ok": ok}).encode())
        if p == "/api/diag":
            auto_diag("manual", force=True)
            return self._send(200, "application/json", b'{"ok":true}')
        if p == "/api/opendiag":
            try:
                os.startfile(str(DATA_DIR))
            except Exception:
                pass
            return self._send(200, "application/json", b'{"ok":true}')
        if p == "/api/ping":
            STATE["ping"] = time.time()
            return self._send(200, "application/json", b'{"ok":true}')
        if p == "/api/quit":
            self._send(200, "application/json", b'{"ok":true}')
            if WIN_HOOK is not None and hasattr(WIN_HOOK, "shutdown"):
                try:
                    WIN_HOOK.shutdown()
                except Exception:
                    pass
            import threading as _t, os as _o
            _t.Timer(0.3, lambda: _o._exit(0)).start()
            return
        if p == "/api/refresh":
            try:
                d = get_state()
                STATE["snap"] = (time.time(), d)
                if not d.get("ok"):
                    auto_diag("fail")
                return self._send(200, "application/json", json.dumps({"ok": d.get("ok"), "err": d.get("err")}).encode())
            except Exception as e:
                return self._send(200, "application/json", json.dumps({"ok": False, "err": repr(e)}).encode())
        if p in ("/api/state", "/api/special"):
            d = get_state_cached()
            d["win"] = WIN_HOOK is not None
            d["diag"] = STATE.get("diag")
            return self._send(200, "application/json; charset=utf-8", json.dumps(d, ensure_ascii=False).encode("utf-8"))
        if p == "/img/valley_baked.webp":
            f = A("valley.webp")
            return self._send(200, "image/webp", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        if p == "/img/city_baked.webp":
            f = A("city.webp")
            return self._send(200, "image/webp", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        if p == "/img/valley_8k.webp":
            f = A("valley_8k.webp")
            return self._send(200, "image/webp", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        if p == "/img/city_8k.webp":
            f = A("city_8k.webp")
            return self._send(200, "image/webp", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        if p == "/favicon.png":
            f = A("favicon.png")
            return self._send(200, "image/png", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        if p == "/img/valley.webp":
            f = A("valley.webp")
            return self._send(200, "image/webp", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        if p == "/img/mask_valley.png":
            f = A("valley.webp")
            return self._send(200, "image/png", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        if p == "/img/mask_city.png":
            f = A("city.webp")
            return self._send(200, "image/png", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        if p == "/img/city.webp":
            f = A("city.webp")
            return self._send(200, "image/webp", f.read_bytes()) if f.exists() else self._send(404, "text/plain", b"no")
        return self._send(404, "text/plain", b"not found")


def main():
    global MOCK
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--snap", type=int, default=20, help="快照间隔秒")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()
    global SNAP_INTERVAL
    MOCK = args.mock
    SNAP_INTERVAL = args.snap
    load_areas()
    load_totals()
    load_mapdata()
    print("静态点位: %s" % {k: len(v) for k, v in MAPDATA.items()}, flush=True)
    try:
        _killed = K.cleanup_clones(threshold_mb=100)
        if _killed:
            print("已清理 %d 个旧克隆进程: %s" % (len(_killed), _killed), flush=True)
    except Exception as _e:
        print("清理克隆失败 %r" % _e, flush=True)
    load_landmarks()
    load_blocks()
    print("地标: %d 个" % len(LM_ALL), flush=True)
    print("区块: 山谷 %d 个 / 城邦 %d 个" % (len(AREAS["100"]), len(AREAS["101"])), flush=True)
    url = "http://127.0.0.1:%d/" % args.port
    print("页面: %s   (Ctrl+C 停止)" % url, flush=True)
    if not args.no_open:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    ExclusiveHTTPServer(("127.0.0.1", args.port), H).serve_forever()


if __name__ == "__main__":
    main()
