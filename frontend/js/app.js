/**
 * LogoCAD Workbench Main Controller (V2)
 * - Clean blank startup (no forced preset overwrite)
 * - 18-part categorized Industrial Parts Modal (append-only, never overwrites code)
 * - IME-style autocomplete & 120-step Undo/Redo buttons
 * - Categorized & searchable full command cheatsheet
 * - Real-time AI Bridge polling (/api/ai/poll) & AI Spec copy modal
 */

import { LogoCADViewport } from './viewport3d.js?v=2.2';
import { CodeEditor } from './editor.js?v=2.2';
import { COMMAND_CATALOG } from './catalog.js?v=2.2';

function stripEmojiStr(str) {
  if (!str) return '';
  return String(str).replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, '');
}

class LogoCADApp {
  constructor() {
    this.lastResult = null;
    this.compileTimer = null;
    this.isCompiling = false;
    this.pendingCompile = false;

    this.partsCatalog = [];
    this.activePartCat = '全部';
    this.activeCheatMod = 'all';
    this.cheatQuery = '';
    this.aiGuideText = '';
    this.aiRev = 0;

    // Project file state (.lcad)
    this.projectPath = null;
    this.projectName = '未命名工程.lcad';
    this.savedSource = '';
    this.isDirty = false;
    this.nativeDialogAvailable = true;
    this.recentProjects = [];
    this.folioSplitPct = 62;
    this._unsavedResolver = null;
    this._dragDepth = 0;

    this._initElements();
    this._initViewport();
    this._initEditor();
    this._initSplitter();
    this._renderCheatsheet();
    this._bindUI();
    this._updateProjectBadge();
    this._loadCatalogAndSpec();
    this._startAiPoll();
  }

  _initElements() {
    this.el = {
      btnProjNew: document.getElementById('btnProjNew'),
      btnProjOpen: document.getElementById('btnProjOpen'),
      btnProjRecent: document.getElementById('btnProjRecent'),
      btnProjSave: document.getElementById('btnProjSave'),
      btnProjSaveAs: document.getElementById('btnProjSaveAs'),
      recentMenu: document.getElementById('recentMenu'),
      fileInputLcad: document.getElementById('fileInputLcad'),

      btnImportPart: document.getElementById('btnImportPart'),
      btnClearCode: document.getElementById('btnClearCode'),
      btnRun: document.getElementById('btnRun'),
      btnAiModal: document.getElementById('btnAiModal'),
      statusPill: document.getElementById('statusPill'),
      statusText: document.getElementById('statusText'),
      btnExportMenuToggle: document.getElementById('btnExportMenuToggle'),
      exportMenu: document.getElementById('exportMenu'),
      btnExportStep: document.getElementById('btnExportStep'),
      btnExportDxf: document.getElementById('btnExportDxf'),
      btnExportStl: document.getElementById('btnExportStl'),
      themeSeg: document.getElementById('themeSeg'),
      projectFileBadge: document.getElementById('projectFileBadge'),

      vpPane: document.getElementById('viewportPane'),
      vpCanvasWrap: document.getElementById('viewportCanvasWrap'),
      compassSvg: document.getElementById('compassSvg'),
      splitter: document.getElementById('folioSplitter'),

      btnViewIso: document.getElementById('btnViewIso'),
      btnViewFront: document.getElementById('btnViewFront'),
      btnViewTop: document.getElementById('btnViewTop'),
      btnViewRight: document.getElementById('btnViewRight'),
      btnViewSketch: document.getElementById('btnViewSketch'),
      btnOrtho: document.getElementById('btnOrtho'),
      btnFit: document.getElementById('btnFit'),

      btnTransparent: document.getElementById('btnTransparent'),
      opacityControl: document.getElementById('opacityControl'),
      opacitySlider: document.getElementById('opacitySlider'),
      opacityVal: document.getElementById('opacityVal'),
      btnWireframe: document.getElementById('btnWireframe'),
      btnEdges: document.getElementById('btnEdges'),
      btnSectionToggle: document.getElementById('btnSectionToggle'),

      sectionPopover: document.getElementById('sectionPopover'),
      sectionEnable: document.getElementById('sectionEnable'),
      sectionAxes: document.getElementById('sectionAxes'),
      sectionSlider: document.getElementById('sectionSlider'),
      sectionPct: document.getElementById('sectionPct'),

      hudSpecs: document.getElementById('hudSpecs'),
      hudCursor: document.getElementById('hudCursor'),
      hudMeasure: document.getElementById('hudMeasure'),

      codeEditor: document.getElementById('codeEditor'),
      editorGutter: document.getElementById('editorGutter'),
      editorScrollWrap: document.getElementById('editorScrollWrap'),
      activeLineBand: document.getElementById('activeLineBand'),
      imePopup: document.getElementById('imePopup'),
      btnUndo: document.getElementById('btnUndo'),
      btnRedo: document.getElementById('btnRedo'),
      editorLineInfo: document.getElementById('editorLineInfo'),
      errorBanner: document.getElementById('errorBanner'),

      drawerToggle: document.getElementById('drawerToggle'),
      drawerBody: document.getElementById('drawerBody'),
      cheatTabs: document.getElementById('cheatTabs'),
      cheatSearch: document.getElementById('cheatSearch'),
      cheatCountBadge: document.getElementById('cheatCountBadge'),
      cheatsheetGrid: document.getElementById('cheatsheetGrid'),

      partsModal: document.getElementById('partsModal'),
      btnClosePartsModal: document.getElementById('btnClosePartsModal'),
      partsCatTabs: document.getElementById('partsCatTabs'),
      partsGrid: document.getElementById('partsGrid'),

      aiModal: document.getElementById('aiModal'),
      btnCloseAiModal: document.getElementById('btnCloseAiModal'),
      btnCopyAiGuide: document.getElementById('btnCopyAiGuide'),
      aiCopyFeedback: document.getElementById('aiCopyFeedback'),
      aiSpecPreview: document.getElementById('aiSpecPreview'),

      dragOverlay: document.getElementById('dragOverlay'),
      unsavedModal: document.getElementById('unsavedModal'),
      unsavedModalMsg: document.getElementById('unsavedModalMsg'),
      btnUnsavedSave: document.getElementById('btnUnsavedSave'),
      btnUnsavedDiscard: document.getElementById('btnUnsavedDiscard'),
      btnUnsavedCancel: document.getElementById('btnUnsavedCancel'),
    };
  }

  _initViewport() {
    this.viewport = new LogoCADViewport(this.el.vpCanvasWrap, this.el.compassSvg, {
      onMeasure: (msg) => {
        this.el.hudMeasure.textContent = stripEmojiStr(msg);
      },
    });
    this._resetOriginCursorHud();
  }

  _initEditor() {
    this.editor = new CodeEditor(
      this.el.codeEditor,
      this.el.editorGutter,
      this.el.editorScrollWrap,
      this.el.activeLineBand,
      this.el.imePopup,
      {
        onCursorLine: (line) => this._onCursorLineChange(line),
        onChange: (_val, immediate = false) => {
          this._refreshDirtyState();
          if (immediate) {
            this.compileNow(false);
          } else {
            this._scheduleCompile();
          }
        },
        onHistoryChange: ({ canUndo, canRedo }) => {
          this.el.btnUndo.disabled = !canUndo;
          this.el.btnRedo.disabled = !canRedo;
        },
      }
    );
  }

  _initSplitter() {
    let dragging = false;
    const workspace = document.querySelector('.folio-workspace');

    this.el.splitter.addEventListener('pointerdown', (e) => {
      dragging = true;
      document.body.classList.add('is-dragging-folio');
      this.el.splitter.setPointerCapture(e.pointerId);
    });

    window.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      const rect = workspace.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const pct = Math.max(30, Math.min(76, (x / Math.max(1, rect.width)) * 100));
      this.folioSplitPct = pct;
      this.el.vpPane.style.flex = `0 0 ${pct.toFixed(2)}%`;
      this.viewport.resize();
    });

    const stopDrag = () => {
      if (!dragging) return;
      dragging = false;
      document.body.classList.remove('is-dragging-folio');
      this.viewport.resize();
    };
    window.addEventListener('pointerup', stopDrag);
    window.addEventListener('pointercancel', stopDrag);
  }

  // ==================== Categorized Full Command Cheatsheet ====================

  _renderCheatsheet() {
    const q = this.cheatQuery.trim().toUpperCase();
    const list = COMMAND_CATALOG.filter((item) => {
      if (this.activeCheatMod !== 'all' && item.mod !== this.activeCheatMod) return false;
      if (!q) return true;
      return item.cmd.includes(q) || item.sig.toUpperCase().includes(q) || item.desc.toUpperCase().includes(q);
    });

    this.el.cheatCountBadge.textContent = `${list.length} / ${COMMAND_CATALOG.length} 条指令`;
    this.el.cheatsheetGrid.innerHTML = list
      .map(
        (item) => `
      <div class="cheat-item" data-insert="${item.insert.replace(/"/g, '&quot;')}">
        <span class="cheat-cmd">${stripEmojiStr(item.sig)}</span>
        <span class="cheat-desc">${stripEmojiStr(item.desc)}</span>
      </div>`
      )
      .join('');
  }

  // ==================== 18-Part Industrial Catalog Modal (Append Mode) ====================

  _renderPartsModal() {
    const cats = ['全部', ...Array.from(new Set(this.partsCatalog.map((p) => p.category)))];
    this.el.partsCatTabs.innerHTML = cats
      .map(
        (c) =>
          `<button type="button" data-cat="${c}" class="${c === this.activePartCat ? 'is-active' : ''}">${c}</button>`
      )
      .join('');

    const filtered = this.partsCatalog.filter(
      (p) => this.activePartCat === '全部' || p.category === this.activePartCat
    );
    this.el.partsGrid.innerHTML = filtered
      .map(
        (p) => `
      <div class="part-card" data-part-id="${p.id}">
        <div class="part-card-top">
          <span class="part-name">${stripEmojiStr(p.name)}</span>
          <span class="part-cat">${stripEmojiStr(p.category)}</span>
        </div>
        <div class="part-summary">${stripEmojiStr(p.summary)}</div>
        <div class="part-params">${stripEmojiStr(p.params)}</div>
      </div>`
      )
      .join('');
  }

  _openPartsModal() {
    this._renderPartsModal();
    this.el.partsModal.removeAttribute('hidden');
  }

  _closePartsModal() {
    this.el.partsModal.setAttribute('hidden', '');
  }

  _openAiModal() {
    this.el.aiCopyFeedback.textContent = '';
    this.el.aiSpecPreview.textContent = stripEmojiStr(this.aiGuideText || '正在读取 AI 建模规范...');
    this.el.aiModal.removeAttribute('hidden');
  }

  _closeAiModal() {
    this.el.aiModal.setAttribute('hidden', '');
  }

  // ==================== UI Bindings ====================

  _bindUI() {
    // Project actions (New / Open / Recent / Save / Save As)
    this.el.btnProjNew.addEventListener('click', () => this._newProject());
    this.el.btnProjOpen.addEventListener('click', () => this._openProject(null));
    this.el.btnProjRecent.addEventListener('click', (e) => {
      e.stopPropagation();
      this._toggleMenu(this.el.recentMenu, this.el.btnProjOpen, () => this._renderRecentMenu());
    });
    this.el.btnProjSave.addEventListener('click', () => this._saveProject(false));
    this.el.btnProjSaveAs.addEventListener('click', () => this._saveProject(true));

    this.el.fileInputLcad.addEventListener('change', async (e) => {
      const f = e.target.files?.[0];
      e.target.value = '';
      if (!f) return;
      await this._loadBrowserFile(f);
    });

    // Undo / Redo / Clear / Run
    this.el.btnUndo.addEventListener('click', () => {
      if (this.editor.undo()) {
        this._refreshDirtyState();
        this.compileNow(false);
      }
    });
    this.el.btnRedo.addEventListener('click', () => {
      if (this.editor.redo()) {
        this._refreshDirtyState();
        this.compileNow(false);
      }
    });
    this.el.btnClearCode.addEventListener('click', () => {
      this.editor.setValue('', true);
      this._refreshDirtyState();
      this.compileNow(false);
    });
    this.el.btnRun.addEventListener('click', () => this.compileNow(false));

    // Unsaved confirmation modal
    this.el.btnUnsavedSave.addEventListener('click', () => this._resolveUnsavedModal('save'));
    this.el.btnUnsavedDiscard.addEventListener('click', () => this._resolveUnsavedModal('discard'));
    this.el.btnUnsavedCancel.addEventListener('click', () => this._resolveUnsavedModal('cancel'));
    this.el.unsavedModal.addEventListener('click', (e) => {
      if (e.target === this.el.unsavedModal) this._resolveUnsavedModal('cancel');
    });

    // Industrial Parts Modal (append to existing code!)
    this.el.btnImportPart.addEventListener('click', () => this._openPartsModal());
    this.el.btnClosePartsModal.addEventListener('click', () => this._closePartsModal());
    this.el.partsModal.addEventListener('click', (e) => {
      if (e.target === this.el.partsModal) this._closePartsModal();
    });
    this.el.partsCatTabs.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-cat]');
      if (!btn) return;
      this.activePartCat = btn.getAttribute('data-cat');
      this._renderPartsModal();
    });
    this.el.partsGrid.addEventListener('click', (e) => {
      const card = e.target.closest('.part-card');
      if (!card) return;
      const pid = card.getAttribute('data-part-id');
      const part = this.partsCatalog.find((p) => p.id === pid);
      if (!part) return;

      const wasEmpty = !this.editor.getValue().trim();
      this.editor.appendCode(part.source);
      this._refreshDirtyState();
      this._closePartsModal();
      this.compileNow(wasEmpty);
    });

    // AI Modal
    this.el.btnAiModal.addEventListener('click', () => this._openAiModal());
    this.el.btnCloseAiModal.addEventListener('click', () => this._closeAiModal());
    this.el.aiModal.addEventListener('click', (e) => {
      if (e.target === this.el.aiModal) this._closeAiModal();
    });
    this.el.btnCopyAiGuide.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(this.aiGuideText || '');
        this.el.aiCopyFeedback.textContent = '已复制规范全文到剪贴板';
      } catch (_) {
        this.el.aiCopyFeedback.textContent = '请选中下方文本手动复制';
      }
    });

    // Cheatsheet Drawer (tabs + search + click insert)
    this.el.drawerToggle.addEventListener('click', () => {
      const isHidden = this.el.drawerBody.hasAttribute('hidden');
      if (isHidden) {
        this.el.drawerBody.removeAttribute('hidden');
        this.el.drawerToggle.querySelector('.drawer-arrow').textContent = '▾';
      } else {
        this.el.drawerBody.setAttribute('hidden', '');
        this.el.drawerToggle.querySelector('.drawer-arrow').textContent = '▸';
      }
    });
    this.el.cheatTabs.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-mod]');
      if (!btn) return;
      this.activeCheatMod = btn.getAttribute('data-mod');
      this.el.cheatTabs.querySelectorAll('button').forEach((b) => b.classList.remove('is-active'));
      btn.classList.add('is-active');
      this._renderCheatsheet();
    });
    this.el.cheatSearch.addEventListener('input', () => {
      this.cheatQuery = this.el.cheatSearch.value || '';
      this._renderCheatsheet();
    });
    this.el.cheatsheetGrid.addEventListener('click', (e) => {
      const card = e.target.closest('.cheat-item');
      if (!card) return;
      const snip = card.getAttribute('data-insert');
      if (snip) this.editor.insertSnippet(snip);
    });

    // Standard camera views
    this.el.btnViewIso.addEventListener('click', () => this.viewport.setStandardView('iso'));
    this.el.btnViewFront.addEventListener('click', () => this.viewport.setStandardView('front'));
    this.el.btnViewTop.addEventListener('click', () => this.viewport.setStandardView('top'));
    this.el.btnViewRight.addEventListener('click', () => this.viewport.setStandardView('right'));
    this.el.btnFit.addEventListener('click', () => this.viewport.fitToModel(false));
    this.el.btnViewSketch.addEventListener('click', () => this._triggerSketchNormalView());

    // Ortho / Perspective toggle
    this.el.btnOrtho.addEventListener('click', () => {
      const next = !this.viewport.isOrtho;
      this.viewport.setOrtho(next);
      this.el.btnOrtho.classList.toggle('is-active', next);
      this.el.btnOrtho.textContent = next ? '正交投影' : '透视投影';
    });

    // Transparent view toggle + live opacity slider
    this.el.btnTransparent.addEventListener('click', () => {
      const next = !this.viewport.transparentMode;
      this.viewport.setTransparentMode(next);
      this.el.btnTransparent.classList.toggle('is-active', next);
      this.el.opacityControl.classList.toggle('is-dim', !next);
    });

    this.el.opacitySlider.addEventListener('input', () => {
      const pct = Number(this.el.opacitySlider.value);
      this.el.opacityVal.textContent = `${pct}%`;
      if (!this.viewport.transparentMode) {
        this.viewport.setTransparentMode(true);
        this.el.btnTransparent.classList.add('is-active');
        this.el.opacityControl.classList.remove('is-dim');
      }
      this.viewport.setOpacity(pct / 100.0);
    });

    // Triangle mesh view toggle (works simultaneously with transparent view)
    this.el.btnWireframe.addEventListener('click', () => {
      const next = !this.viewport.wireframeMode;
      this.viewport.setWireframeMode(next);
      this.el.btnWireframe.classList.toggle('is-active', next);
    });

    // B-Rep edges toggle
    this.el.btnEdges.addEventListener('click', () => {
      const next = !this.viewport.edgesVisible;
      this.viewport.setEdgesVisible(next);
      this.el.btnEdges.classList.toggle('is-active', next);
    });

    // Section plane popover
    this.el.btnSectionToggle.addEventListener('click', () => {
      const hidden = this.el.sectionPopover.hasAttribute('hidden');
      if (hidden) {
        this.el.sectionPopover.removeAttribute('hidden');
        this.el.btnSectionToggle.classList.add('is-active');
      } else {
        this.el.sectionPopover.setAttribute('hidden', '');
        this.el.btnSectionToggle.classList.toggle('is-active', this.el.sectionEnable.checked);
      }
    });

    const syncSection = () => {
      const enabled = this.el.sectionEnable.checked;
      const ratio = Number(this.el.sectionSlider.value) / 100.0;
      const axisBtn = this.el.sectionAxes.querySelector('button.is-active');
      const axis = axisBtn ? axisBtn.getAttribute('data-axis') : 'Z';
      this.el.sectionPct.textContent = `${Math.round(ratio * 100)}%`;
      this.viewport.setSection(enabled, axis, ratio);
      this.el.btnSectionToggle.classList.toggle('is-active', enabled || !this.el.sectionPopover.hasAttribute('hidden'));
    };

    this.el.sectionEnable.addEventListener('change', syncSection);
    this.el.sectionSlider.addEventListener('input', () => {
      if (!this.el.sectionEnable.checked) this.el.sectionEnable.checked = true;
      syncSection();
    });
    this.el.sectionAxes.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-axis]');
      if (!btn) return;
      this.el.sectionAxes.querySelectorAll('button').forEach((b) => b.classList.remove('is-active'));
      btn.classList.add('is-active');
      syncSection();
    });

    // Exports dropdown & formats
    this.el.btnExportMenuToggle.addEventListener('click', (e) => {
      e.stopPropagation();
      this._toggleMenu(this.el.exportMenu, this.el.btnExportMenuToggle);
    });
    this.el.btnExportStep.addEventListener('click', () => {
      this._closeMenus();
      this._exportFile('step');
    });
    this.el.btnExportDxf.addEventListener('click', () => {
      this._closeMenus();
      this._exportFile('dxf');
    });
    this.el.btnExportStl.addEventListener('click', () => {
      this._closeMenus();
      this._exportFile('stl');
    });

    // Dismiss floating menus when clicking elsewhere
    document.addEventListener('click', (e) => {
      if (!e.target.closest('.floating-menu') && !e.target.closest('#btnProjRecent') && !e.target.closest('#btnExportMenuToggle')) {
        this._closeMenus();
      }
    });

    // Drag & drop .lcad project files onto window
    window.addEventListener('dragenter', (e) => {
      if (e.dataTransfer?.types && Array.from(e.dataTransfer.types).includes('Files')) {
        this._dragDepth += 1;
        this.el.dragOverlay.removeAttribute('hidden');
      }
    });
    window.addEventListener('dragover', (e) => {
      if (e.dataTransfer?.types && Array.from(e.dataTransfer.types).includes('Files')) {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'copy';
      }
    });
    window.addEventListener('dragleave', () => {
      this._dragDepth = Math.max(0, this._dragDepth - 1);
      if (this._dragDepth === 0) this.el.dragOverlay.setAttribute('hidden', '');
    });
    window.addEventListener('drop', async (e) => {
      this._dragDepth = 0;
      this.el.dragOverlay.setAttribute('hidden', '');
      const files = e.dataTransfer?.files;
      if (!files || files.length === 0) return;
      e.preventDefault();
      const targetFile = Array.from(files).find((f) => f.name.toLowerCase().endsWith('.lcad')) || files[0];
      await this._loadBrowserFile(targetFile);
    });

    // Theme switching
    this.el.themeSeg.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-theme]');
      if (!btn) return;
      const theme = btn.getAttribute('data-theme');
      document.documentElement.setAttribute('data-theme', theme);
      this.el.themeSeg.querySelectorAll('button').forEach((b) => b.classList.remove('is-active'));
      btn.classList.add('is-active');
      this.viewport.setTheme(theme);
    });

    // Global keyboard shortcuts
    window.addEventListener('keydown', (e) => {
      const mod = e.ctrlKey || e.metaKey;
      const kLower = (e.key || '').toLowerCase();

      if (mod && kLower === 'enter') {
        e.preventDefault();
        this.compileNow(false);
        return;
      }
      if (mod && kLower === 's') {
        e.preventDefault();
        this._saveProject(Boolean(e.shiftKey));
        return;
      }
      if (mod && kLower === 'o') {
        e.preventDefault();
        this._openProject(null);
        return;
      }
      if (mod && kLower === 'n') {
        e.preventDefault();
        this._newProject();
        return;
      }

      if (e.key === 'Escape') {
        this._closeMenus();
        if (!this.el.unsavedModal.hasAttribute('hidden')) {
          this._resolveUnsavedModal('cancel');
          return;
        }
        if (!this.el.partsModal.hasAttribute('hidden')) {
          this._closePartsModal();
          return;
        }
        if (!this.el.aiModal.hasAttribute('hidden')) {
          this._closeAiModal();
          return;
        }
        document.activeElement?.blur();
        return;
      }

      const active = document.activeElement;
      const inTextInput = active && (
        active.tagName === 'TEXTAREA' ||
        (active.tagName === 'INPUT' && !['range', 'checkbox', 'button'].includes(active.type))
      );
      if ((e.key === 't' || e.key === 'T') && ((!inTextInput && !e.ctrlKey && !e.metaKey && !e.altKey) || e.altKey)) {
        e.preventDefault();
        this._triggerSketchNormalView();
      }
    });
  }

  _triggerSketchNormalView() {
    const res = this.viewport.flyToSketchNormal();
    this.el.hudMeasure.textContent = res.returned ? '已退回三维观察视角' : '已对齐当前草图正面';
  }

  async _loadCatalogAndSpec() {
    try {
      const [partsRes, specRes, projRes] = await Promise.all([
        fetch('/api/parts').then((r) => r.json()).catch(() => ({ parts: [] })),
        fetch('/api/ai/spec').then((r) => r.json()).catch(() => ({ guide: '' })),
        fetch('/api/project/state').then((r) => r.json()).catch(() => ({ ok: false })),
      ]);
      this.partsCatalog = partsRes.parts || [];
      this.aiGuideText = specRes.guide || '';
      if (projRes && projRes.ok) {
        this.nativeDialogAvailable = Boolean(projRes.native_dialog);
        this.recentProjects = projRes.recent || [];
        if (projRes.startup_project) {
          await this._loadProjectPayload(projRes.startup_project);
          this._setStatus('is-ok', `已打开 ${this.projectName}`);
        }
      }
    } catch (_) {}
  }

  // ==================== Native .lcad Project Lifecycle ====================

  _refreshDirtyState() {
    const nextDirty = this.editor.getValue() !== this.savedSource;
    if (nextDirty !== this.isDirty) {
      this.isDirty = nextDirty;
      this._updateProjectBadge();
    }
  }

  _updateProjectBadge() {
    const cleanName = stripEmojiStr(this.projectName || '未命名工程.lcad');
    this.el.projectFileBadge.textContent = cleanName;
    this.el.projectFileBadge.classList.toggle('is-dirty', this.isDirty);
    this.el.projectFileBadge.title = this.projectPath ? this.projectPath : '未保存的新建工程';
    document.title = `${cleanName}${this.isDirty ? ' *' : ''} — LogoCAD`;
  }

  _closeMenus() {
    this.el.recentMenu.setAttribute('hidden', '');
    this.el.exportMenu.setAttribute('hidden', '');
  }

  _toggleMenu(menuEl, anchorEl, beforeOpen = null) {
    const wasHidden = menuEl.hasAttribute('hidden');
    this._closeMenus();
    if (!wasHidden) return;
    if (beforeOpen) beforeOpen();
    const rect = anchorEl.getBoundingClientRect();
    menuEl.style.top = `${Math.round(rect.bottom + 4)}px`;
    const estRight = rect.left + 260;
    if (estRight > window.innerWidth - 10) {
      menuEl.style.left = 'auto';
      menuEl.style.right = `${Math.max(8, Math.round(window.innerWidth - rect.right))}px`;
    } else {
      menuEl.style.left = `${Math.round(rect.left)}px`;
      menuEl.style.right = 'auto';
    }
    menuEl.removeAttribute('hidden');
  }

  _renderRecentMenu() {
    if (!this.recentProjects || this.recentProjects.length === 0) {
      this.el.recentMenu.innerHTML = '<div class="menu-empty">暂无最近打开的工程</div>';
      return;
    }
    this.el.recentMenu.innerHTML = this.recentProjects
      .map(
        (item, idx) => `
      <button type="button" class="menu-item" data-recent-idx="${idx}" title="${item.path.replace(/"/g, '&quot;')}">
        <span class="menu-item-title">${stripEmojiStr(item.name)}</span>
        <span class="menu-item-sub">${stripEmojiStr(item.path)}</span>
      </button>`
      )
      .join('');
    this.el.recentMenu.querySelectorAll('button[data-recent-idx]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = Number(btn.getAttribute('data-recent-idx'));
        const rec = this.recentProjects[idx];
        this._closeMenus();
        if (rec) this._openProject(rec.path);
      });
    });
  }

  _confirmDiscardIfDirty() {
    if (!this.isDirty) return Promise.resolve(true);
    this.el.unsavedModalMsg.textContent = `工程「${stripEmojiStr(this.projectName)}」有未保存修改，是否先存盘再继续？`;
    this.el.unsavedModal.removeAttribute('hidden');
    return new Promise((resolve) => {
      this._unsavedResolver = resolve;
    });
  }

  async _resolveUnsavedModal(choice) {
    this.el.unsavedModal.setAttribute('hidden', '');
    const resolve = this._unsavedResolver;
    this._unsavedResolver = null;
    if (!resolve) return;
    if (choice === 'save') {
      const saved = await this._saveProject(false);
      resolve(saved);
    } else if (choice === 'discard') {
      resolve(true);
    } else {
      resolve(false);
    }
  }

  _collectProjectMeta() {
    return {
      theme: document.documentElement.getAttribute('data-theme') || 'parchment',
      splitRatio: Number((this.folioSplitPct / 100).toFixed(4)),
      viewport: this.viewport.getViewState(),
      editor: { cursorLine: this.editor.getCurrentLine() },
    };
  }

  _applyProjectMeta(meta) {
    if (!meta || typeof meta !== 'object') return;
    if (['parchment', 'vellum-light', 'walnut-night'].includes(meta.theme)) {
      document.documentElement.setAttribute('data-theme', meta.theme);
      this.el.themeSeg.querySelectorAll('button').forEach((b) => {
        b.classList.toggle('is-active', b.getAttribute('data-theme') === meta.theme);
      });
      this.viewport.setTheme(meta.theme);
    }
    if (typeof meta.splitRatio === 'number') {
      const pct = Math.max(30, Math.min(76, meta.splitRatio * 100));
      this.folioSplitPct = pct;
      this.el.vpPane.style.flex = `0 0 ${pct.toFixed(2)}%`;
      this.viewport.resize();
    }
    if (meta.viewport && typeof meta.viewport === 'object') {
      const vp = meta.viewport;
      this.viewport.setViewState(vp);
      const isOrtho = Boolean(vp.isOrtho);
      this.el.btnOrtho.classList.toggle('is-active', isOrtho);
      this.el.btnOrtho.textContent = isOrtho ? '正交投影' : '透视投影';

      const isTrans = Boolean(vp.transparent);
      this.el.btnTransparent.classList.toggle('is-active', isTrans);
      this.el.opacityControl.classList.toggle('is-dim', !isTrans);
      if (vp.opacity !== undefined) {
        const pct = Math.round(Number(vp.opacity) * 100);
        this.el.opacitySlider.value = String(pct);
        this.el.opacityVal.textContent = `${pct}%`;
      }
      this.el.btnWireframe.classList.toggle('is-active', Boolean(vp.wireframe));
      this.el.btnEdges.classList.toggle('is-active', vp.edges !== false);

      if (vp.section && typeof vp.section === 'object') {
        const secOn = Boolean(vp.section.enabled);
        const ax = vp.section.axis || 'Z';
        const sr = Math.round((vp.section.ratio ?? 0.5) * 100);
        this.el.sectionEnable.checked = secOn;
        this.el.sectionSlider.value = String(sr);
        this.el.sectionPct.textContent = `${sr}%`;
        this.el.sectionAxes.querySelectorAll('button').forEach((b) => {
          b.classList.toggle('is-active', b.getAttribute('data-axis') === ax);
        });
        this.el.btnSectionToggle.classList.toggle('is-active', secOn);
      }
    }
    if (meta.editor?.cursorLine) {
      this.editor.setCursorLine(meta.editor.cursorLine);
    }
  }

  async _loadProjectPayload(data) {
    this._closeMenus();
    this.projectPath = data.path || null;
    this.projectName = data.name || '未命名工程.lcad';
    this.savedSource = data.source || '';
    this.isDirty = false;
    if (Array.isArray(data.recent)) this.recentProjects = data.recent;

    this.editor.resetHistoryWithValue(this.savedSource);
    this._updateProjectBadge();

    if (data.meta) {
      this._applyProjectMeta(data.meta);
    }

    const cr = data.compile_result;
    if (cr && cr.ok) {
      this._applyCompileResult(cr, !data.meta?.viewport);
      if (data.meta) this._applyProjectMeta(data.meta);
    } else if (cr && cr.ok === false) {
      this.lastResult = null;
      this.viewport.setModel({ parts: [] });
      this._resetOriginCursorHud();
      this.el.hudSpecs.textContent = '';
      this.editor.setErrorLine(cr.line || 1);
      this.el.errorBanner.textContent = stripEmojiStr(cr.error || '编译失败');
      this._setStatus('is-err', `第 ${cr.line || 1} 行出错`);
    } else {
      this.lastResult = null;
      this.editor.setErrorLine(0);
      this.el.errorBanner.textContent = '';
      this.viewport.setModel({ parts: [] });
      this._resetOriginCursorHud();
      this.el.hudSpecs.textContent = '';
      this._setStatus('is-ok', '就绪 · 空白画布');
    }
  }

  async _newProject() {
    this._closeMenus();
    if (!(await this._confirmDiscardIfDirty())) return;
    this.projectPath = null;
    this.projectName = '未命名工程.lcad';
    this.savedSource = '';
    this.isDirty = false;
    this.editor.resetHistoryWithValue('');
    this._updateProjectBadge();
    await this.compileNow(false);
    this._setStatus('is-ok', '已新建空白工程');
  }

  async _openProject(explicitPath = null) {
    this._closeMenus();
    if (!(await this._confirmDiscardIfDirty())) return;
    if (explicitPath === null && !this.nativeDialogAvailable) {
      this.el.fileInputLcad.click();
      return;
    }
    this._setStatus('is-busy', '正在打开工程...');
    try {
      const resp = await fetch('/api/project/open', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: explicitPath }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        this._setStatus('is-err', stripEmojiStr(data.error || '打开工程失败'));
        return;
      }
      if (data.cancelled) {
        this._setStatus('is-ok', '已取消打开');
        return;
      }
      await this._loadProjectPayload(data);
      this._setStatus('is-ok', `已打开 ${this.projectName}`);
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
    }
  }

  async _loadBrowserFile(fileObj) {
    if (!(await this._confirmDiscardIfDirty())) return;
    this._setStatus('is-busy', `正在载入 ${fileObj.name}...`);
    try {
      const raw = await fileObj.text();
      const resp = await fetch('/api/project/parse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ raw_content: raw, filename: fileObj.name }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        this._setStatus('is-err', stripEmojiStr(data.error || '载入工程失败'));
        return;
      }
      await this._loadProjectPayload(data);
      this._setStatus('is-ok', `已载入 ${this.projectName}`);
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
    }
  }

  async _saveProject(saveAs = false) {
    this._closeMenus();
    this.editor.pushHistoryNow();
    const src = this.editor.getValue();
    const meta = this._collectProjectMeta();

    if (!this.nativeDialogAvailable && (!this.projectPath || saveAs)) {
      const payload = { version: 1, saved_at: new Date().toISOString(), name: this.projectName, ...meta };
      const text = `// @LOGOCAD-PROJECT v1\n// @META ${JSON.stringify(payload)}\n\n${src.replace(/\s+$/, '')}\n`;
      const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = this.projectName.toLowerCase().endsWith('.lcad') ? this.projectName : `${this.projectName}.lcad`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      this.savedSource = src;
      this.isDirty = false;
      this._updateProjectBadge();
      this._setStatus('is-ok', `已下载工程 ${a.download}`);
      return true;
    }

    this._setStatus('is-busy', '正在保存工程...');
    try {
      const resp = await fetch('/api/project/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          path: this.projectPath,
          suggested_name: this.projectName,
          source: src,
          meta,
          save_as: Boolean(saveAs),
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        this._setStatus('is-err', stripEmojiStr(data.error || '保存工程失败'));
        return false;
      }
      if (data.cancelled) {
        this._setStatus('is-ok', '已取消保存');
        return false;
      }
      this.projectPath = data.path;
      this.projectName = data.name;
      this.savedSource = src;
      this.isDirty = false;
      if (Array.isArray(data.recent)) this.recentProjects = data.recent;
      this._updateProjectBadge();
      this._setStatus('is-ok', `已保存 ${this.projectName}`);
      return true;
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
      return false;
    }
  }

  _startAiPoll() {
    setInterval(async () => {
      try {
        const resp = await fetch(`/api/ai/poll?since=${this.aiRev}`);
        if (!resp.ok) return;
        const data = await resp.json();
        if (!data.has_update) return;
        this.aiRev = data.rev;
        this.editor.setValue(data.source || '', true);
        this._refreshDirtyState();
        if (data.compile_result) {
          this._applyCompileResult(data.compile_result, Boolean(data.fit_camera));
          this._setStatus('is-ok', `AI 已同步 · ${data.compile_result.elapsed_ms} ms`);
        }
      } catch (_) {}
    }, 650);
  }

  _scheduleCompile() {
    clearTimeout(this.compileTimer);
    this.compileTimer = setTimeout(() => {
      this.compileNow(false);
    }, 340);
  }

  async compileNow(fitCamera = false) {
    const source = this.editor.getValue();
    if (!source.trim()) {
      this.lastResult = null;
      this.editor.setErrorLine(0);
      this.el.errorBanner.textContent = '';
      this.viewport.setModel({ parts: [] });
      this._resetOriginCursorHud();
      this.el.hudSpecs.textContent = '';
      this._setStatus('is-ok', '就绪 · 空白画布');
      return;
    }

    if (this.isCompiling) {
      this.pendingCompile = true;
      return;
    }
    this.isCompiling = true;
    this._setStatus('is-busy', '内核计算中...');

    try {
      const resp = await fetch('/api/compile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source }),
      });
      const data = await resp.json();

      if (!data.ok) {
        this.editor.setErrorLine(data.line || 1);
        this.el.errorBanner.textContent = stripEmojiStr(data.error || '编译失败');
        this._setStatus('is-err', `第 ${data.line || 1} 行出错`);
      } else {
        this._applyCompileResult(data, fitCamera);
      }
    } catch (err) {
      this._setStatus('is-err', '内核连接异常');
      this.el.errorBanner.textContent = stripEmojiStr(err.message);
    } finally {
      this.isCompiling = false;
      if (this.pendingCompile) {
        this.pendingCompile = false;
        this.compileNow(false);
      }
    }
  }

  _applyCompileResult(data, fitCamera) {
    this.lastResult = data;
    this.editor.setErrorLine(0);
    this.el.errorBanner.textContent = '';

    this.viewport.setModel(data.model);
    this._syncCursorForLine(this.editor.getCurrentLine());
    if (fitCamera && data.model?.parts?.length > 0) {
      this.viewport.fitToModel(true);
    }
    this._updateModelHud(data.model);

    const m = data.model || {};
    const tris = (m.parts || []).reduce((acc, p) => acc + (p.triCount || 0), 0);
    if (m.shell_count > 0 && m.solid_count === 0) {
      this._setStatus('is-ok', `就绪 · 薄曲面 ${data.elapsed_ms} ms · ${tris} 面`);
    } else if ((m.parts || []).length === 0) {
      this._setStatus('is-ok', `游标草图态 · ${data.elapsed_ms} ms`);
    } else {
      this._setStatus('is-ok', `就绪 · ${data.elapsed_ms} ms · ${tris} 面`);
    }
  }

  _resetOriginCursorHud() {
    const origin = { pos: [0, 0, 0], x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
    const emptySk = { kind: 'empty', loops: [], wires: [], bbox: [0, 0, 0, 0], area: 0 };
    this.viewport.setCursorAndSketch(origin, emptySk);
    this._updateCursorHud(origin, emptySk);
  }

  _onCursorLineChange(line) {
    this.el.editorLineInfo.textContent = `第 ${line} 行`;
    this._syncCursorForLine(line);
  }

  _syncCursorForLine(line) {
    if (!this.lastResult) return;
    const snaps = this.lastResult.line_snapshots || {};
    let snap = snaps[String(line)];
    if (!snap) {
      for (let ln = line; ln >= 1; ln--) {
        if (snaps[String(ln)]) {
          snap = snaps[String(ln)];
          break;
        }
      }
    }
    const cursor = snap?.cursor || this.lastResult.cursor;
    const sketch = snap?.sketch || this.lastResult.sketch;
    this.viewport.setCursorAndSketch(cursor, sketch);
    this._updateCursorHud(cursor, sketch);
  }

  _updateCursorHud(cursor, sketch) {
    if (!cursor) return;
    const p = cursor.pos || [0, 0, 0];
    const z = cursor.z || [0, 0, 1];
    let skInfo = '';
    if (sketch?.kind === 'face' && sketch.area > 0) {
      skInfo = ` | 草图面 ${sketch.area.toFixed(1)} mm²`;
    } else if (sketch?.kind === 'wire') {
      skInfo = ' | 2D 线框 (未 FILL)';
    }
    this.el.hudCursor.innerHTML =
      `游标 <span class="hud-val">(${p[0].toFixed(1)}, ${p[1].toFixed(1)}, ${p[2].toFixed(1)})</span>` +
      ` 法向 <span class="hud-val">(${z[0].toFixed(2)}, ${z[1].toFixed(2)}, ${z[2].toFixed(2)})</span>${skInfo}`;
  }

  _updateModelHud(model) {
    if (!model || !model.parts || model.parts.length === 0) {
      this.el.hudSpecs.textContent = '';
      return;
    }
    const sz = model.bbox?.size || [0, 0, 0];
    if (model.shell_count > 0 && model.solid_count === 0) {
      this.el.hudSpecs.innerHTML =
        `包络 <span class="hud-val">${sz[0].toFixed(1)} × ${sz[1].toFixed(1)} × ${sz[2].toFixed(1)} mm</span>` +
        `薄曲面面积 <span class="hud-val">${model.area_mm2.toFixed(2)} mm²</span>` +
        `体积 <span class="hud-val">0 (未封盖)</span>`;
      return;
    }
    this.el.hudSpecs.innerHTML =
      `包络 <span class="hud-val">${sz[0].toFixed(1)} × ${sz[1].toFixed(1)} × ${sz[2].toFixed(1)} mm</span>` +
      `体积 <span class="hud-val">${model.volume_cm3.toFixed(2)} cm³</span>` +
      `铝重 <span class="hud-val">${model.mass_alu_g.toFixed(1)} g</span>`;
  }

  _setStatus(cls, text) {
    this.el.statusPill.classList.remove('is-ok', 'is-busy', 'is-err');
    this.el.statusPill.classList.add(cls);
    this.el.statusText.textContent = stripEmojiStr(text);
  }

  async _exportFile(fmt) {
    const src = this.editor.getValue();
    if (!src.trim()) {
      this._setStatus('is-err', '空白画布无可导出内容');
      return;
    }
    const stem = (this.projectName || 'logocad_part').replace(/\.lcad$/i, '') || 'logocad_part';

    if (this.nativeDialogAvailable) {
      this._setStatus('is-busy', `正在导出 ${fmt.toUpperCase()}...`);
      try {
        const resp = await fetch('/api/project/export-dialog', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ format: fmt, source: src, suggested_name: stem }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || data.detail || '导出失败');
        }
        if (data.cancelled) {
          this._setStatus('is-ok', '已取消导出');
          return;
        }
        this._setStatus('is-ok', `已导出 ${data.name}`);
      } catch (err) {
        this._setStatus('is-err', stripEmojiStr(err.message));
      }
      return;
    }

    this._setStatus('is-busy', `正在导出 ${fmt.toUpperCase()}...`);
    try {
      const resp = await fetch(`/api/export/${fmt}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source: src, filename: stem }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: '导出失败' }));
        throw new Error(err.detail || '导出失败');
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${stem}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      this._setStatus('is-ok', `已导出 ${fmt.toUpperCase()}`);
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
    }
  }
}

window.addEventListener('DOMContentLoaded', () => {
  window.__logocad = new LogoCADApp();
});
