/**
 * Line-numbered code editor with:
 * - 120-step Undo / Redo snapshot stack (Ctrl+Z / Ctrl+Y / toolbar buttons)
 * - IME-style floating autocomplete popup (ArrowUp/ArrowDown + Enter/Tab)
 * - Real-time cursor line tracking for 3D viewport synchronization
 */

import { COMMAND_CATALOG } from './catalog.js?v=2.2';

export class CodeEditor {
  constructor(textareaEl, gutterEl, scrollWrapEl, activeBandEl, imePopupEl, callbacks = {}) {
    this.textarea = textareaEl;
    this.gutter = gutterEl;
    this.scrollWrap = scrollWrapEl;
    this.activeBand = activeBandEl;
    this.imePopup = imePopupEl;

    this.onCursorLine = callbacks.onCursorLine || null;
    this.onChange = callbacks.onChange || null;
    this.onHistoryChange = callbacks.onHistoryChange || null;

    this.activeLine = 1;
    this.errorLine = 0;
    this.lineHeight = 22;

    // Undo / Redo stack
    this.undoStack = [{ value: '', start: 0, end: 0 }];
    this.redoStack = [];
    this.maxHistory = 120;
    this.typingDebounceTimer = null;

    // IME autocomplete state
    this.imeVisible = false;
    this.imeMatches = [];
    this.imeIndex = 0;
    this.imePrefixStart = 0;

    this._createMirror();
    this._bindEvents();
    this.syncGutter();
    this._emitHistoryState();
  }

  _createMirror() {
    this.mirror = document.createElement('div');
    this.mirror.className = 'ime-mirror';
    this.scrollWrap.appendChild(this.mirror);
  }

  _bindEvents() {
    this.textarea.addEventListener('input', () => {
      this._autoResizeHeight();
      this.syncGutter();
      this._emitLine();
      this._scheduleHistorySnapshot();
      this._updateImeSuggestions();
      if (this.onChange) this.onChange(this.getValue());
    });

    this.textarea.addEventListener('click', () => {
      this._emitLine();
      this.hideIme();
    });

    this.textarea.addEventListener('keyup', (e) => {
      if (['ArrowUp', 'ArrowDown', 'Enter', 'Tab', 'Escape'].includes(e.key)) return;
      this._emitLine();
    });

    this.textarea.addEventListener('focus', () => this._emitLine());

    this.textarea.addEventListener('blur', () => {
      setTimeout(() => {
        if (document.activeElement !== this.textarea) {
          this.hideIme();
        }
      }, 150);
    });

    this.scrollWrap.addEventListener('scroll', () => {
      this.gutter.scrollTop = this.scrollWrap.scrollTop;
      if (this.imeVisible) this._positionImePopup();
    });

    this.textarea.addEventListener('keydown', (e) => {
      // IME candidate navigation when popup is visible
      if (this.imeVisible && this.imeMatches.length > 0) {
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          e.stopPropagation();
          this.imeIndex = (this.imeIndex + 1) % this.imeMatches.length;
          this._renderImeList();
          return;
        }
        if (e.key === 'ArrowUp') {
          e.preventDefault();
          e.stopPropagation();
          this.imeIndex = (this.imeIndex - 1 + this.imeMatches.length) % this.imeMatches.length;
          this._renderImeList();
          return;
        }
        if (e.key === 'Enter' || e.key === 'Tab') {
          e.preventDefault();
          e.stopPropagation();
          this._acceptImeCandidate(this.imeIndex);
          return;
        }
        if (e.key === 'Escape') {
          e.preventDefault();
          e.stopPropagation();
          this.hideIme();
          return;
        }
      }

      // Undo / Redo shortcuts
      if ((e.ctrlKey || e.metaKey) && !e.altKey) {
        const k = e.key.toLowerCase();
        if (k === 'z' && !e.shiftKey) {
          e.preventDefault();
          this.undo();
          return;
        }
        if (k === 'y' || (k === 'z' && e.shiftKey)) {
          e.preventDefault();
          this.redo();
          return;
        }
      }

      // Tab inserts 2 spaces
      if (e.key === 'Tab') {
        e.preventDefault();
        this.pushHistoryNow();
        const start = this.textarea.selectionStart;
        const end = this.textarea.selectionEnd;
        const val = this.textarea.value;
        this.textarea.value = val.slice(0, start) + '  ' + val.slice(end);
        this.textarea.selectionStart = this.textarea.selectionEnd = start + 2;
        this._afterProgrammaticEdit();
      }
    });

    if (this.imePopup) {
      this.imePopup.addEventListener('mousedown', (e) => {
        // Prevent textarea blur before click executes
        e.preventDefault();
      });
      this.imePopup.addEventListener('click', (e) => {
        const item = e.target.closest('.ime-item');
        if (!item) return;
        const idx = Number(item.getAttribute('data-idx'));
        if (!Number.isNaN(idx)) {
          this._acceptImeCandidate(idx);
          this.textarea.focus();
        }
      });
    }
  }

  // ==================== History Stack (Undo / Redo) ====================

  _currentSnap() {
    return {
      value: this.textarea.value,
      start: this.textarea.selectionStart || 0,
      end: this.textarea.selectionEnd || 0,
    };
  }

  _scheduleHistorySnapshot() {
    clearTimeout(this.typingDebounceTimer);
    this.typingDebounceTimer = setTimeout(() => {
      this.pushHistoryNow();
    }, 260);
  }

  pushHistoryNow() {
    clearTimeout(this.typingDebounceTimer);
    const snap = this._currentSnap();
    const top = this.undoStack[this.undoStack.length - 1];
    if (top && top.value === snap.value) return;
    this.undoStack.push(snap);
    if (this.undoStack.length > this.maxHistory) {
      this.undoStack.shift();
    }
    this.redoStack = [];
    this._emitHistoryState();
  }

  canUndo() {
    return this.undoStack.length > 1 || (
      this.undoStack.length === 1 && this.textarea.value !== this.undoStack[0].value
    );
  }

  canRedo() {
    return this.redoStack.length > 0;
  }

  undo() {
    clearTimeout(this.typingDebounceTimer);
    const curVal = this.textarea.value;
    const top = this.undoStack[this.undoStack.length - 1];
    if (top && top.value !== curVal) {
      // Unsaved trailing typing becomes redoable immediately
      this.redoStack.push(this._currentSnap());
      this._restoreSnap(top);
      return true;
    }
    if (this.undoStack.length <= 1) return false;
    const popped = this.undoStack.pop();
    this.redoStack.push(popped);
    this._restoreSnap(this.undoStack[this.undoStack.length - 1]);
    return true;
  }

  redo() {
    clearTimeout(this.typingDebounceTimer);
    if (this.redoStack.length === 0) return false;
    const next = this.redoStack.pop();
    this.undoStack.push(next);
    this._restoreSnap(next);
    return true;
  }

  _restoreSnap(snap) {
    this.textarea.value = snap.value;
    this.textarea.selectionStart = snap.start;
    this.textarea.selectionEnd = snap.end;
    this.hideIme();
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true);
    this._emitHistoryState();
    if (this.onChange) this.onChange(this.getValue(), true);
  }

  _emitHistoryState() {
    if (this.onHistoryChange) {
      this.onHistoryChange({ canUndo: this.canUndo(), canRedo: this.canRedo() });
    }
  }

  // ==================== Content Operations ====================

  getValue() {
    return this.textarea.value;
  }

  setValue(text, recordHistory = true) {
    if (recordHistory) this.pushHistoryNow();
    this.textarea.value = text || '';
    this.errorLine = 0;
    this.hideIme();
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true);
    if (recordHistory) this.pushHistoryNow();
  }

  resetHistoryWithValue(text) {
    clearTimeout(this.typingDebounceTimer);
    this.textarea.value = text || '';
    this.textarea.selectionStart = 0;
    this.textarea.selectionEnd = 0;
    this.errorLine = 0;
    this.undoStack = [{ value: this.textarea.value, start: 0, end: 0 }];
    this.redoStack = [];
    this.hideIme();
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true);
    this._emitHistoryState();
  }

  setCursorLine(lineNum) {
    const targetLn = Math.max(1, Number(lineNum) || 1);
    const lines = this.textarea.value.split('\n');
    const clamped = Math.min(targetLn, lines.length);
    let offset = 0;
    for (let i = 0; i < clamped - 1; i++) {
      offset += lines[i].length + 1;
    }
    this.textarea.selectionStart = offset;
    this.textarea.selectionEnd = offset;
    this._emitLine(true);
    const targetTop = Math.max(0, (clamped - 4) * this.lineHeight);
    this.scrollWrap.scrollTop = targetTop;
  }

  appendCode(blockText) {
    this.pushHistoryNow();
    const cur = this.textarea.value;
    const trimmed = cur.replace(/\s+$/, '');
    const sep = trimmed.length > 0 ? '\n\n' : '';
    const next = trimmed + sep + blockText.trim() + '\n';
    this.textarea.value = next;
    this.textarea.selectionStart = this.textarea.selectionEnd = next.length;
    this.errorLine = 0;
    this.hideIme();
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true);
    this.pushHistoryNow();
    // Scroll editor cleanly to bottom to show newly appended part
    this.scrollWrap.scrollTop = this.scrollWrap.scrollHeight;
  }

  insertSnippet(snippet) {
    this.pushHistoryNow();
    const start = this.textarea.selectionStart ?? this.textarea.value.length;
    const end = this.textarea.selectionEnd ?? start;
    const val = this.textarea.value;
    const prefix = start > 0 && val[start - 1] !== '\n' ? '\n' : '';
    const ins = prefix + snippet + '\n';
    this.textarea.value = val.slice(0, start) + ins + val.slice(end);
    this.textarea.selectionStart = this.textarea.selectionEnd = start + ins.length;
    this._afterProgrammaticEdit();
    this.textarea.focus();
  }

  _afterProgrammaticEdit() {
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true);
    this.pushHistoryNow();
    if (this.onChange) this.onChange(this.getValue());
  }

  // ==================== IME Autocomplete Popup ====================

  _updateImeSuggestions() {
    if (!this.imePopup) return;
    const pos = this.textarea.selectionStart || 0;
    const textBefore = this.textarea.value.slice(0, pos);
    // Avoid autocomplete inside // or # comments or quotes
    const lineStart = textBefore.lastIndexOf('\n') + 1;
    const curLineBefore = textBefore.slice(lineStart);
    if (curLineBefore.includes('//') || curLineBefore.includes('#') || curLineBefore.includes(';')) {
      this.hideIme();
      return;
    }

    const match = curLineBefore.match(/([A-Za-z_][A-Za-z0-9_]*)$/);
    if (!match || match[1].length < 1) {
      this.hideIme();
      return;
    }

    const word = match[1];
    const upper = word.toUpperCase();
    this.imePrefixStart = pos - word.length;

    const prefixHits = [];
    const containsHits = [];
    for (const item of COMMAND_CATALOG) {
      const cmdU = item.cmd.toUpperCase();
      if (cmdU === upper) continue; // Already typed exact command
      if (cmdU.startsWith(upper)) {
        prefixHits.push(item);
      } else if (cmdU.includes(upper) || item.desc.toUpperCase().includes(upper)) {
        containsHits.push(item);
      }
    }

    const merged = prefixHits.concat(containsHits).slice(0, 5);
    if (merged.length === 0) {
      this.hideIme();
      return;
    }

    this.imeMatches = merged;
    this.imeIndex = 0;
    this.imeVisible = true;
    this._renderImeList();
    this._positionImePopup();
    this.imePopup.removeAttribute('hidden');
  }

  _renderImeList() {
    if (!this.imePopup) return;
    const modLabels = { '2d': '2D', '3d': '3D', logic: '逻辑' };
    this.imePopup.innerHTML = this.imeMatches
      .map((item, idx) => {
        const activeCls = idx === this.imeIndex ? ' is-selected' : '';
        return `
          <div class="ime-item${activeCls}" data-idx="${idx}">
            <span class="ime-num">${idx + 1}</span>
            <span class="ime-tag">${modLabels[item.mod] || ''}</span>
            <span class="ime-sig">${item.sig}</span>
            <span class="ime-desc">${item.desc}</span>
          </div>`;
      })
      .join('');
  }

  _positionImePopup() {
    if (!this.imePopup || !this.mirror) return;
    const pos = this.textarea.selectionStart || 0;
    const textBefore = this.textarea.value.slice(0, pos);

    // Sync mirror width and content up to caret
    this.mirror.style.width = `${this.textarea.clientWidth}px`;
    this.mirror.textContent = textBefore;
    const marker = document.createElement('span');
    marker.textContent = '\u200b';
    this.mirror.appendChild(marker);

    const caretTop = marker.offsetTop - this.scrollWrap.scrollTop;
    const caretLeft = marker.offsetLeft - this.scrollWrap.scrollLeft;

    const wrapRect = this.scrollWrap.getBoundingClientRect();
    let left = Math.max(8, Math.min(wrapRect.width - 330, caretLeft));
    let top = caretTop + this.lineHeight + 4;
    if (top + 170 > wrapRect.height && caretTop > 160) {
      top = Math.max(6, caretTop - 165);
    }

    this.imePopup.style.left = `${left}px`;
    this.imePopup.style.top = `${top}px`;
  }

  _acceptImeCandidate(idx) {
    const item = this.imeMatches[idx];
    if (!item) return;
    this.pushHistoryNow();

    const pos = this.textarea.selectionStart || 0;
    const val = this.textarea.value;
    // Use clean inline token (keep block insert concise on IME accept, e.g. 'BODY ', 'CIRCLE ', 'sin(')
    const token = item.insert.includes('\n') ? `${item.cmd} ` : item.insert;
    const before = val.slice(0, this.imePrefixStart);
    const after = val.slice(pos);

    this.textarea.value = before + token + after;
    const newCaret = before.length + token.length;
    this.textarea.selectionStart = this.textarea.selectionEnd = newCaret;
    this.hideIme();
    this._afterProgrammaticEdit();
  }

  hideIme() {
    this.imeVisible = false;
    this.imeMatches = [];
    if (this.imePopup) {
      this.imePopup.setAttribute('hidden', '');
    }
  }

  // ==================== Gutter & Line Highlight ====================

  setErrorLine(line) {
    this.errorLine = Number(line) || 0;
    this.syncGutter();
  }

  getCurrentLine() {
    const pos = this.textarea.selectionStart || 0;
    const slice = this.textarea.value.slice(0, pos);
    return slice.split('\n').length;
  }

  _emitLine(force = false) {
    const line = this.getCurrentLine();
    if (line !== this.activeLine || force) {
      this.activeLine = line;
      this._updateActiveBand();
      this._updateGutterHighlight();
      if (this.onCursorLine) this.onCursorLine(line);
    }
  }

  _updateActiveBand() {
    const top = 10 + (this.activeLine - 1) * this.lineHeight;
    this.activeBand.style.top = `${top}px`;
  }

  _autoResizeHeight() {
    const lines = Math.max(24, this.textarea.value.split('\n').length + 4);
    const needed = 20 + lines * this.lineHeight;
    this.textarea.style.height = `${needed}px`;
  }

  syncGutter() {
    const count = Math.max(1, this.textarea.value.split('\n').length);
    let html = '';
    for (let i = 1; i <= count; i++) {
      let cls = 'gutter-line';
      if (i === this.activeLine) cls += ' is-active';
      if (i === this.errorLine) cls += ' is-error';
      html += `<div class="${cls}" data-line="${i}">${i}</div>`;
    }
    this.gutter.innerHTML = html;
    this._updateActiveBand();
  }

  _updateGutterHighlight() {
    const children = this.gutter.children;
    for (let i = 0; i < children.length; i++) {
      const el = children[i];
      const ln = i + 1;
      el.classList.toggle('is-active', ln === this.activeLine);
      el.classList.toggle('is-error', ln === this.errorLine);
    }
  }
}
