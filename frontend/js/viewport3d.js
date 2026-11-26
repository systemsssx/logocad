/**
 * LogoCAD 3D Engineering Viewport (Three.js WebGL2)
 * - Left-mouse orbit (world Z-up turntable without polar lock)
 * - Right/Middle-mouse & Shift+Left pan
 * - True CAD focus-point zoom under cursor (both Perspective & Orthographic)
 * - Dual-pass BackSide/FrontSide transparent view with live opacity slider
 * - Independent Triangle Mesh wireframe overlay (works simultaneously with Transparent view)
 * - B-Rep analytical edge ink rendering, section cut plane, and click caliper measurement
 * - Press 'T' (or toolbar button) for smooth perpendicular view of active 2D sketch plane
 */

import * as THREE from '../vendor/three.module.js';

const WORLD_Z = new THREE.Vector3(0, 0, 1);

export class LogoCADViewport {
  constructor(containerEl, compassSvgEl, callbacks = {}) {
    this.container = containerEl;
    this.compassSvg = compassSvgEl;
    this.callbacks = callbacks;

    this.width = Math.max(320, containerEl.clientWidth || 800);
    this.height = Math.max(240, containerEl.clientHeight || 600);

    // Camera & Orbit State (Z-up CAD space)
    this.isOrtho = false;
    this.target = new THREE.Vector3(0, 0, 10);
    this.camPos = new THREE.Vector3(95, -95, 78);
    this.camUp = new THREE.Vector3(0, 0, 1);
    this._reorthogonalizeUp();
    this.orthoHalfH = 55;

    this.perspCam = new THREE.PerspectiveCamera(38, this.width / this.height, 0.2, 16000);
    this.orthoCam = new THREE.OrthographicCamera(-55, 55, 55, -55, -8000, 16000);

    // Visual modes
    this.transparentMode = false;
    this.opacity = 0.38;
    this.wireframeMode = false;
    this.edgesVisible = true;
    this.themeName = 'parchment';
    this.sectionState = { enabled: false, axis: 'Z', ratio: 0.5 };
    this.modelBBox = { min: [-30, -30, 0], max: [30, 30, 30], size: [60, 60, 30], center: [0, 0, 15] };

    // Active cursor & sketch state
    this.cursorState = {
      pos: [0, 0, 0],
      x: [1, 0, 0],
      y: [0, 1, 0],
      z: [0, 0, 1],
    };
    this.sketchState = { loops: [], pending: [], bbox: [0, 0, 0, 0], area: 0 };
    this.partRecords = []; // [{ group, geom, solidOpaque, solidBack, solidFront, triWire, brepLines, edgeInfo, baseColor }]

    // Smooth camera animation state
    this.anim = null;
    this.preSketchView = null;

    // Mouse interaction state
    this.dragMode = null; // 'orbit' | 'pan' | null
    this.dragMoved = false;
    this.lastMouse = { x: 0, y: 0 };
    this.raycaster = new THREE.Raycaster();
    this.raycaster.params.Line = { threshold: 1.8 };

    this._initRendererAndScene();
    this._bindEvents();
    this._syncCameras();
    this._startLoop();
  }

  _initRendererAndScene() {
    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      powerPreference: 'high-performance',
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(this.width, this.height);
    this.renderer.localClippingEnabled = true;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.container.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();

    // Procedural Studio PMREM Environment (no external HDR)
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    const envScene = new THREE.Scene();
    envScene.background = new THREE.Color(0xd8ccb4);
    const panelGeo = new THREE.PlaneGeometry(18, 18);
    const mkPanel = (hex, x, y, z, lx, ly, lz) => {
      const m = new THREE.Mesh(panelGeo, new THREE.MeshBasicMaterial({ color: hex, side: THREE.DoubleSide }));
      m.position.set(x, y, z);
      m.lookAt(lx, ly, lz);
      envScene.add(m);
    };
    mkPanel(0xfff4df, 10, -10, 16, 0, 0, 0);
    mkPanel(0xd8e0e8, -14, 10, 12, 0, 0, 0);
    mkPanel(0xc29b61, 0, 14, -8, 0, 0, 0);
    this.scene.environment = pmrem.fromScene(envScene, 0.04).texture;
    pmrem.dispose();

    // Sculptural 3-point CAD lighting
    const hemi = new THREE.HemisphereLight(0xf6ecd8, 0x6d5a42, 0.72);
    this.scene.add(hemi);

    const keyLight = new THREE.DirectionalLight(0xfff5e4, 1.35);
    keyLight.position.set(140, -110, 210);
    this.scene.add(keyLight);

    const fillLight = new THREE.DirectionalLight(0xd9e1e8, 0.65);
    fillLight.position.set(-160, 130, 90);
    this.scene.add(fillLight);

    const rimLight = new THREE.DirectionalLight(0xe0c088, 0.48);
    rimLight.position.set(20, 180, -80);
    this.scene.add(rimLight);

    // Clipping plane for section view
    this.clipPlane = new THREE.Plane(new THREE.Vector3(0, 0, -1), 1e6);

    // Ground drafting grid in XY plane (Z=0)
    this.gridGroup = new THREE.Group();
    const grid = new THREE.GridHelper(240, 24, 0x7c6443, 0x9e8765);
    grid.rotation.x = Math.PI / 2;
    grid.material.transparent = true;
    grid.material.opacity = 0.28;
    this.gridGroup.add(grid);

    // Subtle XY origin hairlines
    const mkDatum = (p1, p2, col) => {
      const g = new THREE.BufferGeometry().setFromPoints([p1, p2]);
      return new THREE.Line(g, new THREE.LineBasicMaterial({ color: col, transparent: true, opacity: 0.55 }));
    };
    this.gridGroup.add(mkDatum(new THREE.Vector3(-120, 0, 0.02), new THREE.Vector3(120, 0, 0.02), 0xa84836));
    this.gridGroup.add(mkDatum(new THREE.Vector3(0, -120, 0.02), new THREE.Vector3(0, 120, 0.02), 0x457040));
    this.scene.add(this.gridGroup);

    // Model group
    this.modelGroup = new THREE.Group();
    this.scene.add(this.modelGroup);

    // Measurement highlight group
    this.measureGroup = new THREE.Group();
    this.scene.add(this.measureGroup);

    // 3D Cursor Triad + Active Sketch Plane Group
    this.cursorRoot = new THREE.Group();
    this.scene.add(this.cursorRoot);
    this._buildCursorTriad();

    this.sketchGroup = new THREE.Group();
    this.cursorRoot.add(this.sketchGroup);
  }

  _buildCursorTriad() {
    this.triadGroup = new THREE.Group();
    const axisLen = 1.0; // Base unit length, scaled dynamically to constant screen size in _startLoop
    const mkArrow = (dirVec, hex) => {
      const g = new THREE.Group();
      const mat = new THREE.MeshBasicMaterial({ color: hex, depthTest: false });
      const shaftGeo = new THREE.CylinderGeometry(0.018, 0.018, axisLen - 0.18, 10);
      const coneGeo = new THREE.ConeGeometry(0.055, 0.18, 12);
      const shaft = new THREE.Mesh(shaftGeo, mat);
      const cone = new THREE.Mesh(coneGeo, mat);

      const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dirVec);
      shaft.quaternion.copy(q);
      shaft.position.copy(dirVec).multiplyScalar((axisLen - 0.18) * 0.5);
      cone.quaternion.copy(q);
      cone.position.copy(dirVec).multiplyScalar(axisLen - 0.09);
      shaft.renderOrder = 20;
      cone.renderOrder = 20;
      g.add(shaft, cone);
      return g;
    };

    this.triadGroup.add(mkArrow(new THREE.Vector3(1, 0, 0), 0xb84c39)); // Local X (Right)
    this.triadGroup.add(mkArrow(new THREE.Vector3(0, 1, 0), 0x4c7c46)); // Local Y (GO)
    this.triadGroup.add(mkArrow(new THREE.Vector3(0, 0, 1), 0xd49c35)); // Local Z (UP)

    // Tiny solid pivot dot at exact cursor origin (no misleading ring or square box!)
    const dotGeo = new THREE.SphereGeometry(0.036, 12, 12);
    const dotMat = new THREE.MeshBasicMaterial({ color: 0xd49c35, depthTest: false });
    const dot = new THREE.Mesh(dotGeo, dotMat);
    dot.renderOrder = 21;
    this.triadGroup.add(dot);

    this.cursorRoot.add(this.triadGroup);
  }

  _reorthogonalizeUp() {
    const forward = new THREE.Vector3().subVectors(this.target, this.camPos).normalize();
    if (forward.lengthSq() < 1e-8) return;
    let right = new THREE.Vector3().crossVectors(forward, this.camUp);
    if (right.lengthSq() < 1e-6) {
      right = new THREE.Vector3().crossVectors(forward, Math.abs(forward.z) < 0.9 ? WORLD_Z : new THREE.Vector3(0, 1, 0));
    }
    right.normalize();
    this.camUp.crossVectors(right, forward).normalize();
  }

  _getActiveCamera() {
    return this.isOrtho ? this.orthoCam : this.perspCam;
  }

  _syncCameras() {
    const aspect = this.width / Math.max(1, this.height);
    this.perspCam.aspect = aspect;
    this.perspCam.position.copy(this.camPos);
    this.perspCam.up.copy(this.camUp);
    this.perspCam.lookAt(this.target);
    this.perspCam.updateProjectionMatrix();
    this.perspCam.updateMatrixWorld();

    const halfW = this.orthoHalfH * aspect;
    this.orthoCam.left = -halfW;
    this.orthoCam.right = halfW;
    this.orthoCam.top = this.orthoHalfH;
    this.orthoCam.bottom = -this.orthoHalfH;
    this.orthoCam.position.copy(this.camPos);
    this.orthoCam.up.copy(this.camUp);
    this.orthoCam.lookAt(this.target);
    this.orthoCam.updateProjectionMatrix();
    this.orthoCam.updateMatrixWorld();

    this._updateCompass();
  }

  _updateCompass() {
    if (!this.compassSvg) return;
    const cam = this._getActiveCamera();
    const invQuat = cam.quaternion.clone().invert();
    const cx = 34;
    const cy = 34;
    const scale = 21;

    const axes = [
      { id: 'x', label: 'X', vec: new THREE.Vector3(1, 0, 0), color: '#A84836' },
      { id: 'y', label: 'Y', vec: new THREE.Vector3(0, 1, 0), color: '#457040' },
      { id: 'z', label: 'Z', vec: new THREE.Vector3(0, 0, 1), color: '#B58428' },
    ];
    axes.forEach((a) => {
      a.proj = a.vec.clone().applyQuaternion(invQuat);
    });
    axes.sort((a, b) => a.proj.z - b.proj.z);

    let html = `<circle cx="${cx}" cy="${cy}" r="28" fill="none" stroke="rgba(142,110,62,0.22)" stroke-width="0.8"/>`;
    for (const a of axes) {
      const px = cx + a.proj.x * scale;
      const py = cy - a.proj.y * scale;
      const tx = cx + a.proj.x * (scale + 7.5);
      const ty = cy - a.proj.y * (scale + 7.5) + 3.2;
      const opacity = a.proj.z < -0.15 ? 0.55 : 0.98;
      html += `
        <g class="compass-axis-hit" data-axis="${a.id}" opacity="${opacity}">
          <line x1="${cx}" y1="${cy}" x2="${px.toFixed(1)}" y2="${py.toFixed(1)}" stroke="${a.color}" stroke-width="1.8" stroke-linecap="round"/>
          <circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="2.3" fill="${a.color}"/>
          <text x="${tx.toFixed(1)}" y="${ty.toFixed(1)}" text-anchor="middle" font-family="Cinzel, serif" font-size="8.5" font-weight="650" fill="${a.color}">${a.label}</text>
        </g>`;
    }
    this.compassSvg.innerHTML = html;
  }

  _bindEvents() {
    const dom = this.renderer.domElement;

    dom.addEventListener('contextmenu', (e) => e.preventDefault());

    dom.addEventListener('pointerdown', (e) => {
      this.anim = null;
      if (document.activeElement && document.activeElement.tagName === 'TEXTAREA') {
        document.activeElement.blur();
      }
      dom.setPointerCapture(e.pointerId);
      this.lastMouse = { x: e.clientX, y: e.clientY };
      this.dragMoved = false;

      if (e.button === 0 && !e.shiftKey) {
        this.dragMode = 'orbit';
      } else if (e.button === 1 || e.button === 2 || (e.button === 0 && e.shiftKey)) {
        this.dragMode = 'pan';
      }
    });

    dom.addEventListener('pointermove', (e) => {
      if (!this.dragMode) return;
      const dx = e.clientX - this.lastMouse.x;
      const dy = e.clientY - this.lastMouse.y;
      if (Math.abs(dx) + Math.abs(dy) > 2) this.dragMoved = true;
      this.lastMouse = { x: e.clientX, y: e.clientY };

      if (this.dragMode === 'orbit') {
        this._orbitBy(dx, dy);
      } else if (this.dragMode === 'pan') {
        this._panBy(dx, dy);
      }
    });

    const endDrag = (e) => {
      if (this.dragMode === 'orbit' && !this.dragMoved && e.button === 0) {
        this._pickCaliper(e);
      }
      this.dragMode = null;
      try { dom.releasePointerCapture(e.pointerId); } catch (_) {}
    };
    dom.addEventListener('pointerup', endDrag);
    dom.addEventListener('pointercancel', endDrag);

    // True CAD focus-point zoom on cursor
    dom.addEventListener('wheel', (e) => {
      e.preventDefault();
      this.anim = null;
      this._zoomAtCursor(e.clientX, e.clientY, e.deltaY);
    }, { passive: false });

    // Compass axis click quick-align
    if (this.compassSvg) {
      this.compassSvg.addEventListener('click', (e) => {
        const g = e.target.closest('.compass-axis-hit');
        if (!g) return;
        const ax = g.getAttribute('data-axis');
        if (ax === 'x') this.setStandardView('right');
        if (ax === 'y') this.setStandardView('front');
        if (ax === 'z') this.setStandardView('top');
      });
    }

    // Resize observer
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(this.container);
  }

  resize() {
    const w = Math.max(240, this.container.clientWidth);
    const h = Math.max(200, this.container.clientHeight);
    if (w === this.width && h === this.height) return;
    this.width = w;
    this.height = h;
    this.renderer.setSize(w, h);
    this._syncCameras();
  }

  _orbitBy(dx, dy) {
    const speed = 0.0068;
    const offset = new THREE.Vector3().subVectors(this.camPos, this.target);
    const forward = offset.clone().negate().normalize();
    const right = new THREE.Vector3().crossVectors(forward, this.camUp).normalize();

    // Horizontal turntable around world Z (unless directly at pole where we use camUp to prevent spin stall)
    const yawAxis = Math.abs(forward.dot(WORLD_Z)) > 0.985 ? this.camUp.clone() : WORLD_Z;
    const qYaw = new THREE.Quaternion().setFromAxisAngle(yawAxis, -dx * speed);
    offset.applyQuaternion(qYaw);
    this.camUp.applyQuaternion(qYaw);
    right.applyQuaternion(qYaw);

    // Vertical pitch around camera right axis
    const qPitch = new THREE.Quaternion().setFromAxisAngle(right, -dy * speed);
    offset.applyQuaternion(qPitch);
    this.camUp.applyQuaternion(qPitch);

    this.camPos.copy(this.target).add(offset);
    this._reorthogonalizeUp();
    this._syncCameras();
  }

  _panBy(dx, dy) {
    const forward = new THREE.Vector3().subVectors(this.target, this.camPos).normalize();
    const right = new THREE.Vector3().crossVectors(forward, this.camUp).normalize();
    const up = this.camUp.clone().normalize();

    let worldPerPixel;
    if (this.isOrtho) {
      worldPerPixel = (2.0 * this.orthoHalfH) / Math.max(1, this.height);
    } else {
      const dist = this.camPos.distanceTo(this.target);
      worldPerPixel = (2.0 * dist * Math.tan(THREE.MathUtils.degToRad(this.perspCam.fov * 0.5))) / Math.max(1, this.height);
    }

    const panVec = new THREE.Vector3()
      .addScaledVector(right, -dx * worldPerPixel)
      .addScaledVector(up, dy * worldPerPixel);

    this.camPos.add(panVec);
    this.target.add(panVec);
    this._syncCameras();
  }

  _getCursorFocusPoint(clientX, clientY) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndcX = ((clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1;
    const ndcY = -((clientY - rect.top) / Math.max(1, rect.height)) * 2 + 1;
    const ndc = new THREE.Vector2(ndcX, ndcY);

    const cam = this._getActiveCamera();
    this.raycaster.setFromCamera(ndc, cam);

    // 1. Prioritize actual solid surface under cursor
    const pickables = [];
    for (const r of this.partRecords) {
      pickables.push(this.transparentMode ? r.solidFront : r.solidOpaque);
    }
    if (pickables.length) {
      const hits = this.raycaster.intersectObjects(pickables, false);
      if (hits.length > 0) {
        return { point: hits[0].point.clone(), ndc };
      }
    }

    // 2. Next check active sketch / ground Z plane or target view plane
    const forward = new THREE.Vector3().subVectors(this.target, this.camPos).normalize();
    const targetPlane = new THREE.Plane().setFromNormalAndCoplanarPoint(forward, this.target);
    const out = new THREE.Vector3();
    if (this.raycaster.ray.intersectPlane(targetPlane, out)) {
      return { point: out, ndc };
    }
    return { point: this.target.clone(), ndc };
  }

  _zoomAtCursor(clientX, clientY, deltaY) {
    const clampedDelta = Math.max(-180, Math.min(180, deltaY));
    const scale = Math.exp(clampedDelta * 0.00115);

    if (this.isOrtho) {
      const rect = this.renderer.domElement.getBoundingClientRect();
      const ndcX = ((clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1;
      const ndcY = -((clientY - rect.top) / Math.max(1, rect.height)) * 2 + 1;

      const beforeWorld = new THREE.Vector3(ndcX, ndcY, 0).unproject(this.orthoCam);
      this.orthoHalfH = Math.max(0.6, Math.min(4000, this.orthoHalfH * scale));
      this._syncCameras();
      const afterWorld = new THREE.Vector3(ndcX, ndcY, 0).unproject(this.orthoCam);

      const shift = new THREE.Vector3().subVectors(beforeWorld, afterWorld);
      this.camPos.add(shift);
      this.target.add(shift);
      this._syncCameras();
      return;
    }

    const { point } = this._getCursorFocusPoint(clientX, clientY);
    const curDist = this.camPos.distanceTo(this.target);
    const nextDist = curDist * scale;
    if (nextDist < 0.8 || nextDist > 8500) return;

    // Radial scaling around focus point pins 'point' to exact screen pixel!
    this.camPos.sub(point).multiplyScalar(scale).add(point);
    this.target.sub(point).multiplyScalar(scale).add(point);
    this._syncCameras();
  }

  _pickCaliper(e) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(
      ((e.clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1,
      -((e.clientY - rect.top) / Math.max(1, rect.height)) * 2 + 1
    );
    this.raycaster.setFromCamera(ndc, this._getActiveCamera());
    this._clearMeasure();

    // Check proximity to analytical B-Rep circles & edges first
    const ray = this.raycaster.ray;
    let bestEdge = null;
    let bestEdgeDist = 3.2;

    for (const r of this.partRecords) {
      for (const einfo of r.edgeInfo || []) {
        const pts = einfo.pts || [];
        for (let i = 0; i < pts.length - 1; i++) {
          const pA = new THREE.Vector3(pts[i][0], pts[i][1], pts[i][2]);
          const pB = new THREE.Vector3(pts[i + 1][0], pts[i + 1][1], pts[i + 1][2]);
          const d = ray.distanceSqToSegment(pA, pB);
          if (d < bestEdgeDist * bestEdgeDist) {
            bestEdgeDist = Math.sqrt(d);
            bestEdge = einfo;
          }
        }
      }
    }

    if (bestEdge) {
      const linePts = bestEdge.pts.map((p) => new THREE.Vector3(p[0], p[1], p[2]));
      const hi = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(linePts),
        new THREE.LineBasicMaterial({ color: 0xe6a832, depthTest: false })
      );
      hi.renderOrder = 15;
      this.measureGroup.add(hi);

      let msg = '';
      if (bestEdge.kind === 'circle') {
        msg = `圆弧边 Ø${bestEdge.diameter.toFixed(3)} mm (R${bestEdge.radius.toFixed(3)})`;
      } else if (bestEdge.kind === 'line') {
        msg = `直线棱长 ${bestEdge.length.toFixed(3)} mm`;
      } else {
        msg = `样条曲线边 (${linePts.length} 采样点)`;
      }
      if (this.callbacks.onMeasure) this.callbacks.onMeasure(msg);
      return;
    }

    // Fallback: hit surface point
    const pickables = this.partRecords.map((r) => (this.transparentMode ? r.solidFront : r.solidOpaque));
    if (pickables.length) {
      const hits = this.raycaster.intersectObjects(pickables, false);
      if (hits.length > 0) {
        const pt = hits[0].point;
        const dot = new THREE.Mesh(
          new THREE.SphereGeometry(0.9, 14, 14),
          new THREE.MeshBasicMaterial({ color: 0xe6a832, depthTest: false })
        );
        dot.position.copy(pt);
        dot.renderOrder = 15;
        this.measureGroup.add(dot);
        if (this.callbacks.onMeasure) {
          this.callbacks.onMeasure(`测点 (${pt.x.toFixed(2)}, ${pt.y.toFixed(2)}, ${pt.z.toFixed(2)}) mm`);
        }
        return;
      }
    }
    if (this.callbacks.onMeasure) this.callbacks.onMeasure('');
  }

  _clearMeasure() {
    while (this.measureGroup.children.length > 0) {
      const c = this.measureGroup.children.pop();
      c.geometry?.dispose();
      c.material?.dispose();
    }
  }

  // ---------------- Scene Updates ----------------

  setModel(modelData) {
    this._clearMeasure();
    for (const r of this.partRecords) {
      this.modelGroup.remove(r.group);
      r.geom.dispose();
      r.wireGeom.dispose();
      r.brepGeom.dispose();
      r.matOpaque.dispose();
      r.matBack.dispose();
      r.matFront.dispose();
      r.matWire.dispose();
      r.matBrep.dispose();
    }
    this.partRecords = [];

    if (!modelData || !modelData.parts || modelData.parts.length === 0) {
      return;
    }

    this.modelBBox = modelData.bbox || this.modelBBox;
    const clipPlanes = this.sectionState.enabled ? [this.clipPlane] : [];

    for (const p of modelData.parts) {
      if (!p.positions || p.positions.length === 0) continue;

      const geom = new THREE.BufferGeometry();
      geom.setAttribute('position', new THREE.Float32BufferAttribute(p.positions, 3));
      geom.setAttribute('normal', new THREE.Float32BufferAttribute(p.normals, 3));
      geom.setIndex(p.indices);
      geom.computeBoundingSphere();

      const wireGeom = new THREE.WireframeGeometry(geom);
      const brepGeom = new THREE.BufferGeometry();
      if (p.edgeSegments && p.edgeSegments.length > 0) {
        brepGeom.setAttribute('position', new THREE.Float32BufferAttribute(p.edgeSegments, 3));
      }

      const baseColor = new THREE.Color(p.color || '#CFC6B4');

      const matOpaque = new THREE.MeshPhysicalMaterial({
        color: baseColor,
        roughness: 0.38,
        metalness: 0.24,
        clearcoat: 0.16,
        clearcoatRoughness: 0.35,
        envMapIntensity: 0.9,
        side: p.isShell ? THREE.DoubleSide : THREE.FrontSide,
        polygonOffset: true,
        polygonOffsetFactor: 1.5,
        polygonOffsetUnits: 1.5,
        clippingPlanes: clipPlanes,
        clipShadows: true,
      });

      const matBack = new THREE.MeshPhysicalMaterial({
        color: baseColor,
        roughness: 0.32,
        metalness: 0.15,
        transparent: true,
        opacity: this.opacity * 0.58,
        side: THREE.BackSide,
        depthWrite: false,
        polygonOffset: true,
        polygonOffsetFactor: 1.5,
        polygonOffsetUnits: 1.5,
        clippingPlanes: clipPlanes,
      });

      const matFront = new THREE.MeshPhysicalMaterial({
        color: baseColor,
        roughness: 0.28,
        metalness: 0.18,
        transparent: true,
        opacity: this.opacity,
        side: THREE.FrontSide,
        depthWrite: false,
        polygonOffset: true,
        polygonOffsetFactor: 1.5,
        polygonOffsetUnits: 1.5,
        clippingPlanes: clipPlanes,
      });

      const matWire = new THREE.LineBasicMaterial({
        color: this.themeName === 'walnut-night' ? 0xbda375 : 0x3b2a19,
        transparent: true,
        opacity: this.transparentMode ? 0.48 : 0.34,
        clippingPlanes: clipPlanes,
      });

      const matBrep = new THREE.LineBasicMaterial({
        color: this.themeName === 'walnut-night' ? 0xe5d3b0 : 0x241911,
        transparent: true,
        opacity: 0.85,
        clippingPlanes: clipPlanes,
      });

      const solidOpaque = new THREE.Mesh(geom, matOpaque);
      const solidBack = new THREE.Mesh(geom, matBack);
      const solidFront = new THREE.Mesh(geom, matFront);
      solidBack.renderOrder = 1;
      solidFront.renderOrder = 2;

      const triWire = new THREE.LineSegments(wireGeom, matWire);
      triWire.renderOrder = 3;

      const brepLines = new THREE.LineSegments(brepGeom, matBrep);
      brepLines.renderOrder = 4;

      const group = new THREE.Group();
      group.add(solidOpaque, solidBack, solidFront, triWire, brepLines);
      this.modelGroup.add(group);

      this.partRecords.push({
        group,
        geom,
        wireGeom,
        brepGeom,
        matOpaque,
        matBack,
        matFront,
        matWire,
        matBrep,
        solidOpaque,
        solidBack,
        solidFront,
        triWire,
        brepLines,
        edgeInfo: p.edgeInfo || [],
      });
    }

    this._applyRenderModes();
    this._updateSectionPlane();
  }

  _applyRenderModes() {
    for (const r of this.partRecords) {
      r.solidOpaque.visible = !this.transparentMode;
      r.solidBack.visible = this.transparentMode;
      r.solidFront.visible = this.transparentMode;

      r.matBack.opacity = Math.max(0.04, this.opacity * 0.58);
      r.matFront.opacity = this.opacity;
      r.matBack.needsUpdate = true;
      r.matFront.needsUpdate = true;

      // Wireframe & Transparent can be turned ON simultaneously!
      r.triWire.visible = this.wireframeMode;
      r.matWire.opacity = this.transparentMode ? 0.46 : 0.32;
      r.matWire.needsUpdate = true;

      r.brepLines.visible = this.edgesVisible;
    }
  }

  setTransparentMode(enabled) {
    this.transparentMode = Boolean(enabled);
    this._applyRenderModes();
  }

  setOpacity(val) {
    this.opacity = Math.max(0.05, Math.min(0.95, Number(val)));
    this._applyRenderModes();
  }

  setWireframeMode(enabled) {
    this.wireframeMode = Boolean(enabled);
    this._applyRenderModes();
  }

  setEdgesVisible(enabled) {
    this.edgesVisible = Boolean(enabled);
    this._applyRenderModes();
  }

  setTheme(themeName) {
    this.themeName = themeName || 'parchment';
    const isDark = this.themeName === 'walnut-night';
    for (const r of this.partRecords) {
      r.matWire.color.setHex(isDark ? 0xbda375 : 0x3b2a19);
      r.matBrep.color.setHex(isDark ? 0xe5d3b0 : 0x241911);
    }
  }

  setOrtho(enabled) {
    if (this.isOrtho === Boolean(enabled)) return;
    const dist = this.camPos.distanceTo(this.target);
    if (enabled) {
      this.orthoHalfH = dist * Math.tan(THREE.MathUtils.degToRad(this.perspCam.fov * 0.5));
    } else {
      const targetDist = this.orthoHalfH / Math.tan(THREE.MathUtils.degToRad(this.perspCam.fov * 0.5));
      const dir = new THREE.Vector3().subVectors(this.camPos, this.target).normalize();
      this.camPos.copy(this.target).addScaledVector(dir, targetDist);
    }
    this.isOrtho = Boolean(enabled);
    this._syncCameras();
  }

  setSection(enabled, axis, ratio) {
    this.sectionState = {
      enabled: Boolean(enabled),
      axis: axis || this.sectionState.axis,
      ratio: ratio !== undefined ? Number(ratio) : this.sectionState.ratio,
    };
    this._updateSectionPlane();
  }

  getViewState() {
    return {
      camPos: [
        Number(this.camPos.x.toFixed(4)),
        Number(this.camPos.y.toFixed(4)),
        Number(this.camPos.z.toFixed(4)),
      ],
      target: [
        Number(this.target.x.toFixed(4)),
        Number(this.target.y.toFixed(4)),
        Number(this.target.z.toFixed(4)),
      ],
      camUp: [
        Number(this.camUp.x.toFixed(4)),
        Number(this.camUp.y.toFixed(4)),
        Number(this.camUp.z.toFixed(4)),
      ],
      isOrtho: Boolean(this.isOrtho),
      orthoHalfH: Number(this.orthoHalfH.toFixed(4)),
      transparent: Boolean(this.transparentMode),
      opacity: Number(this.opacity.toFixed(3)),
      wireframe: Boolean(this.wireframeMode),
      edges: Boolean(this.edgesVisible),
      section: {
        enabled: Boolean(this.sectionState.enabled),
        axis: this.sectionState.axis || 'Z',
        ratio: Number((this.sectionState.ratio ?? 0.5).toFixed(3)),
      },
    };
  }

  setViewState(st) {
    if (!st || typeof st !== 'object') return;
    this.anim = null;
    this.preSketchView = null;
    if (Array.isArray(st.camPos) && st.camPos.length === 3) {
      this.camPos.set(Number(st.camPos[0]), Number(st.camPos[1]), Number(st.camPos[2]));
    }
    if (Array.isArray(st.target) && st.target.length === 3) {
      this.target.set(Number(st.target[0]), Number(st.target[1]), Number(st.target[2]));
    }
    if (Array.isArray(st.camUp) && st.camUp.length === 3) {
      this.camUp.set(Number(st.camUp[0]), Number(st.camUp[1]), Number(st.camUp[2]));
    }
    if (st.orthoHalfH !== undefined && Number(st.orthoHalfH) > 0) {
      this.orthoHalfH = Math.max(0.6, Math.min(4000, Number(st.orthoHalfH)));
    }
    if (st.isOrtho !== undefined) this.isOrtho = Boolean(st.isOrtho);
    if (st.transparent !== undefined) this.transparentMode = Boolean(st.transparent);
    if (st.opacity !== undefined) this.opacity = Math.max(0.05, Math.min(0.95, Number(st.opacity)));
    if (st.wireframe !== undefined) this.wireframeMode = Boolean(st.wireframe);
    if (st.edges !== undefined) this.edgesVisible = Boolean(st.edges);
    if (st.section && typeof st.section === 'object') {
      this.sectionState = {
        enabled: Boolean(st.section.enabled),
        axis: ['X', 'Y', 'Z'].includes(st.section.axis) ? st.section.axis : 'Z',
        ratio: st.section.ratio !== undefined ? Math.max(0.02, Math.min(0.98, Number(st.section.ratio))) : 0.5,
      };
    }
    this._reorthogonalizeUp();
    this._syncCameras();
    this._applyRenderModes();
    this._updateSectionPlane();
  }

  _updateSectionPlane() {
    const { enabled, axis, ratio } = this.sectionState;
    const bmin = this.modelBBox.min || [-30, -30, 0];
    const bmax = this.modelBBox.max || [30, 30, 30];

    let normal = new THREE.Vector3(0, 0, -1);
    let pos = new THREE.Vector3(0, 0, 0);
    if (axis === 'X') {
      normal.set(-1, 0, 0);
      pos.x = bmin[0] + (bmax[0] - bmin[0]) * ratio;
    } else if (axis === 'Y') {
      normal.set(0, -1, 0);
      pos.y = bmin[1] + (bmax[1] - bmin[1]) * ratio;
    } else {
      normal.set(0, 0, -1);
      pos.z = bmin[2] + (bmax[2] - bmin[2]) * ratio;
    }
    this.clipPlane.setFromNormalAndCoplanarPoint(normal, pos);

    const planes = enabled ? [this.clipPlane] : [];
    for (const r of this.partRecords) {
      r.matOpaque.clippingPlanes = planes;
      r.matBack.clippingPlanes = planes;
      r.matFront.clippingPlanes = planes;
      r.matWire.clippingPlanes = planes;
      r.matBrep.clippingPlanes = planes;
    }
  }

  // ---------------- Cursor & Highlighted 2D Sketch Update ----------------

  setCursorAndSketch(cursor, sketch) {
    if (cursor) {
      this.cursorState = cursor;
      const p = cursor.pos || [0, 0, 0];
      const vx = new THREE.Vector3(...(cursor.x || [1, 0, 0]));
      const vy = new THREE.Vector3(...(cursor.y || [0, 1, 0]));
      const vz = new THREE.Vector3(...(cursor.z || [0, 0, 1]));
      const m = new THREE.Matrix4().makeBasis(vx, vy, vz);
      this.cursorRoot.position.set(p[0], p[1], p[2]);
      this.cursorRoot.quaternion.setFromRotationMatrix(m);
    }

    if (sketch) {
      this.sketchState = sketch;
      this._rebuildSketchVisual(sketch);
    }
  }

  _rebuildSketchVisual(sketch) {
    while (this.sketchGroup.children.length > 0) {
      const c = this.sketchGroup.children.pop();
      c.geometry?.dispose();
      c.material?.dispose();
    }

    const fillMat = new THREE.MeshBasicMaterial({
      color: 0xd9a036,
      transparent: true,
      opacity: 0.28,
      side: THREE.DoubleSide,
      depthWrite: false,
      polygonOffset: true,
      polygonOffsetFactor: -1,
    });

    const edgeMat = new THREE.LineBasicMaterial({
      color: 0xe6af3c,
      transparent: true,
      opacity: 0.96,
      depthTest: false,
    });

    // Filled 2D Faces (after FILL): translucent amber fill + solid gold boundary
    for (const lp of sketch.loops || []) {
      if (!lp.outer || lp.outer.length < 3) continue;
      const shape = new THREE.Shape();
      shape.moveTo(lp.outer[0][0], lp.outer[0][1]);
      for (let i = 1; i < lp.outer.length; i++) {
        shape.lineTo(lp.outer[i][0], lp.outer[i][1]);
      }
      shape.closePath();

      for (const h of lp.holes || []) {
        if (h.length < 3) continue;
        const path = new THREE.Path();
        path.moveTo(h[0][0], h[0][1]);
        for (let i = 1; i < h.length; i++) {
          path.lineTo(h[i][0], h[i][1]);
        }
        path.closePath();
        shape.holes.push(path);

        const hPts = h.map((pt) => new THREE.Vector3(pt[0], pt[1], 0.04));
        const hLine = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(hPts), edgeMat);
        hLine.renderOrder = 12;
        this.sketchGroup.add(hLine);
      }

      const mesh = new THREE.Mesh(new THREE.ShapeGeometry(shape), fillMat);
      mesh.position.z = 0.02;
      mesh.renderOrder = 11;
      this.sketchGroup.add(mesh);

      const oPts = lp.outer.map((pt) => new THREE.Vector3(pt[0], pt[1], 0.04));
      const oLine = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(oPts), edgeMat);
      oLine.renderOrder = 12;
      this.sketchGroup.add(oLine);
    }

    // Pure 2D Wires (NO FILL): hollow crisp outlines only, ZERO interior fill!
    const wireMat = new THREE.LineBasicMaterial({
      color: 0xd98a26,
      transparent: true,
      opacity: 0.98,
      depthTest: false,
    });
    for (const w of sketch.wires || []) {
      if (!w.pts || w.pts.length < 2) continue;
      const pts3 = w.pts.map((pt) => new THREE.Vector3(pt[0], pt[1], 0.05));
      const geom = new THREE.BufferGeometry().setFromPoints(pts3);
      const lineObj = w.closed ? new THREE.LineLoop(geom, wireMat) : new THREE.Line(geom, wireMat);
      lineObj.renderOrder = 13;
      this.sketchGroup.add(lineObj);
    }
  }

  // ---------------- Camera Presets & 'T' Sketch Front Fly-To ----------------

  _animateCamera(targetPos, targetLookAt, targetUp, targetOrthoHalfH = null, durationMs = 320) {
    const off0 = new THREE.Vector3().subVectors(this.camPos, this.target);
    const off1 = new THREE.Vector3().subVectors(targetPos, targetLookAt);
    this.anim = {
      startTime: performance.now(),
      duration: durationMs,
      t0: this.target.clone(),
      t1: targetLookAt.clone(),
      d0: Math.max(1.0, off0.length()),
      d1: Math.max(1.0, off1.length()),
      dir0: off0.clone().normalize(),
      dir1: off1.clone().normalize(),
      u0: this.camUp.clone(),
      u1: targetUp.clone().normalize(),
      o0: this.orthoHalfH,
      o1: targetOrthoHalfH !== null ? targetOrthoHalfH : this.orthoHalfH,
    };
  }

  fitToModel(instant = false) {
    const c = this.modelBBox?.center || [0, 0, 12];
    const sz = this.modelBBox?.size || [60, 60, 30];
    const maxDim = Math.max(32, Math.hypot(sz[0], sz[1], sz[2]));
    const dist = maxDim * 1.65;
    const lookAt = new THREE.Vector3(c[0], c[1], c[2]);
    const pos = lookAt.clone().add(new THREE.Vector3(dist * 0.65, -dist * 0.68, dist * 0.52));
    const up = new THREE.Vector3(0, 0, 1);

    if (instant) {
      this.camPos.copy(pos);
      this.target.copy(lookAt);
      this.camUp.copy(up);
      this.orthoHalfH = maxDim * 0.72;
      this._reorthogonalizeUp();
      this._syncCameras();
    } else {
      this._animateCamera(pos, lookAt, up, maxDim * 0.72);
    }
  }

  setStandardView(viewName) {
    const c = this.modelBBox?.center || [0, 0, 10];
    const sz = this.modelBBox?.size || [60, 60, 30];
    const maxDim = Math.max(32, Math.hypot(sz[0], sz[1], sz[2]));
    const dist = maxDim * 1.75;
    const lookAt = new THREE.Vector3(c[0], c[1], c[2]);

    let dir = new THREE.Vector3(0.65, -0.68, 0.52).normalize();
    let up = new THREE.Vector3(0, 0, 1);
    if (viewName === 'front') { dir.set(0, -1, 0); up.set(0, 0, 1); }
    if (viewName === 'back')  { dir.set(0, 1, 0);  up.set(0, 0, 1); }
    if (viewName === 'right') { dir.set(1, 0, 0);  up.set(0, 0, 1); }
    if (viewName === 'left')  { dir.set(-1, 0, 0); up.set(0, 0, 1); }
    if (viewName === 'top')   { dir.set(0, 0, 1);  up.set(0, 1, 0); }
    if (viewName === 'iso')   { dir.set(0.65, -0.68, 0.52).normalize(); up.set(0, 0, 1); }

    const pos = lookAt.clone().addScaledVector(dir, dist);
    this._animateCamera(pos, lookAt, up, maxDim * 0.68);
  }

  /**
   * Key 'T': Align viewport perpendicular to the front face (+Z normal) of active 2D sketch!
   * Pressing 'T' again while already facing that sketch returns to prior 3D perspective.
   */
  flyToSketchNormal() {
    const cur = this.cursorState;
    const p = new THREE.Vector3(...(cur.pos || [0, 0, 0]));
    const vx = new THREE.Vector3(...(cur.x || [1, 0, 0])).normalize();
    const vy = new THREE.Vector3(...(cur.y || [0, 1, 0])).normalize();
    const vz = new THREE.Vector3(...(cur.z || [0, 0, 1])).normalize();

    // Center on sketch bbox if non-empty
    const bb = this.sketchState?.bbox || [0, 0, 0, 0];
    const hasSketch = (this.sketchState?.loops?.length > 0) || (this.sketchState?.wires?.length > 0);
    const cx = hasSketch ? (bb[0] + bb[2]) * 0.5 : 0;
    const cy = hasSketch ? (bb[1] + bb[3]) * 0.5 : 0;
    const span = hasSketch ? Math.max(24, bb[2] - bb[0], bb[3] - bb[1]) : 48;

    const sketchCenter = p.clone().addScaledVector(vx, cx).addScaledVector(vy, cy);

    // Check if already looking head-on at this sketch normal
    const curForward = new THREE.Vector3().subVectors(this.target, this.camPos).normalize();
    const desiredForward = vz.clone().negate();
    const alreadyAligned =
      curForward.dot(desiredForward) > 0.996 &&
      this.camUp.dot(vy) > 0.996 &&
      this.target.distanceTo(sketchCenter) < 1.5;

    if (alreadyAligned && this.preSketchView) {
      const prev = this.preSketchView;
      this.preSketchView = null;
      this._animateCamera(prev.pos, prev.target, prev.up, prev.orthoHalfH, 300);
      return { returned: true };
    }

    this.preSketchView = {
      pos: this.camPos.clone(),
      target: this.target.clone(),
      up: this.camUp.clone(),
      orthoHalfH: this.orthoHalfH,
    };

    const fovRad = THREE.MathUtils.degToRad(this.perspCam.fov * 0.5);
    const dist = Math.max(45, (span * 0.92) / Math.tan(fovRad));
    const goalPos = sketchCenter.clone().addScaledVector(vz, dist);
    this._animateCamera(goalPos, sketchCenter, vy, span * 0.85, 320);
    return { returned: false };
  }

  _startLoop() {
    const tick = (now) => {
      this._rafId = requestAnimationFrame(tick);
      if (this.anim) {
        const rawT = Math.min(1.0, (now - this.anim.startTime) / this.anim.duration);
        const ease = 1.0 - Math.pow(1.0 - rawT, 3);
        this.target.lerpVectors(this.anim.t0, this.anim.t1, ease);

        const qDir = new THREE.Quaternion().setFromUnitVectors(this.anim.dir0, this.anim.dir1);
        const qStep = new THREE.Quaternion().slerpQuaternions(new THREE.Quaternion(), qDir, ease);
        const curDir = this.anim.dir0.clone().applyQuaternion(qStep).normalize();
        const curDist = this.anim.d0 + (this.anim.d1 - this.anim.d0) * ease;
        this.camPos.copy(this.target).addScaledVector(curDir, curDist);

        this.camUp.lerpVectors(this.anim.u0, this.anim.u1, ease);
        if (this.camUp.lengthSq() < 1e-6) this.camUp.copy(this.anim.u1);
        this.camUp.normalize();

        this.orthoHalfH = this.anim.o0 + (this.anim.o1 - this.anim.o0) * ease;
        this._reorthogonalizeUp();
        this._syncCameras();
        if (rawT >= 1.0) this.anim = null;
      }

      // Keep 3D cursor triad razor-thin and constant visual size (~46px) regardless of zoom!
      if (this.triadGroup) {
        let triadScale;
        if (this.isOrtho) {
          triadScale = Math.max(1.2, this.orthoHalfH * 0.18);
        } else {
          const distToCursor = this.camPos.distanceTo(this.cursorRoot.position);
          triadScale = Math.max(1.0, distToCursor * 0.115);
        }
        this.triadGroup.scale.setScalar(triadScale);
      }

      this.renderer.render(this.scene, this._getActiveCamera());
    };
    this._rafId = requestAnimationFrame(tick);
  }
}
