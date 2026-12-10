# -*- coding: utf-8 -*-
"""make_shortcut.py - 在本机生成可用的快捷方式（路径按当前目录计算）"""
import os, pathlib, subprocess, sys

here = pathlib.Path(__file__).resolve().parent.parent      # kibo_app 根目录
target = here / "特殊奇波标记.lnk"
gui = None
ico = here / "program" / "app.ico"

# 优先用随包的 runtime，其次当前 Python
rt = here / "runtime" / "pythonw.exe"
if rt.exists():
    pyw = rt
    entry = here / "program" / "app_exe.py"
else:
    pyw = pathlib.Path(sys.executable).with_name("pythonw.exe")
    entry = here / "program" / "app_gui.py"
    if not pyw.exists():
        print("没有 runtime 也没有 pythonw.exe，无法生成快捷方式")
        sys.exit(1)

ps = (
    "$ws=New-Object -ComObject WScript.Shell;"
    "$l=$ws.CreateShortcut('%s');"
    "$l.TargetPath='%s';"
    "$l.Arguments='\"%s\"';"
    "$l.WorkingDirectory='%s';"
    "$l.IconLocation='%s,0';"
    "$l.WindowStyle=1;"
    "$l.Description='特殊奇波标记';"
    "$l.Save();"
) % (target, pyw, entry, here, ico)

r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
if r.returncode != 0:
    print("生成失败:", r.stderr[:300])
    sys.exit(1)
print("快捷方式已生成:", target)
