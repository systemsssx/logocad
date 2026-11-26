"""FastAPI server for LogoCAD workbench, 18-part industrial catalog, and AI direct bridge."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from . import get_bundle_dir
from .parts_catalog import INDUSTRIAL_PARTS
from .project_io import (
    format_lcad_project,
    get_last_dir,
    get_recent_projects,
    parse_lcad_project,
    record_last_dir,
    record_recent_project,
    win32_open_dialog,
    win32_save_dialog,
)
from .worker import WatchdogWorkerPool

BASE_DIR = get_bundle_dir()
FRONTEND_DIR = BASE_DIR / "frontend"
PRESETS_DIR = BASE_DIR / "presets"
AI_GUIDE_PATH = BASE_DIR / "AI_MODELING_GUIDE.md"

worker_pool = WatchdogWorkerPool(timeout_sec=8.0)

_state_lock = threading.Lock()
WORKSPACE_STATE: Dict[str, Any] = {
    "source": "",
    "ok": True,
    "bbox": {"min": [0, 0, 0], "max": [0, 0, 0], "size": [0, 0, 0], "center": [0, 0, 0]},
    "volume_mm3": 0.0,
    "area_mm2": 0.0,
    "solid_count": 0,
    "shell_count": 0,
    "cursor": {"pos": [0, 0, 0], "x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]},
    "error": "",
    "updated_at": 0.0,
}

AI_PUSH_STATE: Dict[str, Any] = {
    "rev": 0,
    "source": "",
    "mode": "replace",
    "fit_camera": True,
    "compile_result": None,
}


def _compact_summary(data: Dict[str, Any]) -> Dict[str, Any]:
    m = data.get("model") or {}
    return {
        "ok": True,
        "elapsed_ms": data.get("elapsed_ms", 0.0),
        "part_count": len(m.get("parts") or []),
        "solid_count": m.get("solid_count", 0),
        "shell_count": m.get("shell_count", 0),
        "bbox": m.get("bbox"),
        "volume_mm3": m.get("volume_mm3", 0.0),
        "volume_cm3": m.get("volume_cm3", 0.0),
        "area_mm2": m.get("area_mm2", 0.0),
        "mass_alu_g": m.get("mass_alu_g", 0.0),
        "cursor": data.get("cursor"),
        "sketch_kind": (data.get("sketch") or {}).get("kind", "empty"),
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker_pool.start()
    try:
        yield
    finally:
        worker_pool.stop()


app = FastAPI(title="LogoCAD Industrial Engine & AI Bridge", lifespan=lifespan)


class CompileRequest(BaseModel):
    source: str


class ExportRequest(BaseModel):
    source: str
    filename: str = "logocad_part"


class AIPushRequest(BaseModel):
    source: str
    mode: str = "replace"  # "replace" | "append"
    fit_camera: bool = True


class AIExportRequest(BaseModel):
    source: str
    format: str = "step"
    output_path: Optional[str] = None
    filename: str = "ai_part"


class ProjectOpenRequest(BaseModel):
    path: Optional[str] = None


class ProjectParseRequest(BaseModel):
    raw_content: str
    filename: str = "未命名工程.lcad"


class ProjectSaveRequest(BaseModel):
    path: Optional[str] = None
    suggested_name: str = "未命名工程.lcad"
    source: str = ""
    meta: Optional[Dict[str, Any]] = None
    save_as: bool = False


class ProjectExportDialogRequest(BaseModel):
    format: str = "step"
    source: str = ""
    suggested_name: str = "logocad_part"


STARTUP_PROJECT_PATH: Optional[str] = None


def set_startup_project(path: Optional[str]) -> None:
    """Register a .lcad file path passed on the command line for initial UI load."""
    global STARTUP_PROJECT_PATH
    if path and os.path.isfile(path):
        STARTUP_PROJECT_PATH = os.path.abspath(path)
    else:
        STARTUP_PROJECT_PATH = None


def _compile_for_project(source: str) -> Optional[Dict[str, Any]]:
    if not source.strip():
        with _state_lock:
            WORKSPACE_STATE.update({"source": "", "ok": True, "error": "", "updated_at": time.time()})
        return None
    res = worker_pool.run_job("compile", source=source)
    if not res.get("ok"):
        with _state_lock:
            WORKSPACE_STATE.update({
                "source": source,
                "ok": False,
                "error": res.get("error", "编译失败"),
                "updated_at": time.time(),
            })
        return {"ok": False, "error": res.get("error", "编译失败"), "line": res.get("line", 1)}
    data = res["data"]
    summary = _compact_summary(data)
    with _state_lock:
        WORKSPACE_STATE.update({
            "source": source,
            "ok": True,
            "bbox": summary["bbox"],
            "volume_mm3": summary["volume_mm3"],
            "area_mm2": summary["area_mm2"],
            "solid_count": summary["solid_count"],
            "shell_count": summary["shell_count"],
            "cursor": summary["cursor"],
            "error": "",
            "updated_at": time.time(),
        })
    return data


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"ok": True, "kernel": "OpenCASCADE 7.9.3", "ai_bridge": True}


@app.get("/api/parts")
def list_industrial_parts() -> Dict[str, List[Dict[str, str]]]:
    return {"parts": INDUSTRIAL_PARTS}


@app.get("/api/presets")
def list_presets() -> Dict[str, List[Dict[str, str]]]:
    items: List[Dict[str, str]] = []
    if PRESETS_DIR.exists():
        for p in sorted(PRESETS_DIR.glob("*.lcad")):
            text = p.read_text(encoding="utf-8")
            title = p.stem
            first_line = text.splitlines()[0].strip() if text else ""
            if first_line.startswith("//"):
                title = first_line[2:].strip()
            items.append({"id": p.stem, "title": title, "source": text})
    return {"presets": items}


@app.post("/api/compile")
def compile_code(req: CompileRequest) -> JSONResponse:
    res = worker_pool.run_job("compile", source=req.source)
    if not res.get("ok"):
        with _state_lock:
            WORKSPACE_STATE.update({
                "source": req.source,
                "ok": False,
                "error": res.get("error", "编译失败"),
                "updated_at": time.time(),
            })
        return JSONResponse(
            status_code=200,
            content={
                "ok": False,
                "error": res.get("error", "编译失败"),
                "line": res.get("line", 1),
            },
        )
    data = res["data"]
    summary = _compact_summary(data)
    with _state_lock:
        WORKSPACE_STATE.update({
            "source": req.source,
            "ok": True,
            "bbox": summary["bbox"],
            "volume_mm3": summary["volume_mm3"],
            "area_mm2": summary["area_mm2"],
            "solid_count": summary["solid_count"],
            "shell_count": summary["shell_count"],
            "cursor": summary["cursor"],
            "error": "",
            "updated_at": time.time(),
        })
    return JSONResponse(status_code=200, content=data)


@app.post("/api/export/{fmt}")
def export_part(fmt: str, req: ExportRequest):
    fmt_clean = fmt.lower().strip(".")
    if fmt_clean not in ("step", "stp", "stl", "dxf"):
        raise HTTPException(status_code=400, detail=f"不支持导出格式: {fmt}")

    safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in req.filename).strip("_") or "logocad_part"
    fd, tmp_path = tempfile.mkstemp(prefix="logocad_", suffix=f".{fmt_clean}")
    os.close(fd)

    res = worker_pool.run_job("export", source=req.source, format=fmt_clean, out_path=tmp_path)
    if not res.get("ok"):
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise HTTPException(status_code=422, detail=res.get("error", "导出失败"))

    def _cleanup(path: str) -> None:
        try:
            os.remove(path)
        except OSError:
            pass

    media_types = {
        "step": "application/step",
        "stp": "application/step",
        "stl": "application/sla",
        "dxf": "application/dxf",
    }
    return FileResponse(
        tmp_path,
        media_type=media_types.get(fmt_clean, "application/octet-stream"),
        filename=f"{safe_name}.{fmt_clean}",
        background=BackgroundTask(_cleanup, tmp_path),
    )


# ==================== AI Dedicated Modeling Bridge ====================

@app.get("/api/ai/spec")
def ai_get_spec() -> Dict[str, Any]:
    guide = AI_GUIDE_PATH.read_text(encoding="utf-8") if AI_GUIDE_PATH.exists() else ""
    return {
        "ok": True,
        "guide": guide,
        "endpoints": [
            {"method": "GET", "path": "/api/ai/spec", "desc": "获取完整 AI 建模指令规范"},
            {"method": "GET", "path": "/api/ai/workspace", "desc": "读取当前桌面窗口源码与最新几何指标"},
            {"method": "POST", "path": "/api/ai/compile", "desc": "无副作用静默试编译并返回精简尺寸体检指标"},
            {"method": "POST", "path": "/api/ai/push", "desc": "编译通过后实时推送代码至用户桌面窗口刷新 3D 视口"},
            {"method": "POST", "path": "/api/ai/export", "desc": "编译并导出 STEP/STL/DXF 至指定本地路径或下载流"},
        ],
    }


@app.get("/api/ai/workspace")
def ai_get_workspace() -> Dict[str, Any]:
    with _state_lock:
        return dict(WORKSPACE_STATE)


@app.post("/api/ai/compile")
def ai_compile(req: CompileRequest) -> JSONResponse:
    res = worker_pool.run_job("compile", source=req.source)
    if not res.get("ok"):
        return JSONResponse(
            status_code=200,
            content={
                "ok": False,
                "error": res.get("error", "编译失败"),
                "line": res.get("line", 1),
            },
        )
    return JSONResponse(status_code=200, content=_compact_summary(res["data"]))


@app.post("/api/ai/push")
def ai_push(req: AIPushRequest) -> JSONResponse:
    mode = req.mode if req.mode in ("replace", "append") else "replace"
    with _state_lock:
        cur_src = WORKSPACE_STATE.get("source", "")
    full_source = (cur_src.rstrip() + "\n\n" + req.source) if (mode == "append" and cur_src.strip()) else req.source

    res = worker_pool.run_job("compile", source=full_source)
    if not res.get("ok"):
        return JSONResponse(
            status_code=422,
            content={
                "ok": False,
                "error": res.get("error", "推送前预编译失败"),
                "line": res.get("line", 1),
            },
        )

    data = res["data"]
    summary = _compact_summary(data)
    with _state_lock:
        AI_PUSH_STATE["rev"] += 1
        AI_PUSH_STATE["source"] = full_source
        AI_PUSH_STATE["mode"] = mode
        AI_PUSH_STATE["fit_camera"] = bool(req.fit_camera)
        AI_PUSH_STATE["compile_result"] = data
        rev = AI_PUSH_STATE["rev"]
        WORKSPACE_STATE.update({
            "source": full_source,
            "ok": True,
            "bbox": summary["bbox"],
            "volume_mm3": summary["volume_mm3"],
            "area_mm2": summary["area_mm2"],
            "solid_count": summary["solid_count"],
            "shell_count": summary["shell_count"],
            "cursor": summary["cursor"],
            "error": "",
            "updated_at": time.time(),
        })

    return JSONResponse(status_code=200, content={"rev": rev, **summary})


@app.get("/api/ai/poll")
def ai_poll(since: int = Query(0, ge=0)) -> Dict[str, Any]:
    with _state_lock:
        if AI_PUSH_STATE["rev"] <= since:
            return {"has_update": False, "rev": AI_PUSH_STATE["rev"]}
        return {
            "has_update": True,
            "rev": AI_PUSH_STATE["rev"],
            "source": AI_PUSH_STATE["source"],
            "mode": AI_PUSH_STATE["mode"],
            "fit_camera": AI_PUSH_STATE["fit_camera"],
            "compile_result": AI_PUSH_STATE["compile_result"],
        }


@app.post("/api/ai/export")
def ai_export(req: AIExportRequest):
    fmt_clean = req.format.lower().strip(".")
    if fmt_clean not in ("step", "stp", "stl", "dxf"):
        raise HTTPException(status_code=400, detail=f"不支持导出格式: {req.format}")

    if req.output_path:
        out_p = Path(req.output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        res = worker_pool.run_job("export", source=req.source, format=fmt_clean, out_path=str(out_p))
        if not res.get("ok"):
            return JSONResponse(status_code=422, content={"ok": False, "error": res.get("error", "导出失败")})
        return JSONResponse(status_code=200, content={
            "ok": True,
            "format": fmt_clean,
            "path": str(out_p),
            "size_bytes": out_p.stat().st_size,
        })

    return export_part(fmt_clean, ExportRequest(source=req.source, filename=req.filename))


# ==================== Native .lcad Project File Endpoints ====================

@app.get("/api/project/state")
def project_state() -> Dict[str, Any]:
    startup_obj: Optional[Dict[str, Any]] = None
    if STARTUP_PROJECT_PATH and os.path.isfile(STARTUP_PROJECT_PATH):
        try:
            raw = Path(STARTUP_PROJECT_PATH).read_text(encoding="utf-8")
            parsed = parse_lcad_project(raw, STARTUP_PROJECT_PATH)
            recent = record_recent_project(STARTUP_PROJECT_PATH)
            comp = _compile_for_project(parsed["source"])
            startup_obj = {
                "path": STARTUP_PROJECT_PATH,
                "name": Path(STARTUP_PROJECT_PATH).name,
                "source": parsed["source"],
                "meta": parsed["meta"],
                "compile_result": comp,
            }
        except Exception:
            recent = get_recent_projects()
    else:
        recent = get_recent_projects()

    return {
        "ok": True,
        "native_dialog": sys.platform == "win32",
        "recent": recent,
        "startup_project": startup_obj,
    }


@app.post("/api/project/open")
def project_open(req: ProjectOpenRequest) -> JSONResponse:
    if req.path:
        chosen_path = os.path.abspath(req.path)
        if not os.path.isfile(chosen_path):
            return JSONResponse(status_code=404, content={"ok": False, "error": f"找不到工程文件: {chosen_path}"})
    else:
        chosen = win32_open_dialog(initial_dir=get_last_dir())
        if not chosen:
            return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})
        chosen_path = os.path.abspath(chosen)

    try:
        raw = Path(chosen_path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = Path(chosen_path).read_text(encoding="gbk", errors="replace")
    except OSError as ex:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"读取工程文件失败: {ex}"})

    parsed = parse_lcad_project(raw, chosen_path)
    recent = record_recent_project(chosen_path)
    comp = _compile_for_project(parsed["source"])
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "cancelled": False,
            "path": chosen_path,
            "name": Path(chosen_path).name,
            "source": parsed["source"],
            "meta": parsed["meta"],
            "compile_result": comp,
            "recent": recent,
        },
    )


@app.post("/api/project/parse")
def project_parse(req: ProjectParseRequest) -> JSONResponse:
    parsed = parse_lcad_project(req.raw_content, None)
    comp = _compile_for_project(parsed["source"])
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "path": None,
            "name": req.filename or parsed["name"],
            "source": parsed["source"],
            "meta": parsed["meta"],
            "compile_result": comp,
        },
    )


@app.post("/api/project/save")
def project_save(req: ProjectSaveRequest) -> JSONResponse:
    if req.path and not req.save_as:
        target_path = os.path.abspath(req.path)
    else:
        init_dir = str(Path(req.path).parent) if req.path and os.path.isdir(str(Path(req.path).parent)) else get_last_dir()
        default_name = Path(req.path).name if req.path else (req.suggested_name or "未命名工程.lcad")
        if not default_name.lower().endswith(".lcad"):
            default_name += ".lcad"
        chosen = win32_save_dialog(
            default_name=default_name,
            initial_dir=init_dir,
            title="保存 LogoCAD 工程文件",
            filters=[("LogoCAD 工程文件 (*.lcad)", "*.lcad"), ("所有文件 (*.*)", "*.*")],
            def_ext="lcad",
        )
        if not chosen:
            return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})
        target_path = os.path.abspath(chosen)

    meta_dict = dict(req.meta or {})
    meta_dict["name"] = Path(target_path).name
    formatted = format_lcad_project(req.source, meta_dict)

    try:
        Path(target_path).parent.mkdir(parents=True, exist_ok=True)
        Path(target_path).write_text(formatted, encoding="utf-8")
    except OSError as ex:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"保存工程失败: {ex}"})

    recent = record_recent_project(target_path)
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "cancelled": False,
            "path": target_path,
            "name": Path(target_path).name,
            "saved_content": formatted,
            "recent": recent,
        },
    )


@app.post("/api/project/export-dialog")
def project_export_dialog(req: ProjectExportDialogRequest) -> JSONResponse:
    fmt_clean = req.format.lower().strip(".")
    if fmt_clean not in ("step", "stp", "stl", "dxf"):
        raise HTTPException(status_code=400, detail=f"不支持导出格式: {req.format}")
    if fmt_clean == "stp":
        fmt_clean = "step"

    filters_map = {
        "step": [("STEP 解析实体 (*.step;*.stp)", "*.step;*.stp"), ("所有文件 (*.*)", "*.*")],
        "dxf": [("DXF 二维轮廓 (*.dxf)", "*.dxf"), ("所有文件 (*.*)", "*.*")],
        "stl": [("STL 三维打印网格 (*.stl)", "*.stl"), ("所有文件 (*.*)", "*.*")],
    }
    stem = Path(req.suggested_name or "logocad_part").stem or "logocad_part"
    chosen = win32_save_dialog(
        default_name=f"{stem}.{fmt_clean}",
        initial_dir=get_last_dir(),
        title=f"导出 {fmt_clean.upper()} 文件",
        filters=filters_map[fmt_clean],
        def_ext=fmt_clean,
    )
    if not chosen:
        return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})

    out_path = os.path.abspath(chosen)
    res = worker_pool.run_job("export", source=req.source, format=fmt_clean, out_path=out_path)
    if not res.get("ok"):
        return JSONResponse(status_code=422, content={"ok": False, "error": res.get("error", "导出失败")})
    record_last_dir(out_path)
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "cancelled": False,
            "path": out_path,
            "name": Path(out_path).name,
            "size_bytes": Path(out_path).stat().st_size,
        },
    )


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
