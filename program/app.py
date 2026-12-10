# -*- coding: utf-8 -*-
"""app.py -- 蓝色星原 奇波地图（双击即用，无 GUI）"""
import sys, os, threading, time, socket, webbrowser, pathlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import core_server as S


def pick_port(start=8770):
    for p in range(start, start + 30):
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
    return start


def run_server(port):
    from http.server import ThreadingHTTPServer
    S.load_areas(); S.load_totals(); S.load_mapdata(); S.load_landmarks(); S.load_blocks()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), S.H)
    httpd.serve_forever()


def selftest():
    import traceback
    print("assets:", getattr(S, "ASSET_DIR", "?"))
    print("data:", getattr(S, "DATA_DIR", "?"))
    try:
        import subprocess
        _r = subprocess.run(["tasklist", "/fo", "csv", "/nh", "/fi", "IMAGENAME eq AzurPromilia.exe"],
                            capture_output=True, text=True, encoding="gbk", errors="replace")
        print("raw_tasklist rc=%s err=%s out=%r" % (_r.returncode, _r.stderr[:120] if _r.stderr else "", _r.stdout[:300]))
    except Exception:
        traceback.print_exc()
    try:
        import subprocess, ctypes
        _r2 = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, encoding="gbk", errors="replace")
        _lines = _r2.stdout.splitlines()
        print("raw_tasklist2 lines=%d azur_hits=%d" % (len(_lines), sum(1 for l in _lines if "Azur" in l)))
        print("   sample:", _lines[:2])
        # 当前进程完整性
        adv = ctypes.windll.advapi32; k32 = ctypes.windll.kernel32
        tok = ctypes.c_void_p(); adv.OpenProcessToken(k32.GetCurrentProcess(), 0x8, ctypes.byref(tok))
        buf = ctypes.create_string_buffer(64); sz = ctypes.c_ulong(64)
        adv.GetTokenInformation(tok, 25, buf, 64, ctypes.byref(sz))
        print("   integrity_rid:", ctypes.cast(buf, ctypes.POINTER(ctypes.c_uint))[0] if sz.value else "?")
    except Exception:
        traceback.print_exc()
    try:
        print("pids:", S.game_pids())
    except Exception:
        traceback.print_exc()
    try:
        m = S.K.snapshot()
        print("pid:", m.pid, "regions:", len(m.regions()))
        st = S.cached_static()
        print("static:", hex(st) if st else None, "type:", m.typename(m.u64(st + 0xA0)) if st else None)
        S.K.close_mem(m)
    except Exception:
        traceback.print_exc()
    try:
        print("species:", len(S.K.build_species()[0]))
    except Exception:
        traceback.print_exc()


def main():
    if "--selftest" in sys.argv:
        return selftest()
    port = pick_port()
    threading.Thread(target=run_server, args=(port,), daemon=True).start()
    url = "http://127.0.0.1:%d/" % port
    time.sleep(1.2)
    try:
        webbrowser.open(url)
    except Exception:
        pass
    print("奇波地图已启动: %s  (关闭窗口即退出)" % url, flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
