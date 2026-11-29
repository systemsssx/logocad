<p>
  <strong>Logo Suite</strong> &nbsp;·&nbsp;
  <strong>I · LogoCAD</strong>（空间游标建模） &nbsp;/&nbsp;
  <a href="https://github.com/systemsssx/logocut">II · LogoCut</a>（时间游标剪辑） &nbsp;/&nbsp;
  <a href="https://github.com/systemsssx/logoview">III · LogoView</a>（本地三维观物）
</p>

# LogoCAD · I

> 专题蓝图展示站：**[https://systemsssx.github.io/logocad/](https://systemsssx.github.io/logocad/)** · [English](README_EN.md) · [下载 v2.2.0](https://github.com/systemsssx/logocad/releases/tag/v2.2.0) · [AI 建模协议](AI_MODELING_GUIDE.md) · [讨论区](https://github.com/systemsssx/logocad/discussions)

用三维空间游标写代码的本地实体参数建模台，底层由 **OpenCASCADE 7.9.3** 计算真曲面、真圆弧与工业倒角。

![LogoCAD · I 阶梯法兰轴承座建模实景](docs/screenshots/01-flange-bearing.png)

---

### 十行代码，免去世界坐标矩阵心算

顺着游标的局部朝向前进、在顶面打下命名锚点（`SET / RESET`）、循环旋转打孔——人和 AI 都不再需要反推三角函数与绝对坐标：

```text
CIRCLE 72 FILL               // 二维先画实心圆盘并挖穿中心孔
CIRCLE 24 ERASE
BODY { UP 10 }               // 一步拉出法兰底座，躲开三维共面布尔死锁

SET "flange_top"             // 在当前顶面存下空间锚点
REPEAT 6 AS i
  RESET "flange_top"
  ROTATE Z (i * 60)
  GO 27
  CBORE "M4" THROUGH         // 围绕 Ø54mm 分布圆打出 6 个国标 M4 沉头孔
END
```

---

### 核心结构规格

| 工程环节 | 实现方式 |
| :--- | :--- |
| **空间游标** | `SET / RESET / SAVE` 姿态存档；按 `T` 键相机平滑贴正当前斜面草图法向 |
| **线壳与实体分流** | 未写 `FILL` 拉出零厚度开放薄壳（配 `THICKEN` 等壁厚加厚）；写 `FILL + ERASE` 二维挖孔成实心体 |
| **真曲面与隔离计算** | 保留解析圆弧与 C2 光顺 NURBS 放样；几何运算隔离在带 8 秒看门狗熔断的预热子进程内 |
| **工程状态与交付** | 纯文本 `.lcad` 头附 `@META` 恢复视角与剖切；无损导出 `.STEP`、`.DXF`、`.STL` |
| **AI 本地直调** | 附 `AI_MODELING_GUIDE.md`、`logocad_cli.py` 与 `:8765` 实时推屏接口，推入改动进 120 步撤回栈 |

| 渐开线斜齿轮（透明叠加三角网格） | 光滑 NURBS 穹顶剖切（夜制皮肤） |
| :---: | :---: |
| ![渐开线斜齿轮](docs/screenshots/02-helical-gear-wire.png) | ![光滑穹顶剖切](docs/screenshots/03-dome-nurbs-night.png) |

---

### 下载与运行（Windows 10 / 11 x64）

前往 **[Releases v2.2.0](https://github.com/systemsssx/logocad/releases/tag/v2.2.0)** 下载绿色独立版 `LogoCAD_Portable_Win64.zip`（`150.73 MB`），解压后双击 `LogoCAD.exe` 即可启动（同目录内置 `LogoCAD-CLI.exe`，免装 Python 与 OpenCASCADE）。

- **SHA256**：`16EB708CE1F8371CF7AD847B8783650633E0047024B549C1F42D6C08C3CC02A4`

#### 源码启动与 AI 命令行

```powershell
python launch_logocad.py                                            # 桌面工作台（127.0.0.1:8765）
python logocad_cli.py spec                                          # 读取完整建模规范
python logocad_cli.py validate presets\01_flanged_bearing_seat.lcad # 静默编译并校验体积与包围盒
python logocad_cli.py export presets\04_helical_gear.lcad -o gear.step
python logocad_cli.py push presets\01_flanged_bearing_seat.lcad     # 实时推入桌面窗口
```

---

<sub>专注参数化机械件、壳体与常规工业结构造型，不面向自由有机雕塑或照片级材质渲染。基于 OpenCASCADE (OCP)、Shapely、ezdxf、Three.js、FastAPI 与 pywebview 构建。更新记录见 [CHANGELOG.md](CHANGELOG.md)。</sub>
