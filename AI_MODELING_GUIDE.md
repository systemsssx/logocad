# LogoCAD · AI 专属程序式三维建模指令与直调协议

> 本文档专门面向 **AI 大模型 / Agent 智能体** 编写。只要遵循本文档的空间坐标系、**「线/面分离铁律」** 与语法规范，你就可以生成工业级精确 B-Rep 零件（OpenCASCADE 7.9.3 内核），并通过内置 HTTP 接口或 CLI 工具直接校验、推送到用户正在打开的桌面窗口，或无损导出 `.STEP` / `.DXF` / `.STL`。

---

## 一、 核心设计哲学与四大铁律（AI 必读）

1. **Z-Up 右手局部游标坐标系（单位：毫米 `mm` / 角度 `度`）**：
   - 世界初始位置 `HOME`：游标在 `(0, 0, 0)`；局部 `+X` 为向右（`RIGHT`），局部 `+Y` 为向前（`GO`），局部 `+Z` 为向上/草图法向正面（`UP`）。
   - 所有 2D 图形绘制在当前游标的**局部 `X-Y` 平面**内，默认以局部原点 `(0, 0)` 为对称中心；所有 3D 平移（`UP/DOWN/GO/BACK/LEFT/RIGHT`）与旋转（`ROTATE/PITCH/YAW/ROLL/TWIST`）**始终相对游标当前局部坐标系执行**（`MOVE x y z` 除外，它使用世界绝对坐标）。
2. **「线成薄面，面成实体」严谨几何铁律（最易踩坑！）**：
   - **未写 `FILL` 的 2D 图形 = 纯轮廓线（`Wire`）**：例如仅写 `CIRCLE 10` 或 `DRAW GO 30 DONE`，此时草图面板上只有一圈**空心线条**；若直接进入 `BODY ... DONE` 或 `EXTRUDE` / `REVOLVE`，内核生成的是**零厚度、上下不封盖的开放薄曲面壳（`Shell`，体积为 `0`）**！配合 `THICKEN <厚度>` 可将薄曲面加厚成等壁厚壳体实体。
   - **写了 `FILL` 的 2D 图形 = 实心平面（`Face`）**：例如写 `CIRCLE 10 FILL`，草图闭合形成真实截面；此时进入 `BODY ... DONE` 才会生成**上下封顶的完整实心三维实体（`Solid`）**。
3. **2D `FILL + ERASE` 降维打孔优先原则**：
   - 凡在同一平面上的通孔、腰型槽、减重孔、T 型槽，一律先在 2D 阶段用 `FILL` 填底面、再用 `AT2D x y ... ERASE`（或 `shape AT(x, y) ERASE`）直接挖空截面，最后 `BODY UP h DONE` 一步拉伸成型——速度比 3D 布尔快 50 倍且永不报错。
4. **跨特征必须 `CLEAR` 隔离 + `SET`/`RESET`/`SAVE` 锚点复用**：
   - 2D 草图板默认会持久保留上一层截面；开始画新部位的截面前务必写 **`CLEAR`** 清空旧草图，避免旧轮廓叠加。
   - 切勿靠反向加减心算退回坐标！遇到分支结构或阵列打孔，优先使用 **`SET "name"` / `RESET "name"`** 或 **`SAVE ... END`**（出块游标自动复原）。

---

## 二、 全量指令词典

### 1. 游标移动、旋转与存档（可在 `BODY` 外定位，或在 `BODY` 内扫掠）
| 指令 | 参数与说明 |
| :--- | :--- |
| `UP <d>` / `DOWN <d>` | 沿局部 `+Z` / `-Z` 移动 `d` mm（`BODY` 外仅移动游标与高亮草图；`BODY` 内拉伸/放样成体或曲面） |
| `GO <d>` / `BACK <d>` | 沿局部 `+Y` / `-Y` 前进/后退 `d` mm（同义词 `FD`/`FORWARD`/`BK`） |
| `RIGHT <d>` / `LEFT <d>` | 沿局部 `+X` / `-X` 左右平移 `d` mm（同义词 `RT`/`LT`） |
| `JUMP <d>` 或 `JUMP dx dy dz` | 按局部方向或局部三维向量跳跃（常用于 `BODY` 空间弯管扫掠） |
| `MOVE <x> <y> <z>` | 移动至**世界绝对坐标** `(x, y, z)` |
| `HOME` | 游标复位至世界原点 `(0,0,0)` 且朝向重置为默认 |
| `ROTATE <axis> <deg>` / `ROTATE <deg>` / `ROTATE rx ry rz` | 局部轴旋转；单参数 `ROTATE 45` 绕局部 `Z` 轴旋转 `45°`；`ROTATE X 90` 绕局部 `X` 轴转 `90°` |
| `PITCH <deg>` / `ROLL <deg>` / `YAW <deg>` / `TWIST <deg>` | 分别绕局部 `X`（抬头/立面）、局部 `Y`（侧倾翻滚）、局部 `Z`（草图面内自旋）旋转；`PITCH 90` 可把水平面立成竖直侧面 |
| `SET ["name"]` / `RESET ["name"]` | 无参写入/跳回默认锚点（可反复 `RESET` 多次）；带字符串名可存多个命名锚点 |
| `PUSH` / `POP` | 显式游标栈压入与弹出 |
| `SAVE ... END` | 代码块结束后自动将游标恢复至进入前的位姿 |

> **空格分隔负数语法提示**：空格分隔参数时，`-` 前有空白且后方紧贴数字（如 `AT2D -42 -30`、`MOVE 0 -15 -5`）会自动识别为两个独立负数参数；算术减法请在 `-` 两侧留空格（如 `a - b`）或加括号 `(a - b)`。

### 2. 2D 轮廓绘制与平面布尔运算
| 分类 | 指令语法 | 说明 |
| :--- | :--- | :--- |
| **平面运算** | `FILL` | 将刚画出的 2D 图形并入当前实心草图面（从 `Wire` 升格为 `Face`） |
| | `ERASE` | 将刚画出的 2D 图形从当前草图面挖除（2D 减料开孔） |
| | `CLIP` | 与当前草图面求二维交集 |
| | `CLEAR` | 清空当前所有 2D 草图（含已填充面与待处理线框）并重置缩放为 `1.0` |
| | `SCALE <s> [sy]` / `SCALE_TO <s> [sy]` | 相对缩放 / 相对于初始草图尺寸的绝对倍率缩放（`REPEAT` 变截面穹顶必用 `SCALE_TO`） |
| | `OFFSET <d>` / `SHELL2D <t>` | 等距内外偏置扩缩 / 一键将实心面变为壁厚 `t` 的空心环截面 |
| | `FILLET2D <r>` / `CHAMFER2D <c>` | 在 2D 平面阶段批量对内外拐角倒圆角 / 倒斜角 |
| | `HULL2D` | 对当前多个分离图形求二维凸包外公切包络线（连杆/摇臂神器） |
| | `AT2D <x> <y> ... END` / `SHIFT2D <x> <y>` | 临时或持久偏移 2D 局部画图原点（也支持在任意 2D 图元后直接缀 `AT(x, y)`） |
| **自由描线** | `DRAW ... DONE` | 2D 局部海龟画线：内部支持 `GO <d>`、`BACK <d>`、`TURN <deg>`（顺时针）、`LEFT_TURN <deg>`、`ARC <r> <deg>`（切向圆弧，正数右转、负数左转）、`MOVE <x> <y>`、`CLOSE`、`WIDTH <w>`。未 `CLOSE` 且 `WIDTH=0` 时保持开放 `Wire` |
| **标准截面** | `CIRCLE <d>` / `RING <od> <id>` / `ELLIPSE <dx> <dy>` | 圆（直径 `d`）、圆环、椭圆 |
| | `RECT <w> <h> [r=0]` | 居中矩形，可选四角圆角 `r` |
| | `POLY <n> <d>` / `HEX <s>` / `TRAPEZOID <wb> <wt> <h>` | 正多边形（外接圆径 `d`）、国标六角螺母截面（对边宽 `s`）、对称梯形 |
| | `SLOT <len> <w>` / `ARC_SLOT <R> <ang> <w>` | 直腰型调节槽 / 圆弧腰型槽 |
| | `D_SHAFT <d> <flat_t>` / `KEY_HOLE <d> <kw> <kd>` | 电机 D 型扁位轴孔 / 带平键槽轴孔 |
| | `L_SECT <w> <h> <t>` / `U_SECT` / `T_SECT` / `CROSS` / `I_SECT <w> <h> <tw> <tf>` | 常见工业型材截面 |
| | `GEAR2D <m> <z> [alpha=20]` | 标准渐开线直齿轮截面（`m` 模数，`z` 齿数） |

### 3. 3D 放样成型、工业体素、打孔与工艺特征
| 分类 | 指令语法 | 说明 |
| :--- | :--- | :--- |
| **扫掠与车削** | `BODY [RULED] ... DONE` | 将游标当前草图随内部移动/旋转/缩放生成 3D 几何：**`FILL` 面生成封闭实体；未 `FILL` 线框生成开放薄曲面**。多段截面自动由 OpenCASCADE 重构为光滑 C2 NURBS 曲面（彻底无锯齿）；遇到直角阶梯轴变径处插入 `STEP` 显式保留硬台阶；也可用 `LINK` 手动切帧 |
| | `EXTRUDE <h>` / `REVOLVE [deg=360] [offset=0]` | 单步法向拉伸 / 绕游标局部 `Y` 轴回转成型 |
| **工业体素**<br>*(游标位于底面中心，向 `+Z` 生长；球/环中心在原点)* | `BOX <x> <y> <z>` / `CYLINDER <d> <h>` / `SPHERE <d>` | 长方体、圆柱、球体 |
| | `CONE <d1> <d2> <h>` / `TUBE <od> <id> <h>` / `TORUS <D> <d>` | 圆锥台、厚壁圆管、圆环体 |
| | `PRISM <n> <s> <h>` / `WEDGE <lx> <ly> <lz>` | 正棱柱（`s` 为偶数边对边宽）、直角三角加强筋 |
| | `LOFT_BOX <w1> <d1> <w2> <d2> <h>` / `DOME <d> <h>` / `THREAD <d> <pitch> <h>` | 方变方斜台、解析穹顶封头、公制环形螺纹柱 |
| **钻孔与布尔** | `PUNCH <depth \| THROUGH>` | 用当前草图沿局部 `-Z` 向下冲切盲槽或通孔（自动 `+0.05mm` 防共面死锁） |
| | `DRILL <d> [depth \| THROUGH] [tip=118]` | 钻圆孔，可选 `tip=118` 麻花钻底角 |
| | `CBORE <"M4" \| d_hole d_head h_head> [depth \| THROUGH]` | 国标内六角沉头螺丝孔（内置 `M2, M2.5, M3, M4, M5, M6, M8, M10, M12`） |
| | `CSINK <"M4" \| d_hole d_head h_head> [depth \| THROUGH]` | 国标 90° 平头皿头沉孔 |
| | `CUT ... END` / `INTERSECT ... END` | 块内所有生成体打包一次性对现存实体执行高效布尔切除/求交 |
| **工艺收尾** | `FILLET <r> [ALL \| TOP \| BOTTOM \| Z \| AT(x,y,z)]` | 真 B-Rep 圆角 |
| | `CHAMFER <c> [ALL \| TOP \| BOTTOM \| Z \| AT(x,y,z)]` | 真 B-Rep 45° 倒 C 角 |
| | `SHELL <t> [TOP \| BOTTOM \| FRONT \| BACK \| LEFT \| RIGHT \| NONE]` | 对当前实体按壁厚 `t` 抽壳掏空（注：若此前倒过底角，外圆角半径须大于壁厚 `t`） |
| | `THICKEN <t>` | 将开放薄曲面壳（未 `FILL` 生成的曲面）加厚为壁厚 `t` 的真实壳体实体 |
| | `MIRROR <X \| Y \| Z>` | 沿坐标面对称镜像合并 |
| | `COLOR "#RRGGBB"` / `COLOR RGB(r,g,b)` / `COLOR HSV(h,s,v)` / `PAINT "#hex"` | `COLOR` 设定后续新建部件颜色（不同色可做多件装配）；`PAINT` 直接重绘最近实体颜色 |

### 4. 控制流与数学内置函数
- **变量与常量**：`VAR x = 10`（或 `LET`）、重新赋值 `x = x + 2`；内置常量 `PI`、`TAU`、`E`。
- **循环与分支**：`REPEAT <n> [AS i] ... END`（`i` 从 `0` 到 `n-1`）；`IF <cond> ... [ELIF ...] [ELSE ...] END`（同时支持 `{ ... }` 花括号块）。
- **自定义函数**：`FUNC my_part(d, h) ... [RETURN val] ... END`，支持递归与局部变量作用域。
- **三角与数学函数（角度制！）**：`sin(deg)`, `cos(deg)`, `tan(deg)`, `asin`, `acos`, `atan`, `atan2(y,x)`（另有弧度版 `sin_rad`, `cos_rad`）、`sqrt`, `abs`, `min`, `max`, `floor`, `ceil`, `round`, `pow`, `log`, `exp`, `rad`, `deg`, `clamp(v,lo,hi)`, `lerp(a,b,t)`。

---

## 三、 AI 标准建模示范（可直接参考复用）

### 范式 A：光顺无锯齿密封穹顶（`REPEAT + SCALE_TO`）
```text
CIRCLE 56 FILL
VAR steps = 16
BODY
  UP 8
  STEP                    // 保留底部圆柱段与穹顶间的硬转折棱边
  REPEAT steps AS i
    VAR t = (i + 1) / steps
    UP (22.0 / steps)
    SCALE_TO sqrt(max(0.0, 1 - t * t))
  END
DONE
SHELL 2.2 BOTTOM          // 底面开口抽壳成 2.2mm 等壁厚封头罩
```

### 范式 B：曲面建模 + `THICKEN` 加厚（线框起步，不写 `FILL`）
```text
// 不写 FILL，先用曲线与直线生成开放薄曲面风道，再一键加厚成实体
RECT 60 40 r=6
BODY
  UP 35
  CLEAR
  CIRCLE 32
DONE
THICKEN 2.0
```

---

## 四、 AI 直接调用接口（HTTP 实时桥接 + CLI 命令行）

### 方式 1：HTTP 实时接口（需 LogoCAD 桌面或 `--serve` 服务运行于 `http://127.0.0.1:8765`）
1. **读取规范与当前窗口代码**：
   - `GET http://127.0.0.1:8765/api/ai/spec` → 获取本规范全文
   - `GET http://127.0.0.1:8765/api/ai/workspace` → 获取当前界面代码、最新 `bbox`、体积/面积与游标位置
2. **静默试编译与尺寸校验（强烈建议 AI 每次出图前先调一次自检）**：
   - `POST http://127.0.0.1:8765/api/ai/compile`
   - 请求体：`{"source": "CIRCLE 40 FILL\nBODY\n  UP 12\nDONE"}`
   - 返回：`{"ok": true, "elapsed_ms": 22.5, "solid_count": 1, "shell_count": 0, "bbox": {...}, "volume_mm3": 15079.64, "area_mm2": 4021.24}`（若语法或几何出错返回 `"ok": false, "line": <行号>, "error": "<中文报错>"`）
3. **实时推送至用户打开的 LogoCAD 窗口并即时 3D 渲染**：
   - `POST http://127.0.0.1:8765/api/ai/push`
   - 请求体：`{"source": "<LogoCAD源码>", "mode": "replace" | "append", "fit_camera": true}`
   - 效果：编译验证通过后更新同步版本号（桌面端自动轮询 `/api/ai/poll` 拉取并刷新），实时同步到桌面端代码区并刷新 3D 模型（自动存入用户撤回栈，用户可随时按 `Ctrl+Z` 撤回 AI 的修改）。
4. **直接导出工程文件到磁盘**：
   - `POST http://127.0.0.1:8765/api/ai/export`
   - 请求体：`{"source": "...", "format": "step" | "stl" | "dxf", "output_path": "C:/work/out.step"}`

### 方式 2：CLI 命令行直调（无需 GUI，适合本地 Coding Agent 直接执行）
```powershell
# 1. 输出 AI 建模规范全文
python C:\work\logocad\logocad_cli.py spec

# 2. 编译校验脚本并输出 JSON 几何体检指标
python C:\work\logocad\logocad_cli.py validate C:\work\my_part.lcad
python C:\work\logocad\logocad_cli.py validate --code "CIRCLE 20 FILL\nBODY\n  UP 10\nDONE"

# 3. 编译并无损导出 STEP / DXF / STL
python C:\work\logocad\logocad_cli.py export C:\work\my_part.lcad -o C:\work\my_part.step

# 4. 实时推送到用户当前打开的 LogoCAD 桌面窗口（默认端口 8765，支持 --append 追加）
python C:\work\logocad\logocad_cli.py push C:\work\my_part.lcad
```
