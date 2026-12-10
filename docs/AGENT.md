# AGENT.md — 给 AI 助手的维护指南

这份文档写给接手本项目的 AI 助手（也包括人类维护者）。
目标：让你在**不破坏现有行为**的前提下修改代码。

---

## 0. 先跑起来，再改代码

```bat
rem 安装（会自动检测、生成快捷方式、启动）
安装.bat

rem 只起服务、不开窗口（调试用）
set KIBO_NO_BROWSER=1
runtime\python.exe program\app_exe.py
```

服务地址 `http://127.0.0.1:8770/`（端口被占会自动顺延，看 `data\app.log`）。

**改任何东西之前，先确认这四条能跑通**：

```bat
runtime\python.exe program\diag_elev.py
curl http://127.0.0.1:8770/api/state
curl http://127.0.0.1:8770/api/refresh
curl http://127.0.0.1:8770/api/quit
```

---

## 1. 代码地图

| 文件 | 职责 | 改动风险 |
|---|---|---|
| `program/core_mem.py` | 内存读取：进程枚举、克隆、快照读、扫描 | **高**（偏移写错就全废） |
| `program/core_locate.py` | 静态地址定位（扫 GameAssembly） | **高** |
| `program/core_server.py` | HTTP 服务 + **整个前端**（HTML/CSS/JS 都在一个大字符串里） | 中 |
| `program/app_exe.py` | 便携模式入口：提权、起服务、开窗口、生命周期 | 中 |
| `program/app_gui.py` | pywebview 原生窗口入口（需要完整 Python） | 低 |
| `program/app.py` | 纯浏览器模式入口 | 低 |
| `tools/setup.py` | 安装流程 | 低 |
| `tools/make_shortcut.py` | 生成快捷方式 | 低 |

前端代码**全部内嵌在 `core_server.py` 的 `HTML = """..."""` 里**，
没有独立文件，改 UI 直接在那一大段里改。

---

## 2. 不可破坏的约定

### 2.1 内存层

- `Mem.__init__` 必须**克隆**进程（`NtCreateProcessEx`），不能直接读活进程 —— ACE 会拦
- 每次读取都要新克隆 + 读完 `close_mem()`，**不能复用快照**（COW 快照不是实时的）
- 字典 entries 数组长度在 `d2[0x18]`，**不是 0x48**（历史坑）
- 组坐标在 `EnemyGroupUnit + 0xA0`
- 定位特征码：`48 8B 05 ?? ?? ?? ?? 48 8B 80 B8 00 00 00`，验证 `static + 0xA0 → WorldMapMgr`
- 找不到游戏 → 抛 `RuntimeError("game_not_running")`；权限不足 → `RuntimeError("access_denied_need_admin")`
  （这两个字符串会被上层识别，别改名）

### 2.2 前端

- 地图必须用 **canvas** 绘制。**不要**换回 `<img>` + CSS `transform: scale()` —— 那样放大必糊
- 相机状态 `ZS / TX / TY`；`camRect()` 算出等比正方形区域
- 标记点用百分比挂在 `#box` 上，**`#box` 的尺寸必须和 canvas 绘制的图片区域一致**
- **窗口 resize 时必须调用 `applyZ()`**，否则标记和地图脱节（历史 bug）
- 点位只有两态：`m.loaded` → 红 `#e0605c`，否则灰 `#aab2c2`。不要重新引入第三态
- 窗口控制走 `/api/win?op=top|alpha|restore`，实现在 `WIN_HOOK`（`Api` 对象）

### 2.3 生命周期

- 关窗 → `watch_life()` 检测窗口消失 → `os._exit(0)`
- 页面每 5 秒 `/api/ping`；**只有在没找到自己窗口（浏览器标签兜底）时**才用 180 秒心跳超时判死。
  有窗口时一律靠「窗口消失」判断，绝不能用心跳杀——Chrome 会把后台窗口定时器限流到约 1 次/分钟，
  45 秒判死会把正在挂机看图的用户误杀（v1.0 真实事故）
- `/api/quit` → 先 `WIN_HOOK.shutdown()`（关窗口）→ 再 `os._exit(0)`
- 改动这些逻辑后，务必测「启动→退出→查残留进程」

### 2.4 编码

- **`.bat` 文件必须是纯 ASCII**。中文会让 cmd 按 GBK 读 UTF-8 而乱码，
  报「不是内部或外部命令」，这是踩过的坑。中文提示一律交给 Python 输出
- Python 侧用 UTF-8；无控制台（pythonw）时 `sys.stdout` 是 `None`，
  `reconfigure` 必须 try/except

---

## 3. 权限

- 默认**不提权**（避免无谓 UAC）
- 只在检测到 `access_denied_need_admin` 时才提示用户提权
- 提权用 `ShellExecuteW(None, "runas", sys.executable, argv, cwd, 1)`
- **`rc == 1223` 是用户点了「否」，`rc == 5` 是被拒绝，这两个必须先判断**，
  否则 `rc > 32` 会把取消当成成功，导致静默退出（历史 bug）
- 提权后原进程 `os._exit(0)`，新实例用 `pick_port()` 重新选端口

---

## 4. 常见故障 → 定位

| 现象 | 先看这个 |
|---|---|
| 读不到数据 | `runtime\python.exe program\diag_elev.py` |
| 窗口不弹 | `data\app.log`（记录了 pywebview / 浏览器 / 兜底 哪条路） |
| 端口冲突 | 日志里的 `port %s busy -> using %s` |
| 退出后残留 | `data\app.log` 是否出现 `window closed -> exit` / `no heartbeat` |
| HTTP 报错 | `data\errlog.txt`（每请求的 traceback） |

> 完整的排障流程见 **第 9 节：检修手册**。

---

## 5. 改动后的验收清单

改完必须自己跑一遍：

1. `安装.bat` → 能生成快捷方式、能启动
2. 页面 200，标题是「特殊奇波标记」
3. 游戏开着时点「读取」→ 有点位（没游戏时至少不崩，报「游戏未运行」）
4. 缩放 3 倍 → 地图清晰，标记跟着地图走
5. 拉伸窗口 → 标记不脱节
6. 点「退出」→ 任务管理器里没有残留 `pythonw.exe`
7. 关窗口 → 4 秒内进程消失

---

## 6. 不要做的事

- 不要把 `assets/tables` 之外的配表路径写死
- 不要把地图换回 `<img>`
- 不要给 `.bat` 写中文
- 不要在每次请求里重新定位静态地址（0.8 秒，太重；走缓存）
- 不要为了「看起来功能多」重新引入第三态点位、子块进度、地标列表（都被用户明确要求删过）
- 不要把 exe 打包当成可行方案：未签名 exe 在受限环境会被隔离（枚举不到进程、拉不起子进程），
  这个项目是**脚本 + 内置运行时**形态

---

## 7. 用户偏好（很重要）

这个项目的 UI 是用户一点点调出来的，**改动前先确认需求**：

- 界面要「像正常软件」：纸感配色、烫金点缀、衬线标题
- 不要实时轮询（只手动「读取」）
- 提示文字越少越好，不要写 ID、不要长句说明
- 点位只要两态，颜色少、干净
- 箭头只画给「未加载」的点，按离玩家距离排序
- 地图要清晰（8192 原画 + canvas）

---

## 8. 诊断与排障设施

| 设施 | 位置 | 说明 |
|---|---|---|
| 诊断报告 | `program/diag_report.py` | `make_report(tag)` 返回路径；含克隆测试、权限、日志尾部 |
| 自动诊断 | `core_server.auto_diag()` | `/api/refresh` 失败时自动触发，60 秒内只生成一次 |
| 克隆日志 | `core_mem.memlog()` | 每次新建 `Mem` 写一行到 `data/mem.log`，含 NTSTATUS 与耗时 |
| 手动入口 | 页面「诊断」按钮 → `/api/diag`；`tools/diagnose.bat` | |
| 打开目录 | `/api/opendiag` | |

**改动内存层时务必保留 `memlog()` 调用**——"跑着跑着读不到"这类间歇性故障，
只能靠这份带时间戳的克隆记录定位（看 FAIL 出现的时刻，对照 `errlog.txt`）。

`NtCreateProcessEx` 的返回值必须记录下来（`self.clone_status`），
不能像早期版本那样忽略返回值直接回退到原始句柄——那样失败时没有任何线索。

---

## 9. 检修手册（读不到内存 / 读取失败 / 各种异常）

这一节是**排障的操作手册**，不是背景知识。遇到问题按顺序走，不要凭感觉改代码。

### 9.1 可用工具

#### 内置（优先用，都在 `program/` 下）

| 工具 | 命令 | 用途 |
|---|---|---|
| 诊断报告 | `runtime\python.exe program\diag_report.py` | **首选**。一次性采集权限/进程/克隆/定位/日志，出 `data\diag_*.txt` |
| 权限诊断 | `runtime\python.exe program\diag_elev.py` | 只看权限和完整性级别，判断要不要提权 |
| 数据源探针 | `runtime\python.exe program\probe_source.py [--x X --z Z]` | 查某个坐标是否存在于内存（判断数据源） |
| 接口探测 | `curl.exe http://127.0.0.1:8770/api/state` | 看服务端状态，不用开界面 |
| 只起服务不开窗 | `set KIBO_NO_BROWSER=1` 再跑 `app_exe.py` | 调试用，避免窗口干扰 |

#### 系统自带

| 工具 | 用途 |
|---|---|
| `curl.exe` | 探接口（Win10+ 自带） |
| 任务管理器 / `Get-Process` | 看进程存活、内存占用 |
| Process Explorer | 看进程**完整性级别**、是否在 Job 里、句柄 |
| 浏览器 F12 | 页面 JS 报错（直接用浏览器打开 `http://127.0.0.1:8770/`） |
| 事件查看器 | 程序崩溃、ACE 拦截的系统日志 |

> ⚠ 不要用 Cheat Engine / 通用内存扫描器去"帮用户看"。
> 这类操作会触发 ACE 的防护，导致之后连克隆都被拒，反而制造新故障。

---

### 9.2 日志地图（先看日志，再改代码）

| 文件 | 写入者 | 关键内容 |
|---|---|---|
| `data\mem.log` | `core_mem.memlog()` | **每次克隆一行**：`HH:MM:SS pid=.. clone=OK/FAIL status=0x.. raw=.. q=.. 837ms` |
| `data\app.log` | `app_exe.log()` | 启动、提权、窗口、端口、退出 |
| `data\errlog.txt` | `core_server` 的 `do_GET` 包装 | 每个失败的 HTTP 请求的完整 traceback |
| `data\setup.log` | `tools/setup.py` | 安装过程 |
| `data\diag_*.txt` | `diag_report.py` | 完整诊断快照 |
| `data\area_seen.json` | 服务端 | 已访问过的子块（现在不参与判定，可删） |

#### 读 `mem.log` 的姿势

这是排"跑着跑着读不到"的**唯一有效线索**。正常长这样：

```
22:48:01 pid=24456 clone=OK   status=0x0        raw=True q=True 837ms
22:49:12 pid=24456 clone=OK   status=0x0        raw=True q=True 812ms
22:51:30 pid=24456 clone=FAIL status=0xC000009A raw=True q=True 3ms
         ↑ 从这一行开始坏
```

`status` 对照表：

| NTSTATUS | 含义 | 处理 |
|---|---|---|
| `0x0` | 成功 | — |
| `0xC000009A` | STATUS_INSUFFICIENT_RESOURCES | ACE 拦截或内存不足 → **重启游戏** |
| `0xC0000022` | STATUS_ACCESS_DENIED | 权限不足 → 提权 / 检查游戏完整性级别 |
| `0xC000010A` | STATUS_PROCESS_IS_TERMINATING | 游戏正在退出，正常现象 |
| 其它非 0 | 未知 | 记下来，配合 `diag_report.py` 一起给用户 |

判读要点：
- **一直是 FAIL** → 从一开始就没权限/没克隆能力，查权限
- **前面 OK 后面 FAIL** → 运行中被打断，ACE 介入，让用户重启游戏
- **FAIL 但耗时异常短（<10ms）** → 直接被拒，不是资源问题
- **FAIL 且 `raw=False q=False`** → 连 OpenProcess 都失败，纯权限问题

#### 读 `app.log` 的关键行

| 行 | 含义 |
|---|---|
| `start pid=.. admin=True/False` | 启动时的权限状态 |
| `server ready in X.Xs` | 服务起来了 |
| `pywebview unavailable` / `pywebview failed` | 没走原生窗口 |
| `browser='...'` / `attempt N spawned pid=..` | 走了浏览器窗口 |
| `attempt N timeout, closing bad windows` | 窗口白屏/没起来，在重试 |
| `all attempts failed -> default browser` | 退化成浏览器标签 |
| `ShellExecuteW runas rc=..` | 提权尝试；`rc=1223` = 用户点了否 |
| `window closed -> exit` | 窗口关了，进程正常退出 |
| `no heartbeat 180s -> exit (tab fallback)` | 兜底模式（浏览器标签）长时间无心跳 |
| `shutdown requested hwnd=..` | 用户点了退出 |

#### 读 `errlog.txt`

格式是 `=== HH:MM:SS /api/xxx` + 完整 traceback。
看到 `SystemExit` 说明有代码在走 `sys.exit`（会**静默断掉 HTTP 连接**，用户只看到"读取失败"没有原因）。

---

### 9.3 症状 → 排查树

#### A. 「游戏未运行」/ 一直读不到

```bat
rem 1) 游戏确实在跑吗
tasklist /fi "IMAGENAME eq AzurPromilia.exe"

rem 2) 工具能不能看到进程
runtime\python.exe -c "import sys;sys.path.insert(0,'program');import core_mem as K;print(K.list_game_pids())"
```

| 输出 | 结论 | 动作 |
|---|---|---|
| `[]` | 看不到进程 | 游戏没开 / 权限不足 / 沙箱限制 |
| `[1234]` 但仍报游戏未运行 | 定位失败 | 看 `diag_report` 的「静态地址定位」段 |

继续：

```bat
runtime\python.exe -c "import sys;sys.path.insert(0,'program');import core_mem as K;m=K.snapshot();print('clone',bool(m.clone),'st',hex(getattr(m,'clone_status',0)))"
```

| 结果 | 结论 | 动作 |
|---|---|---|
| `access_denied_need_admin` | 权限不够 | 让用户点「以管理员重启」 |
| `clone False, st 0xC000009A` | ACE 拦截 | 让用户**重启游戏** |
| `clone True` 但读不到 | 静态地址失效 | 游戏更新了，需重新定位特征码 |

#### B. 之前能读，跑一会儿就不行了

1. 看 `mem.log` 找第一行 `FAIL` 的时间点
2. 对照那个时间用户做了什么（进副本 / 切场景 / 长时间挂机）
3. `0xC000009A` → 让用户重启游戏，并把 `mem.log` 发回来
4. 如果重启后**立刻**又坏 → 可能被风控标记了，让用户换个号试或休息一段时间

#### C. 页面打不开 / 白屏

| 检查 | 命令 |
|---|---|
| 服务在听吗 | `curl http://127.0.0.1:8770/api/state` |
| 端口被占了吗 | `Get-NetTCPConnection -LocalPort 8770`；日志里的 `port %s busy` |
| 是窗口问题还是页面问题 | 浏览器直接开 `http://127.0.0.1:8770/`，F12 看控制台 |

- 浏览器能开、窗口不行 → `app_exe.py` 的 `open_app_window()` 问题
- 都不行 → 看 `errlog.txt` 和 `app.log`

#### D. 退出后进程残留

1. 看 `app.log` 有没有 `window closed -> exit`
2. 没有 → `watch_life()` 没跑起来（`find_window()` 找不到窗口标题）
3. 检查 `TITLE` 常量是否和网页 `<title>` 一致 —— **两处必须完全一致**，否则窗口识别失效

#### E. 点位和地图对不上

| 现象 | 原因 |
|---|---|
| 整体偏移 | 坐标换算公式错（山谷/城邦两套公式，见 HANDOFF） |
| 缩放后脱节 | `resize` 没调 `applyZ()` |
| 个别点错位 | 配表版本与游戏不一致 |

#### F. 提权相关

```bat
runtime\python.exe program\diag_elev.py
```

- `工具完整性 < 游戏完整性` → 必须提权
- `账户在管理员组: 否` → 提权需要管理员密码，让用户自己决定
- `rc=1223` → 用户点了「否」，弹框要说明清楚

---

### 9.4 标准检修流程（照做即可）

1. **让用户点「读取」，失败就会自动出 `diag_fail_*.txt`**
   没有的话，让用户点顶栏「诊断」，或跑 `tools\diagnose.bat`
2. **拿到 `diag_*.txt`，按段落读**：
   基本信息 → 权限 → 游戏进程（**完整性级别**）→ 内存访问测试 → **克隆测试** → 静态定位 → 日志尾部
3. **再看 `mem.log` 的失败时刻**，确认是"一开始就不行"还是"跑到一半坏"
4. **对照 9.2 的 NTSTATUS 表和 9.3 的排查树**给出结论
5. **只在确认是代码问题时才改代码**；环境问题（ACE、权限、策略）改代码没用

#### 快速判断口诀

```
能看进程吗？  →  不能：权限/游戏没开
能克隆吗？    →  不能：ACE（重启游戏）或权限
能定位吗？    →  不能：游戏更新了，特征码失效
能读数据吗？  →  能克隆能定位但读空：偏移变了
页面正常吗？  →  不正常：看 errlog
```

---

### 9.5 什么情况该改代码，什么情况不该

| 情况 | 改代码？ |
|---|---|
| 克隆返回 `0xC000009A` | ❌ 环境问题，让用户重启游戏 |
| 用户不是管理员 | ❌ 环境问题，走提权流程 |
| 静态定位失败（游戏更新） | ✅ 需要重新找特征码 |
| 字段偏移变了（组数读不出来） | ✅ 重新逆向结构 |
| 页面白屏 / 标记脱节 | ✅ 前端 bug |
| 退出残留 | ✅ 生命周期逻辑 |
| 点位整体偏移 | ✅ 先核对坐标公式，再怀疑配表 |
| 用户说"卡" | 先测数据量（`data.points` 有几百个 DOM 节点），再谈优化 |

---

### 9.6 复现环境

排查时尽量还原用户现场：

- 同一个游戏版本（配表要对得上）
- 同样的权限（管理员 / 非管理员）
- 同样的窗口方式（原生窗口 / 浏览器窗口）
- 有没有杀软/加速器在跑（会干扰 OpenProcess）

如果本地复现不了，**只能靠用户发回的 `diag_*.txt` + `mem.log`** ——
所以不要删这两个日志的生成逻辑，它们是唯一的现场证据。
