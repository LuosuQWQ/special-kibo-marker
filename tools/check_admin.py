# -*- coding: utf-8 -*-
"""check_admin.py - 新机器上一键确认：管理员 / 游戏进程 / 克隆 / 静态地址"""
import ctypes, sys, pathlib

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "program"))

def line(tag, msg):
    print("%-6s %s" % (tag, msg), flush=True)

def main():
    admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    line("[ OK ]" if admin else "[FAIL]", "管理员权限: %s" % admin)
    if not admin:
        line("[HINT]", "右键 check_admin.bat 选 以管理员身份运行；或双击 安装.bat 走自动提权")
        return 1
    try:
        import core_mem as K
        pids = K.list_game_pids()
        line("[ OK ]" if pids else "[FAIL]", "游戏进程: %s" % pids)
        if not pids:
            line("[HINT]", "先启动游戏并进入大世界")
            return 1
        m = K.snapshot(pids[0])
        try:
            line("[ OK ]" if m.clone else "[WARN]", "克隆进程: %s" % bool(m.clone))
            ok = bool(m.rd(0x10000, 4))
            line("[ OK ]" if ok else "[FAIL]", "内存读取: %s" % ok)
            if not ok:
                line("[HINT]", "ACE 可能处于防护状态，重启游戏后再试")
                return 1
        finally:
            K.close_mem(m)
        import core_locate
        st = core_locate.locate()
        line("[ OK ]" if st else "[FAIL]", "AzurWorld.static_fields: %s" % (hex(st) if st else "0x0"))
        return 0 if st else 1
    except Exception as e:
        line("[FAIL]", "异常: %r" % (e,))
        return 1

if __name__ == "__main__":
    sys.exit(main())
