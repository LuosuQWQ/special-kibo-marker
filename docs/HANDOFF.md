# 特殊奇波标记 · 交接文档（给另一台机器上的 DSH）

> 本文档由原机器上的会话整理，用于让另一台机器上的 DSH 接手排查
> "无法正常读取游戏内存" 的问题。

---

## 一、这个东西是什么

《蓝色星原：旅谣》(AzurPromilia) 的本地读内存工具，作用是：
把游戏内存里**已经加载的奇波群**读出来，按世界坐标画到一张 8192 的地图上，
用来查漏补缺（哪些刷新点还没走到过）。

只读，不写游戏内存，不注入。

组成：

```
HTTP 服务 (core_server.py)  ──►  内嵌网页（HTML+Canvas）
        │
        └─► 内存层 (core_mem.py) ──► 克隆游戏进程读快照
        └─► 静态定位 (core_locate.py) ──► 扫描 GameAssembly 找 AzurWorld 静态地址
```

---

## 二、目录结构

```
kibo_app/
├─ 安装.bat                 纯 ASCII，调用 runtime\python.exe tools\setup.py
├─ README.md
├─ runtime/                 内置 Python 3.14.7 64位（embeddable，免安装）
├─ program/
│   ├─ app_exe.py           便携模式入口：起服务 + 选窗口方式
│   ├─ app_gui.py           pywebview 原生窗口入口（需完整 Python）
│   ├─ app.py               浏览器模式入口
│   ├─ core_server.py       HTTP 服务 + 全部前端（HTML/CSS/JS 内嵌在字符串里）
│   ├─ core_mem.py          内存读取核心
│   └─ core_locate.py       静态地址定位
├─ assets/
│   ├─ valley.webp/valley_8k.webp     山谷底图 4096 / 8192
│   ├─ city.webp/city_8k.webp         城邦底图 4096 / 8192
│   ├─ map_data.json                  点位表（山谷 552、城邦 729）
│   ├─ world_markers.json             地标
│   └─ tables/                        游戏配表（world_area / enemy_pack / world_enemy_group / pet / enemy）
├─ data/                    运行时缓存（azur_static_cache.json、area_seen.json、app.log、errlog.txt）
└─ tools/
    ├─ setup.py             自动检测/安装/启动
    ├─ make_shortcut.py     生成快捷方式
    └─ browser-mode.bat     排错用（浏览器模式）
```

---

## 三、内存读取原理（关键，接手必读）

### 3.1 静态地址定位

游戏是 IL2CPP。目标：找到 `AzurWorld` 的 `static_fields`。

扫描 `GameAssembly.dll` 的 `.text` 段，找这个指令模式：

```
48 8B 05 ?? ?? ?? ??      mov rax, [rip+disp]
48 8B 80 B8 00 00 00      mov rax, [rax+0xB8]
```

即 "取某个类的 klass，再取 static_fields(+0xB8)"。共约 854 处命中，
逐个验证 `static_fields + 0xA0` 指向的对象类型名是否为 `WorldMapMgr`，命中即为正确地址。

- 类结构：`klass = u64(obj + 0)`，`static_fields = u64(klass + 0xB8)`
- 耗时约 0.8 秒
- 结果缓存到 `data/azur_static_cache.json`：`{"pid":…, "static":…, "cls":…, "ts":…}`

### 3.2 必须克隆进程（重要）

ACE 反作弊会拦截对**活进程**的 `ReadProcessMemory`（返回 err=5），
甚至同值 `WriteProcessMemory` 也被拒。

所以流程是：**每次读取都 `NtCreateProcessEx` 克隆一份快照 → 读 → `TerminateProcess` 销毁**。

- 克隆拿到的是 **COW 快照，不是实时数据**，所以每次刷新都要重新克隆
- 克隆开销实测 627 / 935 / 1282 ms
- 克隆失败（返回 `0xC000009A`）说明 ACE 进入防护状态 → **必须重启游戏**才能恢复

### 3.3 关键数据结构

| 内容 | 位置 |
|---|---|
| 组中心坐标 | `EnemyGroupUnit + 0xA0`（Vector3：x, height, z） |
| 组信息 | `WorldEnemyGroup + 0x5C` |
| 字典遍历 | entries 数组长度在 `d2[0x18]`（**不是 0x48**，早期踩过坑） |
| AOI 缩放 | `WorldAOIMgr.static_fields + 0x00`（float，默认 1.0） |

### 3.4 已验证的刷怪规律（实测，不是猜的）

- 奇波群在玩家 **41~84 米（中位 67 米）** 时加载，对应 `AOIQualityData.visibleRange = 70~80`（单位是米）
- **加载后永不卸载**：跑到 700 米外仍驻留内存，全程 0 次移除
- 因此"已加载"≈"曾经靠近过"，这就是查漏补缺的依据

### 3.5 坐标 → 像素换算

```
山谷(100000)： px = (x + 1039) * 3.900952 ， py = (1006 - z) * 3.900952   → 8192 空间
城邦(101000)： px = (x + 650)  * 3.2768   ， py = (1850 - z) * 3.2768     → 8192 空间
网页里统一除以 4，落在 2048 的 SVG viewBox 里
```

数据校验结论：`map_data.json` 与内存实测 1:1 吻合
（370 个组 ↔ 370 个点位，中位误差 0.0 m，98% 在 5 m 内），**点位表可信**。

---

## 四、前端要点（改 UI 时注意）

- 地图用 **canvas 绘制**（不是 `<img>` + CSS transform，那样放大必糊）：
  每次缩放/平移都从 8192 原图按屏幕分辨率重新 `drawImage`
- 相机状态：`ZS`（缩放）、`TX/TY`（偏移），`camRect()` 计算等比正方形区域
- 标记点用 **百分比定位**挂在 `#box` 上，所以 `#box` 的尺寸必须与 canvas 绘制的图片区域一致
  （窗口 resize 时必须调 `applyZ()`，否则标记与地图脱节 —— 已修）
- 点位只有两态：`m.loaded` 为真画红色 `#e0605c`，否则灰色 `#aab2c2`
- 窗口控制：`/api/win?op=top|alpha|restore`，由 `S.WIN_HOOK`（app_gui/app_exe 里的 Api 对象）实现

---

## 五、已踩过的坑（别再踩）

| 现象 | 原因 | 处理 |
|---|---|---|
| 组数一直是 0 | 字典长度读错偏移 | entries 长度在 `d2[0x18]` |
| 数据 18 秒不变 | 克隆是 COW 快照 | 每次读都重新克隆 |
| `ReadProcessMemory` err=5 | ACE 拦活进程 | 必须克隆 |
| 克隆返回 `0xC000009A` | ACE 防护被触发 | 重启游戏 |
| 批量扫描后读不到 | 同上 | 重启游戏 |
| 打包 exe 后只能看到 33 个进程、拉不起子进程 | **DSH 沙箱**：令牌降级(Low 完整性)+Job，不是签名问题 | 在沙箱外运行（普通终端/计划任务） |
| pywebview 打包后 `Failed to resolve Python.Runtime.Loader` | pythonnet 依赖没打进便携包；netfx 缺 .NET Framework 侧运行时 | 用完整 Python，或改 coreclr + 装 .NET |
| Edge/Chrome `--app` 白屏，标题变成 `127.0.0.1_/` | 沙箱内 spawn 浏览器崩溃（`0x80000003`） | 沙箱外启动；或加 `--no-proxy-server` |
| `.bat` 里写中文后执行报"不是内部或外部命令" | cmd 用 GBK 读 UTF-8 文件 | **.bat 必须纯 ASCII**，中文交给 Python 输出 |

---

## 六、当前故障：另一台机器读不到内存

### 6.1 请先收集这些信息

在那台机器上，进入 `kibo_app` 目录，依次执行：

```bat
rem 1) 运行时是否可用
runtime\python.exe -V

rem 2) 能不能找到游戏进程
runtime\python.exe -c "import sys;sys.path.insert(0,'program');import core_mem as K;print('pids:',K.list_game_pids())"

rem 3) 克隆是否成功（最关键）
runtime\python.exe -c "import sys;sys.path.insert(0,'program');import core_mem as K;m=K.snapshot();print('clone:',bool(m.clone),'pid:',m.pid);print('read:',bool(m.rd(0x10000,4)))"

rem 4) 静态地址能否定位
runtime\python.exe -c "import sys;sys.path.insert(0,'program');import core_locate;print('static:',hex(core_locate.locate() or 0))"
```

### 6.2 对照表

| 输出 | 结论 | 下一步 |
|---|---|---|
| `pids: []` | 看不到游戏进程 | 游戏没开 / 32 位 Python / 权限不足 |
| `pids: [1234]` 但 `clone: False` | ACE 拦截克隆 | 重启游戏；确认以管理员运行；确认杀软没拦 |
| `clone: True` 但 `read: False` | 克隆成功但读不到 | 记录 `ctypes.get_last_error()`，可能是镜像基址取错 |
| `static: 0x0` | 静态定位失败 | GameAssembly.dll 版本不匹配 / 路径没找到 |
| 全绿但页面无数据 | 服务层问题 | 看 `data\errlog.txt`、`data\app.log` |

### 6.3 其它要确认的

1. **Python 位数**：必须是 64 位（`runtime\python.exe -c "import struct;print(struct.calcsize('P')*8)"` 应输出 64）
2. **权限**：游戏以管理员运行时，工具也必须是管理员（右键 → 以管理员身份运行）
3. **游戏版本**：`assets\tables` 里的配表是原机器的版本，版本差异会导致点位对不上（但不会导致读不到内存）
4. **ACE**：如果 `NtCreateProcessEx` 报 `0xC000009A`，这是 ACE 的已知行为，只能重启游戏

### 6.4 日志位置

```
data\setup.log     安装过程
data\app.log       启动/窗口过程
data\errlog.txt    HTTP 请求异常堆栈（core_server 里捕获的）
data\azur_static_cache.json   静态地址缓存（换机器要删，会自动重建）
```

---

## 七、给接手 DSH 的建议

1. **先跑 6.1 的四条命令**，拿到实际输出再动手，不要猜。
2. 如果 `list_game_pids()` 返回空，先检查是不是 DSH 自己的沙箱导致的
   （`whoami /groups | findstr /i mandatory` 看到 Low 就是；或者检查进程是否在 Job 里）。
   这种限制下 `OpenProcess` 大面积失败，表现就是"看不到进程"。
3. 修代码时优先看 `core_mem.py` 的 `Mem` 类：
   `list_game_pids()` → `snapshot()` → `regions()` → `rd()` → `close_mem()`。
4. 不要把 `.bat` 写成含中文；不要把地图换回 `<img>`+transform。
5. 改完 UI 记得：resize 要调 `applyZ()`，否则标记和地图会脱节。

---

## 八、图片来源与素材

- 应用图标：官方互动地图站的角色立绘 `https://azurpromilia.org/assets/map/kibo-500043.webp`（小浮蝶）
- 底图：游戏内地图导出，8192×8192，压成 WebP q90
- 配表：游戏资源包提取（AKPK 容器，目前只能解出部分 UnityFS bundle）

---

（本文档由原机器会话整理，2026-12-09）


---

## 九、本机接手记录（2026-12-09，另一台机器）

### 9.1 实测结论

- `list_game_pids()` 正常返回 `[14452]`
- 普通权限下 `snapshot()`：`clone False / read False / GetLastError=6`
- 普通权限下 `OpenProcess` 只有 `QUERY_LIMITED_INFORMATION(0x1000)` 成功，
  `PROCESS_CREATE_PROCESS(0x80)`、`VM_READ(0x10)`、`0x1F0FFF` 全部 `err=5`
- 以管理员身份运行后：`clone True / read True / NtCreateProcessEx status 0x0`
- 静态定位正常：`static=0x12e46ba80`，`WorldMapMgr` 校验通过
- `/api/refresh` 返回 `ok:true`，地图正常渲染

### 9.2 本机发现的两个真实 bug

1. **没有提权**：ACE 对普通权限进程剥离了除 QUERY_LIMITED 外的所有权限，
   旧代码静默回退到无效句柄，表现就是读不到内存。
2. **`core_locate._game_dir()` 依赖 wmic**：本机 `wmic process ... get ExecutablePath`
   返回空字符串，导致 `_game_dir()` 返回 `.`，`GameAssembly.dll` 找不到，静态地址恒为 0。

### 9.3 已改文件

- `program/app_exe.py`
  - 启动时 `IsUserAnAdmin()` 检查，非管理员用 `ShellExecuteW("runas")` 自我提权重启
  - 支持 `KIBO_PORT`、`KIBO_NO_BROWSER` 调试环境变量
- `tools/setup.py`
  - 安装/启动前同样自动提权
  - `find_game()` 改用 `EnumProcesses + QueryFullProcessImageNameW`，wmic 仅兜底
- `program/core_locate.py`
  - `_game_dir()` 改用 `QueryFullProcessImageNameW` 从游戏 PID 取路径，wmic 仅兜底
- `program/core_mem.py`
  - 打不开进程时抛 `access_denied_need_admin`，不再静默返回坏快照

### 9.4 验证命令（管理员 PowerShell）

```bat
runtime\python.exe -c "import sys;sys.path.insert(0,'program');import core_mem as K;m=K.snapshot();print('clone',bool(m.clone),'read',bool(m.rd(0x10000,4)))"
runtime\python.exe -c "import sys;sys.path.insert(0,'program');import core_locate;print(hex(core_locate.locate() or 0))"
```


### 9.5 追加：多实例抢 8770 端口（19:23 实测）

本机同时残留了 5 个 pythonw 实例，`netstat -ano` 显示 5 个进程都监听 `127.0.0.1:8770`
（Python HTTPServer 默认 `SO_REUSEADDR`，Windows 允许重复绑定）。
浏览器随机连到旧 v2 进程，而旧进程是非管理员、`regions=0`，所以页面一直提示读不到内存。

修复：

- `core_server.py` 新增 `ExclusiveHTTPServer(allow_reuse_address=False)`，禁止端口重复绑定
- `app_exe.py` 启动前探测端口，8770 被占用就自动换 8771/8772...
- `core_server.py` 的 `/api/selftest` 增加 `"app": "kibo-v3-fixed"` 用于辨新旧
- 已清理本机 5 个残留实例，新实例独占 8770，`/api/refresh` 返回 `ok:true`
