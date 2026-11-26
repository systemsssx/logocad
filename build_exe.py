"""Build script to package LogoCAD into a standalone Windows GUI/CLI directory & portable zip."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
ICON_PATH = ASSETS_DIR / "logocad.ico"
SPEC_PATH = ROOT / "LogoCAD.spec"
DIST_DIR = ROOT / "dist"
APP_DIR = DIST_DIR / "LogoCAD"
ZIP_PATH = DIST_DIR / "LogoCAD_Portable_Win64.zip"


def generate_icon(out_path: Path) -> None:
    """Render an antique walnut & brass isometric cube wax-seal icon at multiple ICO sizes."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded walnut-leather seal base
    pad = 20
    radius = 96
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(29, 21, 14, 255),
        outline=(142, 110, 62, 255),
        width=12,
    )
    # Inner brass border ring
    pad2 = 42
    draw.rounded_rectangle(
        [pad2, pad2, size - pad2, size - pad2],
        radius=radius - 20,
        outline=(217, 164, 65, 220),
        width=5,
    )

    # Isometric hexagon cube centered in canvas
    cx, cy = size // 2, size // 2
    r = 152
    dx = int(r * 0.8660254)
    dy = r // 2

    top_v = (cx, cy - r)
    ur_v = (cx + dx, cy - dy)
    lr_v = (cx + dx, cy + dy)
    bot_v = (cx, cy + r)
    ll_v = (cx - dx, cy + dy)
    ul_v = (cx - dx, cy - dy)
    center = (cx, cy)

    # Three shaded faces matching LogoCAD's parchment-brass-walnut palette
    draw.polygon([top_v, ur_v, center, ul_v], fill=(240, 223, 184, 255))
    draw.polygon([ul_v, center, bot_v, ll_v], fill=(217, 164, 65, 255))
    draw.polygon([center, ur_v, lr_v, bot_v], fill=(158, 115, 41, 255))

    # Crisp dark ink seam lines
    ink = (29, 21, 14, 255)
    for seg in (
        (top_v, ur_v), (ur_v, lr_v), (lr_v, bot_v),
        (bot_v, ll_v), (ll_v, ul_v), (ul_v, top_v),
        (ul_v, center), (ur_v, center), (center, bot_v),
    ):
        draw.line(seg, fill=ink, width=10, joint="curve")

    # Small brass node dot on origin center
    nr = 13
    draw.ellipse([cx - nr, cy - nr, cx + nr, cy + nr], fill=(29, 21, 14, 255), outline=(245, 232, 200, 255), width=4)

    img.save(
        out_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f"[1/4] Generated icon: {out_path} ({out_path.stat().st_size // 1024} KB)")


def write_readme(app_dir: Path) -> None:
    """Create concise end-user quickstart guide alongside LogoCAD.exe."""
    readme = app_dir / "使用说明.txt"
    readme.write_text(
        "LogoCAD · 空间游标工业建模台（免安装绿色独立版）\n"
        "==================================================\n\n"
        "1. 桌面工作台：\n"
        "   直接双击运行 LogoCAD.exe，无需安装 Python 或任何环境依赖。\n"
        "   - 左键拖拽：三维旋转视角 | 右键拖拽：平移 | 滚轮：光标焦点缩放\n"
        "   - 按 T 键：对齐当前草图法向正面\n\n"
        "2. 专属 .lcad 工程文件（全状态保存）：\n"
        "   - Ctrl+S 原地保存工程（同时记录相机视角、透明视图、网格、剖切与主题）\n"
        "   - Ctrl+Shift+S 另存为 | Ctrl+O 打开 | 支持将 .lcad 直接拖进窗口加载\n"
        "   - 可在 Windows 右键任意 .lcad 文件 -> 打开方式 -> 绑定 LogoCAD.exe 实现双击直开\n"
        "   - 顶栏「导出」支持无损导出 .STEP / .DXF / .STL 文件\n\n"
        "3. 无黑框命令行/浏览器模式：\n"
        "   - 用系统浏览器打开：LogoCAD.exe --browser\n"
        "   - 仅启动后台服务：LogoCAD.exe --serve --port 8765\n\n"
        "4. AI 智能体命令行工具（LogoCAD-CLI.exe）：\n"
        "   - 查看 AI 建模协议：LogoCAD-CLI.exe spec\n"
        "   - 校验脚本并体检：  LogoCAD-CLI.exe validate part.lcad\n"
        "   - 直接导出 STEP：     LogoCAD-CLI.exe export part.lcad -o part.step\n"
        "   - 推送到运行中窗口：  LogoCAD-CLI.exe push part.lcad\n",
        encoding="utf-8",
    )


def create_portable_zip(app_dir: Path, zip_path: Path) -> None:
    """Compress dist/LogoCAD into a ready-to-share Windows portable zip archive."""
    if zip_path.exists():
        zip_path.unlink()
    files = sorted(p for p in app_dir.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in files:
            arcname = f.relative_to(app_dir.parent)
            zf.write(f, arcname=arcname)
    size_mb = zip_path.stat().st_size / 1048576.0
    print(f"[4/4] Created portable archive: {zip_path} ({size_mb:.1f} MB)")


def _dir_size_mb(path: Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1048576.0


def main() -> int:
    t0 = time.perf_counter()
    os.chdir(ROOT)

    generate_icon(ICON_PATH)

    if APP_DIR.exists():
        shutil.rmtree(APP_DIR, ignore_errors=True)

    print("[2/4] Running PyInstaller with OpenCASCADE DLL transitive closure...")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC_PATH)]
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        print("PyInstaller failed with exit code", proc.returncode)
        return proc.returncode

    if not (APP_DIR / "LogoCAD.exe").is_file() or not (APP_DIR / "LogoCAD-CLI.exe").is_file():
        print("ERROR: Expected executables were not produced in", APP_DIR)
        return 1

    write_readme(APP_DIR)
    print(f"[3/4] Built portable app directory: {APP_DIR} ({_dir_size_mb(APP_DIR):.1f} MB)")

    create_portable_zip(APP_DIR, ZIP_PATH)
    print(f"Done in {time.perf_counter() - t0:.1f} s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
