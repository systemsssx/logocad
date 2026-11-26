> **Interactive Project Blog: [https://systemsssx.github.io/logocad/](https://systemsssx.github.io/logocad/)**
>
> **[简体中文](README.md) | [English](README_EN.md) | [Download Portable](https://github.com/systemsssx/logocad/releases/tag/v2.2.0) | [AI Modeling Guide](AI_MODELING_GUIDE.md) | [Changelog](CHANGELOG.md)**

# LogoCAD

A local code-driven parametric CAD workbench combining a 3D turtle cursor with the OpenCASCADE B-Rep kernel.

[![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-162024)](https://github.com/systemsssx/logocad/releases)
[![release](https://img.shields.io/badge/release-v2.2.0-14635C)](https://github.com/systemsssx/logocad/releases/tag/v2.2.0)
[![blog](https://img.shields.io/badge/docs-HTML%20Blog-9A7B4F)](https://systemsssx.github.io/logocad/)

---

## Highlights

- **3D cursor instead of mental matrix math**: Move along local axes, pitch upright onto side walls, save named anchors (`SET / RESET / SAVE`), and press `T` to snap the camera perpendicular to the active sketch plane.
- **Strict Wire vs. Face geometry**: Unfilled contours sweep into zero-thickness surface shells (ready for `THICKEN`); filled profiles sweep into solids. Carve planar holes in 2D (`FILL` + `ERASE`) before extruding to avoid brittle 3D coplanar booleans.
- **True B-Rep & lossless export**: Preserves analytical circles/arcs, builds smooth C2 NURBS lofts, isolates geometry computation in a watchdog subprocess, and exports clean `.STEP`, `.DXF`, and `.STL`.
- **Plain-text `.lcad` projects & native AI bridge**: Stores camera pose and viewport state in readable header comments, ships an appendable library of industrial components, and lets AI agents validate, export, or live-push parts into the open window (with full undo support).

---

## Screenshots

| Flanged Bearing Seat (Split Workbench) | Helical Gear (Transparent + Mesh) |
| :---: | :---: |
| ![Flange Bearing](docs/screenshots/01-flange-bearing.png) | ![Helical Gear](docs/screenshots/02-helical-gear-wire.png) |
| **NURBS Dome Section (Night Theme)** | **Appendable Industrial Parts Codex** |
| ![Dome Cut](docs/screenshots/03-dome-nurbs-night.png) | ![Parts Codex](docs/screenshots/04-parts-catalog.png) |

---

## Download & Run

Download `LogoCAD_Portable_Win64.zip` (`150.73 MB`) from [Releases v2.2.0](https://github.com/systemsssx/logocad/releases/tag/v2.2.0), extract, and run `LogoCAD.exe` (includes `LogoCAD-CLI.exe` for agents).

Or run from source:
```powershell
python launch_logocad.py
python logocad_cli.py validate presets\01_flanged_bearing_seat.lcad
```

Built with [OpenCASCADE (OCP)](https://dev.opencascade.org/), [Shapely](https://shapely.readthedocs.io/), [ezdxf](https://ezdxf.readthedocs.io/), [Three.js](https://threejs.org/), and [FastAPI](https://fastapi.tiangolo.com/). All rights reserved.
