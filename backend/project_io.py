"""Native .lcad project file serialization, workspace recent-file state, and Win32 STA file dialogs."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_HEADER = "// @LOGOCAD-PROJECT v1"
META_PREFIX = "// @META "
MAX_RECENT = 10


def _state_file_path() -> Path:
    """Resolve persistent recent-project JSON config path with safe temp fallback."""
    primary = Path.home() / ".logocad" / "workspace_state.json"
    try:
        primary.parent.mkdir(parents=True, exist_ok=True)
        return primary
    except OSError:
        return Path(tempfile.gettempdir()) / "logocad_workspace_state.json"


def _load_workspace_config() -> Dict[str, Any]:
    path = _state_file_path()
    if not path.is_file():
        return {"recent": [], "last_dir": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "recent": data.get("recent", []) if isinstance(data.get("recent"), list) else [],
                "last_dir": str(data.get("last_dir") or ""),
            }
    except Exception:
        pass
    return {"recent": [], "last_dir": ""}


def _save_workspace_config(cfg: Dict[str, Any]) -> None:
    path = _state_file_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def get_last_dir() -> str:
    """Return last opened/saved directory, falling back to user Desktop or Home."""
    cfg = _load_workspace_config()
    ld = cfg.get("last_dir", "")
    if ld and os.path.isdir(ld):
        return ld
    desktop = Path.home() / "Desktop"
    if desktop.is_dir():
        return str(desktop)
    return str(Path.home())


def get_recent_projects() -> List[Dict[str, str]]:
    """Return up to 10 existing recent .lcad project records."""
    cfg = _load_workspace_config()
    cleaned: List[Dict[str, str]] = []
    seen = set()
    for item in cfg.get("recent", []):
        if not isinstance(item, dict):
            continue
        raw_p = str(item.get("path") or "").strip()
        if not raw_p or not os.path.isfile(raw_p):
            continue
        norm = os.path.normcase(os.path.abspath(raw_p))
        if norm in seen:
            continue
        seen.add(norm)
        cleaned.append({
            "path": os.path.abspath(raw_p),
            "name": Path(raw_p).name,
            "updated_at": str(item.get("updated_at") or ""),
        })
        if len(cleaned) >= MAX_RECENT:
            break
    return cleaned


def record_recent_project(file_path: str) -> List[Dict[str, str]]:
    """Insert or bump a project path to the top of recent history and remember its folder."""
    abs_path = os.path.abspath(file_path)
    cfg = _load_workspace_config()
    norm_new = os.path.normcase(abs_path)
    existing = [
        item for item in get_recent_projects()
        if os.path.normcase(os.path.abspath(item["path"])) != norm_new
    ]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    updated = [{"path": abs_path, "name": Path(abs_path).name, "updated_at": now_str}] + existing
    cfg["recent"] = updated[:MAX_RECENT]
    parent_dir = str(Path(abs_path).parent)
    if os.path.isdir(parent_dir):
        cfg["last_dir"] = parent_dir
    _save_workspace_config(cfg)
    return cfg["recent"]


def record_last_dir(dir_or_file: str) -> None:
    """Remember directory of last exported or chosen file."""
    p = Path(dir_or_file)
    d = str(p if p.is_dir() else p.parent)
    if not os.path.isdir(d):
        return
    cfg = _load_workspace_config()
    cfg["last_dir"] = d
    _save_workspace_config(cfg)


# ==================== .lcad Project Format Serialization ====================

def strip_project_header(text: str) -> str:
    """Strip UTF-8 BOM and leading @LOGOCAD-PROJECT / @META lines idempotently."""
    clean = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = clean.split("\n")
    if not lines or not lines[0].strip().startswith("// @LOGOCAD-PROJECT"):
        return clean
    idx = 1
    if idx < len(lines) and lines[idx].strip().startswith("// @META"):
        idx += 1
    if idx < len(lines) and lines[idx].strip() == "":
        idx += 1
    return "\n".join(lines[idx:])


def format_lcad_project(source: str, meta: Optional[Dict[str, Any]] = None) -> str:
    """Serialize modeling script + workspace camera/render state into a readable .lcad file."""
    clean_src = strip_project_header(source or "").rstrip("\n")
    payload: Dict[str, Any] = {
        "version": 1,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
    }
    if meta:
        for k, v in meta.items():
            if v is not None:
                payload[k] = v
    meta_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    header = f"{PROJECT_HEADER}\n{META_PREFIX}{meta_json}\n\n"
    if not clean_src:
        return header
    return header + clean_src + "\n"


def parse_lcad_project(raw_text: str, file_path: Optional[str] = None) -> Dict[str, Any]:
    """Parse both @META-enabled .lcad project files and plain .lcad scripts cleanly."""
    normalized = raw_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    has_header = bool(lines and lines[0].strip().startswith("// @LOGOCAD-PROJECT"))
    meta: Optional[Dict[str, Any]] = None
    if has_header and len(lines) >= 2 and lines[1].strip().startswith("// @META"):
        raw_json = lines[1].strip()[len("// @META"):].strip()
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                meta = parsed
        except Exception:
            meta = None

    clean_source = strip_project_header(normalized)
    default_name = (
        Path(file_path).name
        if file_path
        else (str(meta.get("name")) if meta and meta.get("name") else "未命名工程.lcad")
    )
    return {
        "source": clean_source,
        "meta": meta,
        "has_project_header": has_header,
        "name": default_name,
    }


# ==================== Win32 STA Native File Dialogs ====================

class _OPENFILENAMEW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wt.DWORD),
        ("hwndOwner", wt.HWND),
        ("hInstance", wt.HINSTANCE),
        ("lpstrFilter", ctypes.c_void_p),
        ("lpstrCustomFilter", ctypes.c_void_p),
        ("nMaxCustFilter", wt.DWORD),
        ("nFilterIndex", wt.DWORD),
        ("lpstrFile", ctypes.c_void_p),
        ("nMaxFile", wt.DWORD),
        ("lpstrFileTitle", ctypes.c_void_p),
        ("nMaxFileTitle", wt.DWORD),
        ("lpstrInitialDir", wt.LPCWSTR),
        ("lpstrTitle", wt.LPCWSTR),
        ("Flags", wt.DWORD),
        ("nFileOffset", wt.WORD),
        ("nFileExtension", wt.WORD),
        ("lpstrDefExt", wt.LPCWSTR),
        ("lCustData", wt.LPARAM),
        ("lpfnHook", ctypes.c_void_p),
        ("lpTemplateName", wt.LPCWSTR),
        ("pvReserved", ctypes.c_void_p),
        ("dwReserved", wt.DWORD),
        ("FlagsEx", wt.DWORD),
    ]


def _build_filter_str(pairs: List[Tuple[str, str]]) -> str:
    return "".join(f"{desc}\0{pat}\0" for desc, pat in pairs)


def _run_sta_dialog(is_save: bool, default_name: str, initial_dir: str, title: str, filters: List[Tuple[str, str]], def_ext: str) -> Optional[str]:
    if sys.platform != "win32":
        return None

    result_box: Dict[str, Any] = {"path": None}

    def _worker() -> None:
        ole32 = ctypes.windll.ole32
        comdlg32 = ctypes.windll.comdlg32
        user32 = ctypes.windll.user32
        hr = ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
        try:
            flt_buf = ctypes.create_unicode_buffer(_build_filter_str(filters))
            file_buf = ctypes.create_unicode_buffer(default_name or "", 4096)

            ofn = _OPENFILENAMEW()
            ofn.lStructSize = ctypes.sizeof(_OPENFILENAMEW)
            ofn.hwndOwner = user32.GetForegroundWindow()
            ofn.lpstrFilter = ctypes.addressof(flt_buf)
            ofn.nFilterIndex = 1
            ofn.lpstrFile = ctypes.addressof(file_buf)
            ofn.nMaxFile = 4096
            ofn.lpstrInitialDir = initial_dir if initial_dir and os.path.isdir(initial_dir) else None
            ofn.lpstrTitle = title
            ofn.lpstrDefExt = def_ext

            base_flags = 0x00080000 | 0x00000008 | 0x00000800  # OFN_EXPLORER | OFN_NOCHANGEDIR | OFN_PATHMUSTEXIST
            if is_save:
                ofn.Flags = base_flags | 0x00000002  # OFN_OVERWRITEPROMPT
                ok = comdlg32.GetSaveFileNameW(ctypes.byref(ofn))
            else:
                ofn.Flags = base_flags | 0x00001000  # OFN_FILEMUSTEXIST
                ok = comdlg32.GetOpenFileNameW(ctypes.byref(ofn))

            if ok and file_buf.value:
                chosen = file_buf.value.strip()
                if is_save and def_ext and not Path(chosen).suffix:
                    chosen = f"{chosen}.{def_ext}"
                result_box["path"] = chosen
        finally:
            if hr in (0, 1):
                ole32.CoUninitialize()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join()
    return result_box["path"]


def win32_open_dialog(initial_dir: Optional[str] = None) -> Optional[str]:
    """Show native Windows Open File dialog filtered for .lcad project files."""
    return _run_sta_dialog(
        is_save=False,
        default_name="",
        initial_dir=initial_dir or get_last_dir(),
        title="打开 LogoCAD 工程文件",
        filters=[("LogoCAD 工程文件 (*.lcad)", "*.lcad"), ("所有文件 (*.*)", "*.*")],
        def_ext="lcad",
    )


def win32_save_dialog(
    default_name: str = "未命名工程.lcad",
    initial_dir: Optional[str] = None,
    title: str = "保存 LogoCAD 工程文件",
    filters: Optional[List[Tuple[str, str]]] = None,
    def_ext: str = "lcad",
) -> Optional[str]:
    """Show native Windows Save File dialog."""
    flt = filters or [("LogoCAD 工程文件 (*.lcad)", "*.lcad"), ("所有文件 (*.*)", "*.*")]
    return _run_sta_dialog(
        is_save=True,
        default_name=default_name,
        initial_dir=initial_dir or get_last_dir(),
        title=title,
        filters=flt,
        def_ext=def_ext,
    )
