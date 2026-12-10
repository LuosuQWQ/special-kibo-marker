<div align="center">

<img src="docs/images/banner.webp" alt="特殊奇波标记 SKM" width="100%">

# 特殊奇波标记 · SKM

**《蓝色星原：旅谣》特殊奇波本地地图标记工具**

只读内存 · 不注入 · 不修改游戏文件 · 不上传任何数据

[**⬇ 下载（解压即用）**](https://github.com/LuosuQWQ/special-kibo-marker/releases/latest)　·　[使用说明](#快速开始)　·　[常见问题](#常见问题)　·　[免责声明](#免责声明)

![platform](https://img.shields.io/badge/Windows-10%2F11-0078D6?logo=windows)
![python](https://img.shields.io/badge/Python-3.14%20内置-3776AB?logo=python&logoColor=white)
![size](https://img.shields.io/badge/体积-39MB-brightgreen)
![license](https://img.shields.io/badge/代码-MIT-blue)

</div>

---

## 这是什么

一个把**已经加载的奇波群**标到大地图上的小工具，用来查漏补缺——哪些刷新点你还没走到过。

```
红点 = 已加载（内存里有活的奇波群）
灰点 = 未加载（还没走到过，或走到时没刷）
```

右上角直接告诉你「未加载 N」，勾选 **▲未加载** 会按离你的距离从近到远画箭头。

![界面截图](docs/images/ui-valley.jpg)

---

## ⬇ 下载

**新手直接下这个 → [Releases 页面](../../releases/latest) → 下载 `SKM-v1.0.zip`（40 MB）**

解压 → 双击 `安装.bat` → 自动装好并启动。**不需要安装 Python**（内置运行时）。

### 一句话直链

```
https://github.com/LuosuQWQ/special-kibo-marker/releases/latest
```

打开就能看到 `SKM-v1.0.zip`，点一下就开始下载。

### GitHub 上两种下载方式的区别

| 方式 | 位置 | 拿到什么 | 能直接跑吗 |
|---|---|---|---|
| **Releases 压缩包**（推荐） | 右侧 Releases / [链接](../../releases/latest) | 完整版，含内置 Python 运行时 | ✅ 解压双击 `安装.bat` 即可 |
| `Code → Download ZIP` | 仓库主页绿色按钮 | **只有源码**，不含运行时 | ❌ 需要自己装 Python + pywebview |

> 想自己从源码跑：装 Python 3.10+ 64 位 → `pip install pywebview` → `python program\app_gui.py`

---

## 功能

| | |
|---|---|
| 🗺 **8192 原画地图** | canvas 按屏幕分辨率重采样，放大到 4 倍不糊 |
| 🔴 **两态点位** | 红=已加载，灰=未加载，一眼看出还差多少 |
| 🎯 **特殊奇波明细** | 异色 / 闪光 / 闪光异色 / 星彩 / 闪光星彩，右栏列名称、坐标、剩几只 |
| ➡ **箭头导航** | 给特殊奇波或未加载点画箭头，按离你距离排序 |
| 📌 **窗口置顶 / 透明** | 边玩边看，透明度 40%~100% 可调 |
| 🔍 **一键诊断** | 读取失败自动生成报告，方便反馈问题 |
| 🪶 **零依赖** | 内置 Python 运行时，不写注册表、不建服务、不留后台 |

---

## 快速开始

1. 解压到任意目录
2. 双击 **`安装.bat`**
3. 双击生成的 **特殊奇波标记** 图标
4. 游戏里跑图，点 **读取** 刷新

```
读取 │ 野外 │ 仅特殊 │ ▲特殊 │ ▲未加载 │ 置顶 │ 透明 │ 诊断 │ 退出
```

---

## 权限说明

- 默认**不提权**，不弹 UAC
- 游戏以管理员运行时，读取会提示「需要管理员权限」，页面顶部出现黄色条 + 「以管理员重启」
- 游戏以普通权限运行时，全程不需要管理员

自查：

```bat
runtime\python.exe program\diag_elev.py
```

---

## 常见问题

<details>
<summary><b>提示「游戏未运行」/ 一直读不到</b></summary>

1. 游戏确实开了吗
2. 游戏是管理员运行的话，工具也要管理员
3. 之前能用、突然不行 → **重启游戏**（反作弊会临时拦截进程克隆）
</details>

<details>
<summary><b>读取失败 / 页面顶部出现诊断提示</b></summary>

点「读取」失败会自动在 `data\` 生成 `diag_fail_*.txt`，把它发到 Issues 即可。
也可以点顶栏 **诊断** 手动生成，或程序打不开时双击 `tools\diagnose.bat`。
</details>

<details>
<summary><b>为什么只能看到 70 米内的奇波</b></summary>

游戏用 AOI（兴趣管理）按距离加载实体，范围外的实体在客户端**根本不存在**。
这是架构决定的，不是工具限制。加载过的会一直保留，所以「已加载」≈「曾经靠近过」。
</details>

<details>
<summary><b>地图放大后标记文字特别大</b></summary>

已修复（标签随缩放反向补偿）。请使用最新 Release。
</details>

<details>
<summary><b>会封号吗</b></summary>

**有这个风险，自己评估。** 工具只读内存、不修改不注入，但对游戏而言仍是第三方工具。
详见 [DISCLAIMER.md](DISCLAIMER.md)。
</details>

---

## ⚠️ 免责声明

> **使用本工具可能违反游戏《用户协议》，存在账号被警告或封禁的风险，后果由使用者自行承担。**
>
> 本项目为**个人学习研究**用途，仅读取本机游戏内存快照，不修改游戏数据、不注入、不联网上传任何内容。
> 不提供自动打怪、自动寻路、改掉落等任何作弊功能。
>
> 作者不对账号安全、数据准确性、使用后果做任何担保，也不承担任何责任。
>
> 详细条款见 **[DISCLAIMER.md](DISCLAIMER.md)**。

**若你不同意上述条款，请不要下载或使用。**

---

## 目录结构

```
special-kibo-marker/
├─ 安装.bat              双击开始（ASCII，无乱码）
├─ program/              程序本体
│   ├─ app_exe.py        便携入口：权限、服务、窗口、生命周期
│   ├─ app_gui.py        pywebview 原生窗口入口
│   ├─ core_server.py    HTTP 服务 + 全部前端（单文件内嵌）
│   ├─ core_mem.py       内存读取：进程枚举、克隆、快照
│   ├─ core_locate.py    静态地址定位
│   ├─ diag_report.py    诊断报告
│   ├─ diag_elev.py      权限诊断
│   └─ probe_source.py   数据源探针
├─ assets/               8192 地图 + 点位表 + 游戏配表
├─ tools/                安装 / 快捷方式 / 诊断脚本
└─ docs/
    ├─ AGENT.md          维护与检修手册（给 AI 助手）
    ├─ HANDOFF.md        技术交接文档（内存结构、偏移、原理）
    └─ images/
```

---

## 技术概要

- **静态地址定位**：扫 `GameAssembly.dll` `.text` 段找 `mov rax,[rip+X]; mov rax,[rax+0xB8]`，
  验证 `static+0xA0 → WorldMapMgr`，约 0.8 秒
- **克隆读内存**：反作弊会拦活进程读取，所以每次都 `NtCreateProcessEx` 克隆快照，读完即销毁
- **地图渲染**：canvas 从 8192 原图按屏幕分辨率重采样，而不是 CSS `transform: scale()`（那样必糊）
- **前端**：单文件内嵌 HTML/CSS/JS，无外部依赖、无 CDN

细节见 [docs/HANDOFF.md](docs/HANDOFF.md)（内存结构、字段偏移、刷怪规律）。

---

## 素材与许可

- **代码**：MIT，见 [LICENSE](LICENSE)
- **游戏素材**（地图、立绘、配表）：版权归《蓝色星原：旅谣》开发/发行方所有，
  本项目仅作个人学习研究引用，**不主张任何权利**，也不构成对原作品的授权
- **图标立绘**：取自官方互动地图站，仅用于标识本工具

---

<div align="center">

**如果这个东西帮你少走了一些冤枉路，点个 ⭐ 就行**

</div>