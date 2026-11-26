> **项目介绍页（HTML Blog）：[https://systemsssx.github.io/logocad/](https://systemsssx.github.io/logocad/)**
>
> **[简体中文](README.md) | [English](README_EN.md) | [下载绿色版](https://github.com/systemsssx/logocad/releases/tag/v2.2.0) | [AI 建模协议](AI_MODELING_GUIDE.md) | [更新日志](CHANGELOG.md)**

# LogoCAD

用三维空间游标写代码的本地实体参数建模台，底层由 OpenCASCADE 计算真曲面与工业倒角。

[![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-162024)](https://github.com/systemsssx/logocad/releases)
[![release](https://img.shields.io/badge/release-v2.2.0-14635C)](https://github.com/systemsssx/logocad/releases/tag/v2.2.0)
[![blog](https://img.shields.io/badge/docs-HTML%20Blog-9A7B4F)](https://systemsssx.github.io/logocad/)
[![GitHub stars](https://img.shields.io/github/stars/systemsssx/logocad?style=flat&color=14635C)](https://github.com/systemsssx/logocad/stargazers)

---

## 核心要素

- **三维游标替代坐标心算**：顺着游标的局部朝向前进、抬头立面、打命名锚点（`SET / RESET / SAVE`），不再在脑子里手算世界坐标变换矩阵；按 `T` 键镜头直接垂直贴到当前草图平面。
- **线成薄壳，填实成体**：未写 `FILL` 的轮廓拉出零厚度开放曲面（配合 `THICKEN` 加厚为等壁厚壳体），写过 `FILL` 才封顶成实体；同平面通孔与腰槽优先在二维阶段用 `FILL` 与 `ERASE` 挖干净再拉伸，躲开三维布尔死锁。
- **真曲面内核与工业导出**：二维阶段保留圆与圆弧的解析表达，变截面放样由 OpenCASCADE 合成光滑 NURBS 曲面，支持无损导出 `.STEP`、`.DXF` 与 `.STL`；几何运算隔离在带超时熔断的预热子进程中，不卡死编辑器。
- **工程状态与 AI 直调**：`.lcad` 工程文件保持纯文本可读，同时在文件头记录相机视角、剖切面与显示状态；附带 `AI_MODELING_GUIDE.md`、命令行校验工具 `logocad_cli.py` 与本地 HTTP 推送接口，AI 写完脚本验过尺寸即可实时推到窗口渲染并支持随时撤回。

---

## 界面实景

| 阶梯法兰轴承座（左图右码） | 渐开线斜齿轮（透明叠加三角网格） |
| :---: | :---: |
| ![法兰轴承座](docs/screenshots/01-flange-bearing.png) | ![斜齿轮](docs/screenshots/02-helical-gear-wire.png) |
| **光滑穹顶剖切（夜制皮肤）** | **追加式工业标准部件库** |
| ![穹顶剖切](docs/screenshots/03-dome-nurbs-night.png) | ![部件库](docs/screenshots/04-parts-catalog.png) |

---

## 获取与运行

### 免安装绿色版（Windows 10 / 11 x64）

前往 [Releases v2.2.0](https://github.com/systemsssx/logocad/releases/tag/v2.2.0) 下载 `LogoCAD_Portable_Win64.zip`（`150.73 MB`），解压后直接双击 `LogoCAD.exe` 启动；同目录附带命令行工具 `LogoCAD-CLI.exe`，无需另装 Python 或 OpenCASCADE。

- SHA256：`16EB708CE1F8371CF7AD847B8783650633E0047024B549C1F42D6C08C3CC02A4`

### 从源码运行与 AI 命令行

环境需要 Python 3.11+（含 `cadquery-ocp`、`shapely`、`ezdxf`、`fastapi`、`uvicorn`、`pywebview`）：

```powershell
python launch_logocad.py                 # 独立桌面窗口
python launch_logocad.py --browser       # 系统浏览器模式
python logocad_cli.py validate presets\01_flanged_bearing_seat.lcad
python logocad_cli.py export presets\04_helical_gear.lcad -o gear.step
python logocad_cli.py push presets\01_flanged_bearing_seat.lcad
```

---

## 边界与致谢

- 专注参数化机械件、壳体与常规工业结构造型，不面向自由有机雕塑或照片级材质渲染。
- 基于 [OpenCASCADE (OCP)](https://dev.opencascade.org/)、[Shapely](https://shapely.readthedocs.io/)、[ezdxf](https://ezdxf.readthedocs.io/)、[Three.js](https://threejs.org/)、[FastAPI](https://fastapi.tiangolo.com/) 与 [pywebview](https://pywebview.flowrl.com/) 构建。All rights reserved.
