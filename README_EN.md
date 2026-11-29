<p>
  <strong>Logo Suite</strong> &nbsp;·&nbsp;
  <strong>I · LogoCAD</strong> (Parametric CAD) &nbsp;/&nbsp;
  <a href="https://github.com/systemsssx/logocut">II · LogoCut</a> (Scripted Video) &nbsp;/&nbsp;
  <a href="https://github.com/systemsssx/logoview">III · LogoView</a> (3D Inspection)
</p>

# LogoCAD · I

> Interactive Blueprint Monograph: **[https://systemsssx.github.io/logocad/](https://systemsssx.github.io/logocad/)** · [简体中文](README.md) · [Download v2.2.0](https://github.com/systemsssx/logocad/releases/tag/v2.2.0) · [AI Spec](AI_MODELING_GUIDE.md) · [Discussions](https://github.com/systemsssx/logocad/discussions)

A local Windows parametric CAD workbench driven by a **3D spatial cursor** and backed by **OpenCASCADE 7.9.3** for analytic B-Rep surfaces, true circular arcs, and industrial fillets.

![LogoCAD · I Flanged Bearing Seat](docs/screenshots/01-flange-bearing.png)

---

### Cursor-First Geometry, Zero Matrix Headaches

```text
CIRCLE 72 FILL               // Cut central bore in 2D before extruding
CIRCLE 24 ERASE
BODY { UP 10 }

SET "flange_top"             // Save local cursor frame on flange face
REPEAT 6 AS i
  RESET "flange_top"
  ROTATE Z (i * 60)
  GO 27
  CBORE "M4" THROUGH         // 6 standard M4 counterbores on Ø54mm PCD
END
```

---

### Architecture at a Glance

| Layer | Design |
| :--- | :--- |
| **3D Local Cursor** | `SET / RESET / SAVE` named poses; press `T` to align camera orthogonally to the active tilted sketch plane |
| **Wire Shell vs. Solid** | Profiles without `FILL` loft into open zero-thickness shells (`THICKEN` for uniform wall); `FILL + ERASE` cuts planar holes cleanly in 2D |
| **B-Rep Kernel & Safety** | Analytic arcs + smooth C2 NURBS lofting inside a pre-warmed worker subprocess with an 8-second timeout watchdog |
| **Plain-Text Projects** | `.lcad` files stay diff-friendly while storing viewport camera & clipping states in `@META` headers; exports `.STEP`, `.DXF`, `.STL` |
| **AI Bridge** | Ships `AI_MODELING_GUIDE.md`, `logocad_cli.py`, and local `:8765` push API backed by a 120-step undo stack |

---

### Download & CLI (Windows 10 / 11 x64)

Grab `LogoCAD_Portable_Win64.zip` (`150.73 MB`) from **[Releases v2.2.0](https://github.com/systemsssx/logocad/releases/tag/v2.2.0)** and launch `LogoCAD.exe` directly (includes `LogoCAD-CLI.exe`, no separate Python/OCCT install needed).

- **SHA256**: `16EB708CE1F8371CF7AD847B8783650633E0047024B549C1F42D6C08C3CC02A4`

```powershell
python launch_logocad.py
python logocad_cli.py validate presets\01_flanged_bearing_seat.lcad
python logocad_cli.py export presets\04_helical_gear.lcad -o gear.step
python logocad_cli.py push presets\01_flanged_bearing_seat.lcad
```
