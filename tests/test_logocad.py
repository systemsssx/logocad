"""End-to-end automated tests for LogoCAD parser, 2D sketcher, 3D OpenCASCADE kernel, and CAD exports."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.GeomAbs import GeomAbs_BSplineSurface, GeomAbs_Plane
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from fastapi.testclient import TestClient

import backend.project_io as project_io
import backend.server as server_mod
from backend.kernel3d import compile_source, export_model
from backend.parts_catalog import INDUSTRIAL_PARTS
from backend.server import app


class TestLogoCAD(unittest.TestCase):
    def test_all_presets_compile_valid_fast(self):
        preset_files = sorted((ROOT / "presets").glob("*.lcad"))
        self.assertGreaterEqual(len(preset_files), 5)
        for pf in preset_files:
            src = pf.read_text(encoding="utf-8")
            res = compile_source(src, include_render=True)
            self.assertTrue(res["ok"], pf.name)
            self.assertLess(res["elapsed_ms"], 3500.0, f"{pf.name} took {res['elapsed_ms']} ms")
            parts = res["_parts"]
            self.assertGreaterEqual(len(parts), 1, pf.name)
            for p in parts:
                self.assertTrue(BRepCheck_Analyzer(p.shape).IsValid(), f"{pf.name} invalid B-Rep")
            m = res["model"]
            self.assertGreater(m["volume_mm3"], 10.0, pf.name)
            self.assertGreater(sum(pt["triCount"] for pt in m["parts"]), 20, pf.name)
            print(f"[PRESET OK] {pf.name}: {res['elapsed_ms']} ms, vol={m['volume_mm3']} mm3")

    def test_nurbs_dome_no_staircase_facets(self):
        src = """
        CIRCLE 40 FILL
        VAR steps = 16
        BODY
          REPEAT steps AS i
            VAR t = (i + 1) / steps
            UP 1.25
            SCALE_TO sqrt(max(0.0, 1 - t * t))
          END
        DONE
        """
        res = compile_source(src, include_render=False)
        shape = res["_parts"][0].shape
        self.assertTrue(BRepCheck_Analyzer(shape).IsValid())
        # Verify dome surface uses smooth BSpline surface rather than 16 planar ring segments
        exp = TopExp_Explorer(shape, TopAbs_FACE)
        plane_count = 0
        smooth_count = 0
        while exp.More():
            f = TopoDS.Face_s(exp.Current())
            surf = BRepAdaptor_Surface(f)
            st = surf.GetType()
            if st == GeomAbs_Plane:
                plane_count += 1
            elif st == GeomAbs_BSplineSurface:
                smooth_count += 1
            exp.Next()
        self.assertEqual(plane_count, 1, "Only bottom cap should be planar")
        self.assertGreaterEqual(smooth_count, 1, "Dome cap should be smooth BSpline surface")

    def test_draw_arc_fill_erase_shell2d_and_hull2d(self):
        src = """
        DRAW
          GO 30
          ARC 10 90
          GO 20
          TURN 90
          GO 30
          CLOSE
        DONE
        FILL
        SHELL2D 2.5
        BODY
          UP 12
        DONE
        """
        res = compile_source(src, include_render=True)
        shape = res["_parts"][0].shape
        self.assertTrue(BRepCheck_Analyzer(shape).IsValid())
        self.assertGreater(res["model"]["volume_mm3"], 100.0)

        src_hull = """
        CIRCLE 20 AT(-20, 0) FILL
        CIRCLE 12 AT(20, 0) FILL
        HULL2D
        CIRCLE 10 AT(-20, 0) ERASE
        CIRCLE 6 AT(20, 0) ERASE
        BODY UP 6 DONE
        """
        res2 = compile_source(src_hull, include_render=True)
        self.assertTrue(BRepCheck_Analyzer(res2["_parts"][0].shape).IsValid())
        self.assertGreater(res2["model"]["volume_mm3"], 2000.0)

    def test_set_reset_save_and_batch_cut(self):
        src = """
        BOX 60 40 10
        SET "top"
        UP 10
        SET
        CUT
          REPEAT 4 AS i
            RESET
            RIGHT (i * 12 - 18)
            DRILL 5 THROUGH
          END
        END
        SAVE
          RESET "top"
          UP 10
          RIGHT 15
          WEDGE 12 10 14
        END
        """
        res = compile_source(src, include_render=True)
        shape = res["_parts"][0].shape
        self.assertTrue(BRepCheck_Analyzer(shape).IsValid())
        # Verify cursor returned to z=10 (where SAVE began) after SAVE exit
        self.assertAlmostEqual(res["cursor"]["pos"][2], 10.0, places=3)

    def test_step_stl_dxf_export_and_step_roundtrip_accuracy(self):
        src = (ROOT / "presets" / "01_flanged_bearing_seat.lcad").read_text(encoding="utf-8")
        res = compile_source(src, include_render=True)
        orig_vol = res["model"]["volume_mm3"]

        with tempfile.TemporaryDirectory() as tmpd:
            step_path = os.path.join(tmpd, "part.step")
            stl_path = os.path.join(tmpd, "part.stl")
            dxf_path = os.path.join(tmpd, "part.dxf")

            export_model(src, "step", step_path)
            export_model(src, "stl", stl_path)
            export_model(src, "dxf", dxf_path)

            self.assertGreater(os.path.getsize(step_path), 1000)
            self.assertGreater(os.path.getsize(stl_path), 1000)
            self.assertGreater(os.path.getsize(dxf_path), 500)

            reimported = cq.importers.importStep(step_path)
            re_vol = reimported.val().Volume()
            rel_err = abs(re_vol - orig_vol) / orig_vol
            self.assertLess(rel_err, 1e-4, f"STEP roundtrip volume mismatch: {re_vol} vs {orig_vol}")

    def test_worker_pool_and_fastapi_endpoints(self):
        with TestClient(app) as client:
            r_health = client.get("/api/health")
            self.assertEqual(r_health.status_code, 200)
            self.assertTrue(r_health.json().get("ok"))

            r_presets = client.get("/api/presets")
            self.assertEqual(r_presets.status_code, 200)
            presets = r_presets.json().get("presets", [])
            self.assertGreaterEqual(len(presets), 5)

            r_comp = client.post("/api/compile", json={"source": presets[0]["source"]})
            self.assertEqual(r_comp.status_code, 200)
            comp_data = r_comp.json()
            self.assertTrue(comp_data.get("ok"))
            self.assertGreater(comp_data["model"]["volume_mm3"], 100.0)
            self.assertGreater(len(comp_data["line_snapshots"]), 3)

            r_step = client.post(
                "/api/export/step",
                json={"source": presets[0]["source"], "filename": "test_flange"},
            )
            self.assertEqual(r_step.status_code, 200)
            self.assertGreater(len(r_step.content), 1000)
            self.assertIn("ISO-10303-21", r_step.content[:200].decode("ascii", errors="ignore"))

            # Verify 18-part catalog endpoint & AI bridge endpoints
            r_parts = client.get("/api/parts")
            self.assertEqual(r_parts.status_code, 200)
            self.assertEqual(len(r_parts.json().get("parts", [])), 18)

            r_spec = client.get("/api/ai/spec")
            self.assertEqual(r_spec.status_code, 200)
            self.assertIn("FILL", r_spec.json()["guide"])

            r_ai_comp = client.post("/api/ai/compile", json={"source": "CIRCLE 6\nBODY\n  UP 6\nDONE"})
            self.assertEqual(r_ai_comp.status_code, 200)
            ai_c = r_ai_comp.json()
            self.assertTrue(ai_c["ok"])
            self.assertEqual(ai_c["solid_count"], 0)
            self.assertEqual(ai_c["shell_count"], 1)
            self.assertEqual(ai_c["volume_mm3"], 0.0)

            r_push = client.post("/api/ai/push", json={"source": "CIRCLE 12 FILL\nBODY\n  UP 10\nDONE", "mode": "replace"})
            self.assertEqual(r_push.status_code, 200)
            push_d = r_push.json()
            self.assertTrue(push_d["ok"])
            self.assertEqual(push_d["solid_count"], 1)

            r_poll = client.get("/api/ai/poll?since=0")
            self.assertEqual(r_poll.status_code, 200)
            self.assertTrue(r_poll.json()["has_update"])
            self.assertEqual(r_poll.json()["rev"], push_d["rev"])

            with tempfile.TemporaryDirectory() as tmpd:
                ai_step = os.path.join(tmpd, "ai_part.step")
                r_ai_exp = client.post(
                    "/api/ai/export",
                    json={"source": "BOX 20 20 10", "format": "step", "output_path": ai_step},
                )
                self.assertEqual(r_ai_exp.status_code, 200)
                self.assertGreater(r_ai_exp.json()["size_bytes"], 1000)

    def test_wire_vs_face_strict_separation_and_thicken(self):
        # Unfilled circle -> open cylindrical shell, zero volume, area = 2*pi*r*h = 113.097
        r_wire = compile_source("CIRCLE 6\nBODY\n  UP 6\nDONE")
        mw = r_wire["model"]
        self.assertEqual(mw["solid_count"], 0)
        self.assertEqual(mw["shell_count"], 1)
        self.assertEqual(mw["volume_mm3"], 0.0)
        self.assertAlmostEqual(mw["area_mm2"], 113.097, places=2)
        self.assertTrue(mw["parts"][0]["isShell"])
        self.assertEqual(r_wire["sketch"]["kind"], "wire")

        # Filled circle -> closed solid cylinder, volume = pi*r^2*h = 169.646
        r_solid = compile_source("CIRCLE 6 FILL\nBODY\n  UP 6\nDONE")
        ms = r_solid["model"]
        self.assertEqual(ms["solid_count"], 1)
        self.assertEqual(ms["shell_count"], 0)
        self.assertAlmostEqual(ms["volume_mm3"], 169.646, places=2)
        self.assertFalse(ms["parts"][0]["isShell"])
        self.assertEqual(r_solid["sketch"]["kind"], "face")

        # Open straight line -> 300 mm^2 flat surface sheet
        r_line = compile_source("DRAW\n  GO 30\nDONE\nBODY\n  UP 10\nDONE")
        ml = r_line["model"]
        self.assertEqual(ml["solid_count"], 0)
        self.assertEqual(ml["shell_count"], 1)
        self.assertAlmostEqual(ml["area_mm2"], 300.0, places=2)

        # Thicken thin shell -> solid
        r_thick = compile_source("CIRCLE 12\nBODY\n  UP 10\nDONE\nTHICKEN 1.5")
        self.assertEqual(r_thick["model"]["solid_count"], 1)
        self.assertTrue(BRepCheck_Analyzer(r_thick["_parts"][0].shape).IsValid())

    def test_all_18_industrial_parts_and_append_composition(self):
        self.assertEqual(len(INDUSTRIAL_PARTS), 18)
        for pt in INDUSTRIAL_PARTS:
            res = compile_source(pt["source"], include_render=True)
            self.assertEqual(res["model"]["solid_count"], 1, f"{pt['id']} did not produce solid")
            for p in res["_parts"]:
                self.assertTrue(BRepCheck_Analyzer(p.shape).IsValid(), f"{pt['id']} invalid B-Rep")

        # Append two parts sequentially at different cursor heights without overwriting
        combined = (
            INDUSTRIAL_PARTS[0]["source"]
            + "\nUP 25\n"
            + INDUSTRIAL_PARTS[1]["source"]
        )
        res_comb = compile_source(combined, include_render=True)
        self.assertGreaterEqual(res_comb["model"]["solid_count"], 1)
        self.assertGreater(res_comb["model"]["volume_mm3"], 2000.0)

    def test_logocad_cli_validate_and_export(self):
        cli_path = str(ROOT / "logocad_cli.py")
        p1 = subprocess.run(
            [sys.executable, cli_path, "validate", "--code", "CIRCLE 20 FILL\\nBODY\\n  UP 10\\nDONE"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        data = json.loads(p1.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["valid_brep"])
        self.assertAlmostEqual(data["volume_mm3"], 3141.593, places=1)

        with tempfile.TemporaryDirectory() as tmpd:
            out_step = os.path.join(tmpd, "cli_out.step")
            p2 = subprocess.run(
                [sys.executable, cli_path, "export", "--code", "BOX 10 10 10", "-o", out_step],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            exp_data = json.loads(p2.stdout)
            self.assertTrue(exp_data["ok"])
            self.assertGreater(exp_data["size_bytes"], 500)

    def test_lcad_project_format_roundtrip_and_api(self):
        src_code = "// 参数化轴套\nCIRCLE 24 FILL\nCIRCLE 12 ERASE\nBODY\n  UP 14\nDONE"
        meta_in = {
            "theme": "walnut-night",
            "splitRatio": 0.65,
            "viewport": {
                "camPos": [110.0, -80.0, 95.0],
                "target": [0.0, 0.0, 7.0],
                "camUp": [0.0, 0.0, 1.0],
                "isOrtho": True,
                "orthoHalfH": 42.5,
                "transparent": True,
                "opacity": 0.45,
                "wireframe": True,
                "edges": True,
                "section": {"enabled": True, "axis": "Z", "ratio": 0.52},
            },
            "editor": {"cursorLine": 4},
        }
        formatted = project_io.format_lcad_project(src_code, meta_in)
        self.assertTrue(formatted.startswith("// @LOGOCAD-PROJECT v1\n// @META "))
        # Idempotent re-formatting preserves single header & clean code
        formatted2 = project_io.format_lcad_project(formatted, meta_in)
        self.assertEqual(formatted2.count("// @LOGOCAD-PROJECT v1"), 1)

        parsed = project_io.parse_lcad_project(formatted, "C:/tmp/bushing.lcad")
        self.assertEqual(parsed["source"].strip(), src_code.strip())
        self.assertEqual(parsed["meta"]["theme"], "walnut-night")
        self.assertTrue(parsed["meta"]["viewport"]["transparent"])
        self.assertTrue(parsed["meta"]["viewport"]["wireframe"])
        self.assertEqual(parsed["meta"]["editor"]["cursorLine"], 4)

        # Compiler accepts .lcad project text directly (metadata headers are // comments)
        comp = compile_source(formatted, include_render=True)
        self.assertTrue(comp["ok"])
        self.assertEqual(comp["model"]["solid_count"], 1)
        self.assertGreater(comp["model"]["volume_mm3"], 4500.0)

        with tempfile.TemporaryDirectory() as tmpd:
            orig_state_fn = project_io._state_file_path
            orig_startup = server_mod.STARTUP_PROJECT_PATH
            project_io._state_file_path = lambda: pathlib.Path(tmpd) / "state.json"
            try:
                proj_path = os.path.join(tmpd, "test_shaft.lcad")
                with TestClient(app) as client:
                    r_save = client.post(
                        "/api/project/save",
                        json={"path": proj_path, "source": src_code, "meta": meta_in},
                    )
                    self.assertEqual(r_save.status_code, 200)
                    sd = r_save.json()
                    self.assertTrue(sd["ok"] and not sd["cancelled"])
                    self.assertTrue(os.path.isfile(proj_path))

                    r_open = client.post("/api/project/open", json={"path": proj_path})
                    self.assertEqual(r_open.status_code, 200)
                    od = r_open.json()
                    self.assertTrue(od["ok"] and od["meta"]["theme"] == "walnut-night")
                    self.assertTrue(od["compile_result"]["ok"])
                    self.assertEqual(len(od["recent"]), 1)

                    r_parse = client.post(
                        "/api/project/parse",
                        json={"raw_content": formatted, "filename": "dragged.lcad"},
                    )
                    self.assertEqual(r_parse.status_code, 200)
                    pd = r_parse.json()
                    self.assertTrue(pd["ok"] and pd["name"] == "dragged.lcad")
                    self.assertTrue(pd["compile_result"]["ok"])

                    server_mod.set_startup_project(proj_path)
                    r_st = client.get("/api/project/state")
                    self.assertEqual(r_st.status_code, 200)
                    std = r_st.json()
                    self.assertIsNotNone(std["startup_project"])
                    self.assertEqual(std["startup_project"]["name"], "test_shaft.lcad")
            finally:
                project_io._state_file_path = orig_state_fn
                server_mod.STARTUP_PROJECT_PATH = orig_startup


if __name__ == "__main__":
    unittest.main()
