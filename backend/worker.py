"""Pre-warmed persistent CAD subprocess worker with watchdog timeout (never freezes server)."""

from __future__ import annotations

import multiprocessing
import queue
import threading
import traceback
from typing import Any, Dict

from .kernel3d import ExecutionError, compile_source, export_model
from .lexer_parser import SyntaxParseError


def _worker_loop(req_q: multiprocessing.Queue, resp_q: multiprocessing.Queue) -> None:
    while True:
        item = req_q.get()
        if item is None:
            break
        job_id = item["id"]
        op = item["op"]
        try:
            if op == "compile":
                res = compile_source(item["source"], include_render=True)
                res.pop("_parts", None)
                resp_q.put({"id": job_id, "ok": True, "data": res})
            elif op == "export":
                res = export_model(item["source"], item["format"], item["out_path"])
                resp_q.put({"id": job_id, "ok": True, "data": res})
            else:
                resp_q.put({"id": job_id, "ok": False, "error": f"未知操作: {op}", "line": 1})
        except SyntaxParseError as ex:
            resp_q.put({"id": job_id, "ok": False, "error": str(ex), "line": ex.line})
        except ExecutionError as ex:
            resp_q.put({"id": job_id, "ok": False, "error": str(ex), "line": ex.line})
        except Exception as ex:
            resp_q.put({
                "id": job_id,
                "ok": False,
                "error": f"几何计算异常: {ex}",
                "line": 1,
                "trace": traceback.format_exc(),
            })


class WatchdogWorkerPool:
    """Keeps one warm OpenCASCADE subprocess alive; kills and restarts on timeout."""

    def __init__(self, timeout_sec: float = 8.0):
        self.timeout_sec = timeout_sec
        self._ctx = multiprocessing.get_context("spawn")
        self._lock = threading.Lock()
        self._proc: multiprocessing.Process | None = None
        self._req_q: multiprocessing.Queue | None = None
        self._resp_q: multiprocessing.Queue | None = None
        self._counter = 0

    def start(self) -> None:
        with self._lock:
            self._ensure_alive_locked()

    def _ensure_alive_locked(self) -> None:
        if self._proc is not None and self._proc.is_alive():
            return
        self._req_q = self._ctx.Queue()
        self._resp_q = self._ctx.Queue()
        self._proc = self._ctx.Process(target=_worker_loop, args=(self._req_q, self._resp_q), daemon=True)
        self._proc.start()

    def _kill_and_reset_locked(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.is_alive():
                    self._proc.kill()
                    self._proc.join(timeout=1.0)
            except Exception:
                pass
        self._proc = None
        self._req_q = None
        self._resp_q = None

    def run_job(self, op: str, **payload: Any) -> Dict[str, Any]:
        with self._lock:
            self._ensure_alive_locked()
            self._counter += 1
            job_id = self._counter
            assert self._req_q is not None and self._resp_q is not None
            self._req_q.put({"id": job_id, "op": op, **payload})
            try:
                while True:
                    msg = self._resp_q.get(timeout=self.timeout_sec)
                    if msg.get("id") == job_id:
                        return msg
            except queue.Empty:
                self._kill_and_reset_locked()
                self._ensure_alive_locked()
                return {
                    "id": job_id,
                    "ok": False,
                    "error": f"几何计算超时（>{self.timeout_sec:.1f}s 已自动熔断防死机），请减小 REPEAT 步数或检查布尔特征。",
                    "line": 1,
                }

    def stop(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.is_alive() and self._req_q is not None:
                try:
                    self._req_q.put(None)
                    self._proc.join(timeout=1.0)
                except Exception:
                    pass
            self._kill_and_reset_locked()
