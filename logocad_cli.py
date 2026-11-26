"""AI-ready CLI bridge for LogoCAD: spec inspection, B-Rep validation, STEP/STL/DXF export, and live window push."""

from __future__ import annotations

import argparse
import contextlib
import json
import multiprocessing
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


@contextlib.contextmanager
def _suppress_c_stdout():
    """Redirect OS fd 1 (C/C++ OpenCASCADE transfer banners) so CLI stdout remains pure JSON."""
    sys.stdout.flush()
    try:
        orig_fd = os.dup(1)
    except OSError:
        yield
        return
    try:
        devnull_fd = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull_fd, 1)
        finally:
            os.close(devnull_fd)
        yield
    finally:
        sys.stdout.flush()
        os.dup2(orig_fd, 1)
        os.close(orig_fd)


_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from OCP.BRepCheck import BRepCheck_Analyzer

from backend import get_bundle_dir
from backend.kernel3d import ExecutionError, compile_source, export_model
from backend.lexer_parser import SyntaxParseError

BASE_DIR = get_bundle_dir()


def _read_source(file_arg: str | None, code_arg: str | None) -> str:
    if code_arg is not None:
        return code_arg.replace("\\n", "\n")
    if file_arg and file_arg != "-":
        return Path(file_arg).read_text(encoding="utf-8")
    return sys.stdin.read()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="LogoCAD AI 建模直调命令行工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("spec", help="输出 AI_MODELING_GUIDE.md 全文")

    p_val = sub.add_parser("validate", help="编译并校验几何有效性，返回紧凑 JSON 指标")
    p_val.add_argument("file", nargs="?", help="LogoCAD 脚本路径（传 '-' 从标准输入读取）")
    p_val.add_argument("--code", help="直接传入 LogoCAD 源码字符串（支持 \\n 换行）")

    p_exp = sub.add_parser("export", help="编译并无损导出 STEP / STL / DXF")
    p_exp.add_argument("file", nargs="?", help="LogoCAD 脚本路径")
    p_exp.add_argument("-o", "--out", required=True, help="输出文件路径 (.step/.stl/.dxf)")
    p_exp.add_argument("--code", help="直接传入 LogoCAD 源码字符串")

    p_push = sub.add_parser("push", help="将代码推送至正在运行的 LogoCAD 窗口")
    p_push.add_argument("file", nargs="?", help="LogoCAD 脚本路径")
    p_push.add_argument("--code", help="直接传入 LogoCAD 源码字符串")
    p_push.add_argument("--append", action="store_true", help="追加到当前代码末尾而非覆盖")
    p_push.add_argument("--port", type=int, default=8765, help="LogoCAD 服务端口（默认 8765）")
    p_push.add_argument("--no-fit", action="store_true", help="不自动重置相机视角")

    args = parser.parse_args()

    if args.cmd == "spec":
        guide = (BASE_DIR / "AI_MODELING_GUIDE.md").read_text(encoding="utf-8")
        print(guide)
        return 0

    if args.cmd == "validate":
        src = _read_source(args.file, args.code)
        try:
            res = compile_source(src, include_render=True)
            parts = res["_parts"]
            valid = all(BRepCheck_Analyzer(p.shape).IsValid() for p in parts)
            m = res["model"]
            out = {
                "ok": True,
                "valid_brep": valid,
                "elapsed_ms": res["elapsed_ms"],
                "solid_count": m["solid_count"],
                "shell_count": m["shell_count"],
                "bbox": m["bbox"],
                "volume_mm3": m["volume_mm3"],
                "area_mm2": m["area_mm2"],
                "cursor": res["cursor"],
            }
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        except (SyntaxParseError, ExecutionError) as ex:
            print(json.dumps({"ok": False, "line": ex.line, "error": str(ex)}, ensure_ascii=False, indent=2))
            return 1

    if args.cmd == "export":
        src = _read_source(args.file, args.code)
        out_path = Path(args.out)
        fmt = out_path.suffix.lstrip(".") or "step"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with _suppress_c_stdout():
                res = export_model(src, fmt, str(out_path))
            res["size_bytes"] = out_path.stat().st_size
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        except (SyntaxParseError, ExecutionError) as ex:
            print(json.dumps({"ok": False, "line": ex.line, "error": str(ex)}, ensure_ascii=False, indent=2))
            return 1

    if args.cmd == "push":
        src = _read_source(args.file, args.code)
        payload = json.dumps({
            "source": src,
            "mode": "append" if args.append else "replace",
            "fit_camera": not args.no_fit,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{args.port}/api/ai/push",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                print(resp.read().decode("utf-8"))
                return 0
        except urllib.error.HTTPError as ex:
            print(ex.read().decode("utf-8", errors="ignore"))
            return 1
        except Exception as ex:
            print(json.dumps({"ok": False, "error": f"连接 LogoCAD 服务失败: {ex}"}, ensure_ascii=False))
            return 1

    return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
