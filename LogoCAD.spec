# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for LogoCAD standalone Windows distribution (GUI + CLI shared _internal)."""

from __future__ import annotations

import pathlib
import sys
from PyInstaller.depend.bindepend import get_imports
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

ROOT = pathlib.Path(SPECPATH).resolve()
ICON_PATH = ROOT / "assets" / "logocad.ico"


def _discover_ocp_and_site_libs() -> tuple[list[tuple[str, str]], list[str]]:
    """Compute exact transitive DLL closure for OCP (.pyd -> cadquery_ocp.libs & vtk.libs)."""
    import OCP  # noqa: PLC0415

    ocp_dir = pathlib.Path(OCP.__file__).resolve().parent
    site_dir = ocp_dir.parent

    # All OCP.<SubPkg> Python wrapper packages (contain TopoDS.Face_s etc. compatibility aliases)
    ocp_subpkgs = ["OCP", "OCP.OCP"]
    for sub in sorted(ocp_dir.iterdir()):
        if sub.is_dir() and (sub / "__init__.py").is_file() and sub.name != "__pycache__":
            ocp_subpkgs.append(f"OCP.{sub.name}")

    dll_map: dict[str, tuple[pathlib.Path, str]] = {}
    for folder_name in ("cadquery_ocp.libs", "vtk.libs"):
        lib_dir = site_dir / folder_name
        if lib_dir.is_dir():
            for f in lib_dir.iterdir():
                if f.is_file() and f.suffix.lower() == ".dll":
                    dll_map[f.name.lower()] = (f, folder_name)

    data_dlls: list[tuple[str, str]] = []
    seen: set[str] = set()
    queue: list[pathlib.Path] = list(ocp_dir.glob("*.pyd"))

    while queue:
        cur = queue.pop(0)
        for imp_name, _ in get_imports(str(cur)):
            key = imp_name.lower()
            if key in dll_map and key not in seen:
                seen.add(key)
                dll_path, dest_dir = dll_map[key]
                data_dlls.append((str(dll_path), dest_dir))
                queue.append(dll_path)

    return data_dlls, ocp_subpkgs


ocp_dll_datas, ocp_hidden = _discover_ocp_and_site_libs()

# Keep numpy.libs & shapely.libs intact so delvewheel os.add_dll_directory calls always succeed
extra_datas: list[tuple[str, str]] = [
    (str(ROOT / "frontend"), "frontend"),
    (str(ROOT / "presets"), "presets"),
    (str(ROOT / "AI_MODELING_GUIDE.md"), "."),
]
extra_datas += ocp_dll_datas
extra_datas += collect_data_files("ezdxf", include_py_files=False)
extra_datas += collect_data_files("clr_loader", include_py_files=False)
extra_datas += collect_data_files("pythonnet", include_py_files=False)
extra_datas += collect_data_files("webview", subdir="lib")
extra_datas += collect_data_files("webview", subdir="js")

extra_binaries: list[tuple[str, str]] = []
extra_binaries += collect_dynamic_libs("webview")
extra_binaries += collect_dynamic_libs("pythonnet")
extra_binaries += collect_dynamic_libs("clr_loader")

import shapely as _shapely  # noqa: E402

_sp_dir = pathlib.Path(_shapely.__file__).resolve().parent.parent
for _lib_folder in ("numpy.libs",):
    _p = _sp_dir / _lib_folder
    if _p.is_dir():
        for _f in _p.iterdir():
            if _f.is_file():
                extra_datas.append((str(_f), _lib_folder))

hidden_imports = (
    ocp_hidden
    + [
        "backend",
        "backend.lexer_parser",
        "backend.sketch2d",
        "backend.kernel3d",
        "backend.parts_catalog",
        "backend.project_io",
        "backend.worker",
        "backend.server",
        "webview",
        "webview.platforms",
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "webview.platforms.mshtml",
        "webview.platforms.win32",
        "clr",
        "pythonnet",
        "clr_loader",
        "clr_loader.netfx",
        "clr_loader.hostfxr",
        "clr_loader.ffi",
        "clr_loader.ffi.netfx",
        "clr_loader.ffi.hostfxr",
        "clr_loader.util",
        "anyio",
        "anyio._backends",
        "anyio._backends._asyncio",
        "pydantic_core",
    ]
    + collect_submodules("uvicorn")
    + collect_submodules("starlette")
    + collect_submodules("fastapi")
)

excludes = [
    "cadquery",
    "vtk",
    "vtkmodules",
    "scipy",
    "pandas",
    "pyarrow",
    "llvmlite",
    "numba",
    "av",
    "curl_cffi",
    "matplotlib",
    "PIL",
    "tkinter",
    "_tkinter",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "pytest",
    "IPython",
    "jedi",
    "notebook",
    "ezdxf.addons.browser",
    "ezdxf.addons.drawing",
    "webview.platforms.android",
    "webview.platforms.qt",
    "webview.platforms.gtk",
    "webview.platforms.cocoa",
    "webview.platforms.cef",
]

a_gui = Analysis(
    [str(ROOT / "launch_logocad.py")],
    pathex=[str(ROOT)],
    binaries=extra_binaries,
    datas=extra_datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

a_cli = Analysis(
    [str(ROOT / "logocad_cli.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=ocp_hidden + [
        "backend",
        "backend.lexer_parser",
        "backend.sketch2d",
        "backend.kernel3d",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz_gui = PYZ(a_gui.pure)
pyz_cli = PYZ(a_cli.pure)

exe_gui = EXE(
    pyz_gui,
    a_gui.scripts,
    [],
    exclude_binaries=True,
    name="LogoCAD",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
)

exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    [],
    exclude_binaries=True,
    name="LogoCAD-CLI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
)

coll = COLLECT(
    exe_gui,
    a_gui.binaries,
    a_gui.datas,
    exe_cli,
    a_cli.binaries,
    a_cli.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LogoCAD",
)
