/* ── Photos Organizer – main SPA ─────────────────────────────────────── */

// ── API client ───────────────────────────────────────────────────────────────
const api = {
  async get(path) {
    const r = await fetch(path);
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },
  async post(path, body) {
    const r = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },
  async patch(path, body) {
    const r = await fetch(path, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },
  async delete(path, body) {
    const r = await fetch(path, {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },
};

// ── State ─────────────────────────────────────────────────────────────────────
const state = {
  currentView: 'gallery',
  gallery: {
    photos: [],
    total: 0,
    offset: 0,
    limit: 60,
    selected: new Set(),
  },
  categories: [],
  aiAvailable: false,
  lbPhotos: [],
  lbIndex: 0,
};

// ── Helpers ───────────────────────────────────────────────────────────────────
function fmt_size(bytes) {
  if (!bytes) return '—';
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB';
  if (bytes < 1073741824) return (bytes / 1048576).toFixed(1) + ' MB';
  return (bytes / 1073741824).toFixed(2) + ' GB';
}

function fmt_date(iso) {
  if (!iso) return '—';
  return iso.substring(0, 10);
}

function show_toast(msg, type = 'info') {
  const t = document.createElement('div');
  t.className = `toast toast-${type}`;
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.classList.add('show'), 10);
  setTimeout(() => { t.classList.remove('show'); setTimeout(() => t.remove(), 300); }, 3500);
}

// Inject toast styles once
(function () {
  const s = document.createElement('style');
  s.textContent = `
    .toast{position:fixed;bottom:24px;right:24px;z-index:9999;
      background:var(--surface-3);border:1px solid var(--border-hi);
      border-radius:var(--radius);padding:10px 16px;font-size:13px;
      color:var(--text-1);box-shadow:0 8px 30px rgba(0,0,0,.5);
      opacity:0;transform:translateY(10px);transition:.25s ease;pointer-events:none;}
    .toast.show{opacity:1;transform:translateY(0);}
    .toast-success{border-color:rgba(34,197,94,.5);color:var(--success);}
    .toast-danger{border-color:rgba(239,68,68,.5);color:var(--danger);}
    .toast-warning{border-color:rgba(245,158,11,.5);color:var(--warning);}
  `;
  document.head.appendChild(s);
})();

// ── Navigation ────────────────────────────────────────────────────────────────
function navigate(view) {
  state.currentView = view;
  document.querySelectorAll('.nav-item').forEach(el => el.classList.toggle('active', el.dataset.view === view));
  document.querySelectorAll('.view').forEach(el => el.classList.toggle('active', el.id === `view-${view}`));
  if (view === 'gallery') refresh_gallery();
  if (view === 'categories') render_categories_view();
  if (view === 'stats') render_stats();
  if (view === 'duplicates') render_duplicates_list();
  if (view === 'android-org') load_adb_org_categories();
  if (view === 'search') {
    searchCatDatalist.innerHTML = state.categories.map(c => `<option value="${c.name}" />`).join('');
  }
}

document.querySelectorAll('.nav-item').forEach(btn =>
  btn.addEventListener('click', () => navigate(btn.dataset.view))
);

// ── Scan ──────────────────────────────────────────────────────────────────────
const folderInput    = document.getElementById('folder-input');
const btnScan        = document.getElementById('btn-scan');
const btnBrowseLocal = document.getElementById('btn-browse-local');
const maxFilesLocal  = document.getElementById('max-files-local');
const maxFilesAdb    = document.getElementById('max-files-adb');
const scanProgress   = document.getElementById('scan-progress');
const scanFill       = document.getElementById('scan-fill');
const btnScanStop    = document.getElementById('btn-scan-stop');
let _currentScanSessionId = null;
let _currentScanMode      = 'local';
const scanLabel    = document.getElementById('scan-label');

// ── ADB mode ──────────────────────────────────────────────────────────────────
const modeLocalBtn   = document.getElementById('mode-local');
const modeAdbBtn     = document.getElementById('mode-adb');
const localPanel     = document.getElementById('scan-local-panel');
const adbPanel       = document.getElementById('scan-adb-panel');
const adbDot         = document.getElementById('adb-status-dot');
const adbLabel       = document.getElementById('adb-status-label');
const adbRemoteDir   = document.getElementById('adb-remote-dir');
const btnAdbScan     = document.getElementById('btn-adb-scan');

let scanMode = 'local';

async function check_adb_status() {
  try {
    const s = await api.get('/api/adb/status');
    if (!s.available) {
      adbDot.className = 'adb-dot adb-dot-err';
      adbLabel.textContent = 'adb non trovato';
    } else if (s.devices.length === 0) {
      adbDot.className = 'adb-dot adb-dot-off';
      adbLabel.textContent = 'Nessun dispositivo';
    } else {
      const dev = s.devices[0];
      adbDot.className = 'adb-dot adb-dot-on';
      adbLabel.textContent = dev.model || dev.serial;
    }
  } catch {
    adbDot.className = 'adb-dot adb-dot-err';
    adbLabel.textContent = 'Errore ADB';
  }
}

[modeLocalBtn, modeAdbBtn].forEach(btn => btn.addEventListener('click', () => {
  scanMode = btn.dataset.mode;
  modeLocalBtn.classList.toggle('active', scanMode === 'local');
  modeAdbBtn.classList.toggle('active', scanMode === 'adb');
  localPanel.classList.toggle('hidden', scanMode !== 'local');
  adbPanel.classList.toggle('hidden', scanMode !== 'adb');
  if (scanMode === 'adb') check_adb_status();
}));

// ── Generic scan progress handler ────────────────────────────────────────────
async function run_scan_stream(start_url, start_body, stream_url_fn, cancel_url_fn) {
  let skipped = 0;
  try {
    const { session_id } = await api.post(start_url, start_body);
    _currentScanSessionId = session_id;
    scanProgress.classList.remove('hidden');
    btnScanStop.classList.remove('hidden');
    scanFill.style.width = '0%';
    scanLabel.textContent = 'Avvio scansione…';

    const response = await fetch(stream_url_fn(session_id));
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        try {
          const ev = JSON.parse(line.slice(6));
          if (ev.type === 'start') {
            skipped = 0;
            scanLabel.textContent = `0 / ${ev.total} file`;
          } else if (ev.type === 'progress') {
            const pct = ev.total ? Math.round((ev.current / ev.total) * 100) : 0;
            scanFill.style.width = pct + '%';
            if (ev.skipped) skipped++;
            scanLabel.textContent = `${ev.current} / ${ev.total} — ${ev.file}`;
          } else if (ev.type === 'phase') {
            scanLabel.textContent = ev.label;
          } else if (ev.type === 'complete') {
            scanFill.style.width = '100%';
            const newLabel = ev.indexed > 0
              ? `✓ ${ev.indexed} nuove` + (skipped > 0 ? `, ${skipped} già presenti` : '')
              : skipped > 0
                ? `✓ Tutto aggiornato (${skipped} foto già presenti)`
                : '✓ Nessuna foto trovata';
            scanLabel.textContent = newLabel;
            const toastMsg = ev.indexed > 0
              ? `${ev.indexed} nuove foto indicizzate`
              : `Scansione completata: ${skipped} foto già presenti`;
            show_toast(toastMsg, 'success');
            if (state.currentView === 'gallery') refresh_gallery();
          } else if (ev.type === 'cancelled') {
            scanFill.style.width = '100%';
            const newLabel = ev.indexed > 0
              ? `⏹ Interrotta — ${ev.indexed} nuove, ${skipped} già presenti`
              : `⏹ Interrotta — ${skipped} foto già presenti`;
            scanLabel.textContent = newLabel;
            show_toast('Scansione interrotta', 'warning');
            if (state.currentView === 'gallery') refresh_gallery();
          } else if (ev.type === 'error') {
            scanLabel.textContent = `Errore: ${ev.message}`;
            show_toast(ev.message, 'danger');
          }
        } catch (_) {}
      }
    }
  } catch (err) {
    scanLabel.textContent = 'Errore: ' + err.message;
    show_toast('Errore: ' + err.message, 'danger');
  } finally {
    _currentScanSessionId = null;
    btnScanStop.classList.add('hidden');
    btnScan.disabled = false;
    btnAdbScan.disabled = false;
  }
}

btnScanStop.addEventListener('click', async () => {
  if (!_currentScanSessionId) return;
  const url = _currentScanMode === 'adb'
    ? `/api/adb/scan/${_currentScanSessionId}/cancel`
    : `/api/scan/${_currentScanSessionId}/cancel`;
  try { await api.post(url, {}); } catch (_) {}
  btnScanStop.disabled = true;
});

btnScan.addEventListener('click', async () => {
  const folder = folderInput.value.trim();
  if (!folder) { show_toast('Inserisci il percorso della cartella', 'warning'); return; }
  const max_files = parseInt(maxFilesLocal.value) || null;
  _currentScanMode = 'local';
  btnScan.disabled = true;
  btnScanStop.disabled = false;
  await run_scan_stream(
    '/api/scan/start',
    { folder_path: folder, max_files },
    (sid) => `/api/scan/${sid}/stream`
  );
});

// Browse buttons — call macOS native folder picker
async function _pick_folder() {
  try {
    const data = await api.get('/api/pick-folder');
    return data.path || null;
  } catch (_) { return null; }
}

if (btnBrowseLocal) {
  btnBrowseLocal.addEventListener('click', async () => {
    const path = await _pick_folder();
    if (path) folderInput.value = path;
  });
}

const btnBrowseOrg = document.getElementById('btn-browse-org');
if (btnBrowseOrg) {
  btnBrowseOrg.addEventListener('click', async () => {
    const path = await _pick_folder();
    if (path) document.getElementById('org-target').value = path;
  });
}

// ── ADB folder browser ────────────────────────────────────────────────────────
const adbBrowserModal  = document.getElementById('modal-adb-browser');
const adbBrowserList   = document.getElementById('adb-browser-list');
const adbBrowserCrumb  = document.getElementById('adb-browser-breadcrumb');
const btnAdbBrwCancel  = document.getElementById('btn-adb-browser-cancel');
const btnAdbBrwSelect  = document.getElementById('btn-adb-browser-select');
let   _adbBrowserPath  = '/sdcard';

async function _adb_browser_load(path) {
  _adbBrowserPath = path;
  adbBrowserCrumb.textContent = path;
  adbBrowserList.innerHTML = '<span class="adb-loading">Caricamento…</span>';
  try {
    const data = await api.get(`/api/adb/ls?path=${encodeURIComponent(path)}`);
    if (data.error && !data.dirs.length) {
      adbBrowserList.innerHTML = `<span class="adb-empty">Impossibile leggere la cartella</span>`;
      return;
    }
    const parts = path.split('/').filter(Boolean);
    const upHtml = parts.length > 1
      ? `<div class="adb-dir-item adb-dir-up" data-path="/${parts.slice(0, -1).join('/')}">Su (..)</div>`
      : '';
    const dirsHtml = data.dirs.length
      ? data.dirs.map(d =>
          `<div class="adb-dir-item" data-path="${path}/${d}">${d}</div>`
        ).join('')
      : '<span class="adb-empty">Nessuna sottocartella</span>';
    adbBrowserList.innerHTML = upHtml + dirsHtml;
  } catch (err) {
    adbBrowserList.innerHTML = `<span class="adb-empty">Errore: ${err.message}</span>`;
  }
}

adbBrowserList.addEventListener('click', (e) => {
  const item = e.target.closest('[data-path]');
  if (item) _adb_browser_load(item.dataset.path);
});

btnAdbBrwCancel.addEventListener('click', () => {
  adbBrowserModal.classList.add('hidden');
  overlay.classList.add('hidden');
});

btnAdbBrwSelect.addEventListener('click', () => {
  if (_adbBrowserCallback) _adbBrowserCallback(_adbBrowserPath);
  adbBrowserModal.classList.add('hidden');
  overlay.classList.add('hidden');
});

// Generic helper: open ADB browser and call cb(selectedPath) on confirm
function open_adb_browser(startPath, cb) {
  _adbBrowserCallback = cb;
  adbBrowserModal.classList.remove('hidden');
  overlay.classList.remove('hidden');
  _adb_browser_load(startPath || '/sdcard');
}

let _adbBrowserCallback = null;

const btnBrowseAdb = document.getElementById('btn-browse-adb');
if (btnBrowseAdb) {
  btnBrowseAdb.addEventListener('click', () =>
    open_adb_browser(adbRemoteDir.value.trim() || '/sdcard', (p) => { adbRemoteDir.value = p; })
  );
}

btnAdbScan.addEventListener('click', async () => {
  const remote = adbRemoteDir.value.trim() || '/sdcard/DCIM';
  const max_files = parseInt(maxFilesAdb.value) || null;
  _currentScanMode = 'adb';
  btnAdbScan.disabled = true;
  btnScanStop.disabled = false;
  await run_scan_stream(
    '/api/adb/scan/start',
    { remote_dir: remote, max_files },
    (sid) => `/api/adb/scan/${sid}/stream`
  );
});

// ── Gallery ───────────────────────────────────────────────────────────────────
const photoGrid     = document.getElementById('photo-grid');
const galSearch     = document.getElementById('gallery-search');
const galCategory   = document.getElementById('gallery-category');
const galFrom       = document.getElementById('gallery-from');
const galTo         = document.getElementById('gallery-to');
const galSort       = document.getElementById('gallery-sort');
const btnDelSel     = document.getElementById('btn-delete-selected');
const selCount      = document.getElementById('selected-count');
const pagination    = document.getElementById('gallery-pagination');

let _gallery_timer = null;

function gallery_filters() {
  const [sort_by, sort_order] = galSort.value.split('|');
  return {
    category: galCategory.value || null,
    date_from: galFrom.value || null,
    date_to:   galTo.value   || null,
    search:    galSearch.value.trim() || null,
    sort_by, sort_order,
    limit: state.gallery.limit,
    offset: state.gallery.offset,
  };
}

async function refresh_gallery() {
  const filters = gallery_filters();
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(filters)) if (v != null) qs.set(k, v);
  try {
    const data = await api.get('/api/photos?' + qs);
    state.gallery.photos = data.photos;
    state.gallery.total  = data.total;
    render_gallery();
    render_pagination();
  } catch (err) {
    show_toast('Errore caricamento galleria: ' + err.message, 'danger');
  }
}

function render_gallery() {
  const { photos, selected } = state.gallery;
  if (!photos.length) {
    photoGrid.innerHTML = `<div class="empty-state">
      <svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>
      <p>Nessuna foto trovata</p>
      <small>Inserisci il percorso della cartella Android e clicca "Scansiona"</small>
    </div>`;
    return;
  }

  photoGrid.innerHTML = photos.map((p, idx) => {
    const isSel = selected.has(p.id);
    const cat = p.category && p.category !== 'uncategorized' ? p.category : null;
    return `<div class="photo-card${isSel ? ' selected' : ''}" data-id="${p.id}" data-idx="${idx}">
      <img src="/api/photos/${p.id}/thumbnail" alt="${p.file_name}" loading="lazy" />
      <div class="photo-card-check"></div>
      <div class="photo-card-overlay">
        <span class="photo-card-name">${p.file_name}</span>
      </div>
      ${cat ? `<span class="photo-card-cat">${cat}</span>` : ''}
    </div>`;
  }).join('');

  photoGrid.querySelectorAll('.photo-card').forEach(card => {
    card.addEventListener('click', (e) => {
      if (e.shiftKey || e.ctrlKey || e.metaKey || selected.size > 0) {
        toggle_select(card.dataset.id);
      } else {
        open_lightbox(+card.dataset.idx);
      }
    });
    card.querySelector('.photo-card-check').addEventListener('click', (e) => {
      e.stopPropagation();
      toggle_select(card.dataset.id);
    });
  });

  update_selection_ui();
}

function toggle_select(id) {
  if (state.gallery.selected.has(id)) state.gallery.selected.delete(id);
  else state.gallery.selected.add(id);
  const card = photoGrid.querySelector(`[data-id="${id}"]`);
  if (card) card.classList.toggle('selected', state.gallery.selected.has(id));
  update_selection_ui();
}

function update_selection_ui() {
  const n = state.gallery.selected.size;
  btnDelSel.classList.toggle('hidden', n === 0);
  selCount.textContent = n;
}

function render_pagination() {
  const { total, limit, offset } = state.gallery;
  const pages = Math.ceil(total / limit);
  const current = Math.floor(offset / limit);
  if (pages <= 1) { pagination.innerHTML = `<span class="pagination-info">${total} foto</span>`; return; }

  let html = `<span class="pagination-info">${total} foto</span>`;
  const prev = current - 1;
  const next = current + 1;
  if (prev >= 0) html += `<button onclick="go_page(${prev})">‹</button>`;
  const start = Math.max(0, current - 2);
  const end   = Math.min(pages - 1, current + 2);
  for (let i = start; i <= end; i++) {
    html += `<button class="${i === current ? 'active' : ''}" onclick="go_page(${i})">${i + 1}</button>`;
  }
  if (next < pages) html += `<button onclick="go_page(${next})">›</button>`;
  pagination.innerHTML = html;
}

window.go_page = function (page) {
  state.gallery.offset = page * state.gallery.limit;
  refresh_gallery();
};

// Debounced filter listeners
[galSearch, galFrom, galTo, galSort, galCategory].forEach(el =>
  el.addEventListener('input', () => {
    clearTimeout(_gallery_timer);
    state.gallery.offset = 0;
    state.gallery.selected.clear();
    _gallery_timer = setTimeout(refresh_gallery, 350);
  })
);

// Bulk delete
btnDelSel.addEventListener('click', async () => {
  const ids = [...state.gallery.selected];
  if (!ids.length) return;
  const confirmed = await confirm_dialog(
    `Elimina ${ids.length} foto`,
    `Rimuovere ${ids.length} foto dal database? Le foto NON verranno cancellate dal disco.`
  );
  if (!confirmed) return;
  try {
    await api.delete('/api/photos', { ids, delete_from_disk: false });
    state.gallery.selected.clear();
    show_toast(`${ids.length} foto rimosse`, 'success');
    refresh_gallery();
  } catch (err) {
    show_toast('Errore eliminazione: ' + err.message, 'danger');
  }
});

// ── Lightbox ──────────────────────────────────────────────────────────────────
const lightbox = document.getElementById('lightbox');
const lbImg    = document.getElementById('lb-img');
const lbMeta   = document.getElementById('lb-meta');
const lbClose  = document.getElementById('lb-close');
const lbPrev   = document.getElementById('lb-prev');
const lbNext   = document.getElementById('lb-next');

function open_lightbox(idx) {
  state.lbPhotos = state.gallery.photos;
  state.lbIndex  = idx;
  show_lb_photo();
  lightbox.classList.remove('hidden');
}

function show_lb_photo() {
  const p = state.lbPhotos[state.lbIndex];
  if (!p) return;
  lbImg.src = `/api/photos/${p.id}/original`;
  lbMeta.innerHTML = [
    p.taken_at && `<span><strong>${fmt_date(p.taken_at)}</strong>data scatto</span>`,
    p.camera_model && `<span><strong>${p.camera_model}</strong>fotocamera</span>`,
    `<span><strong>${fmt_size(p.file_size)}</strong>dimensione</span>`,
    (p.width && p.height) && `<span><strong>${p.width}×${p.height}</strong>risoluzione</span>`,
    p.category !== 'uncategorized' && `<span><strong>${p.category}</strong>categoria</span>`,
  ].filter(Boolean).join('');
  lbPrev.style.visibility = state.lbIndex > 0 ? 'visible' : 'hidden';
  lbNext.style.visibility = state.lbIndex < state.lbPhotos.length - 1 ? 'visible' : 'hidden';
}

lbClose.addEventListener('click', () => lightbox.classList.add('hidden'));
lbPrev.addEventListener('click', () => { if (state.lbIndex > 0) { state.lbIndex--; show_lb_photo(); } });
lbNext.addEventListener('click', () => { if (state.lbIndex < state.lbPhotos.length - 1) { state.lbIndex++; show_lb_photo(); } });
lightbox.addEventListener('click', e => { if (e.target === lightbox) lightbox.classList.add('hidden'); });
document.addEventListener('keydown', e => {
  if (lightbox.classList.contains('hidden')) return;
  if (e.key === 'ArrowLeft') lbPrev.click();
  if (e.key === 'ArrowRight') lbNext.click();
  if (e.key === 'Escape') lightbox.classList.add('hidden');
});

// ── Duplicates ────────────────────────────────────────────────────────────────
const btnDetect     = document.getElementById('btn-detect-dupes');
const useAiCheck    = document.getElementById('use-ai-check');
const dupesProgress = document.getElementById('dupes-progress');
const dupesFill     = document.getElementById('dupes-fill');
const dupesLabel    = document.getElementById('dupes-label');
const dupesList     = document.getElementById('dupes-list');
const badgeDupes    = document.getElementById('badge-duplicates');

// dupSelection[group_id] = Set<photo_id>  — photos marked for deletion
const dupSelection = {};
// Cached groups from last API load
let _dupGroups = [];

function _method_label(m) {
  return { md5: 'Identico (MD5)', phash: 'Simile (pHash)', ai: 'AI (Ollama)' }[m] || m;
}

function _init_group_sel(group) {
  if (dupSelection[group.id]) return;
  // Default: keep the photo with the largest file (best quality), delete the rest
  const best = group.photos.reduce((a, b) => b.file_size > a.file_size ? b : a);
  dupSelection[group.id] = new Set(group.photos.filter(p => p.id !== best.id).map(p => p.id));
}

function _render_group_html(group) {
  _init_group_sel(group);
  const sel = dupSelection[group.id];
  const delCount = sel.size;
  const keepCount = group.photos.length - delCount;

  const photos_html = group.photos.map(p => {
    const isDel = sel.has(p.id);
    const sizeMb = fmt_size(p.file_size);
    return `<div class="dupe-photo ${isDel ? 'dupe-photo-del' : 'dupe-photo-keep'}"
                 data-gid="${group.id}" data-pid="${p.id}" data-total="${group.photos.length}">
      <div class="dupe-photo-badge">
        ${isDel
          ? '<span class="dupe-badge-del">✕ Elimina</span>'
          : '<span class="dupe-badge-keep">✓ Tieni</span>'}
      </div>
      <div class="dupe-photo-zoom" data-zoom="${p.id}">🔍</div>
      <img src="/api/photos/${p.id}/thumbnail" alt="${p.file_name}" />
      <div class="dupe-photo-info">
        <strong title="${p.file_name}">${p.file_name}</strong>
        <span>${sizeMb}</span>
        <span>${fmt_date(p.taken_at || p.file_date)}</span>
        ${(p.width && p.height) ? `<span>${p.width}×${p.height}</span>` : ''}
      </div>
    </div>`;
  }).join('');

  const delLabel = delCount > 0
    ? `<span style="color:var(--danger);font-weight:600">${delCount} da eliminare</span>`
    : `<span style="color:var(--text-3)">nessuna selezionata</span>`;

  return `<div class="dupe-group" id="grp-${group.id}">
    <div class="dupe-group-header">
      <span class="method-badge method-${group.method}">${_method_label(group.method)}</span>
      ${group.similarity < 1 ? `<span>~${Math.round(group.similarity * 100)}% simili</span>` : ''}
      <span>${group.photos.length} foto</span>
      <span id="del-count-${group.id}">${delLabel}</span>
      <span class="tip-text">Clicca su una foto per cambiarla tra Tieni / Elimina</span>
    </div>
    <div class="dupe-photos">${photos_html}</div>
    <div class="dupe-actions">
      <label class="checkbox-label">
        <input type="checkbox" id="disk-del-${group.id}" />
        Cancella anche dal disco
      </label>
      <button class="btn btn-sm btn-secondary" data-reset="${group.id}">Reset</button>
      <button class="btn btn-sm btn-danger" id="apply-btn-${group.id}"
              data-apply="${group.id}" ${delCount === 0 ? 'disabled' : ''}>
        Elimina${delCount > 0 ? ` (${delCount})` : ''}
      </button>
    </div>
  </div>`;
}

// ── Event delegation for the whole dupes list ──────────────────────────────
dupesList.addEventListener('click', async (e) => {
  // Zoom/lightbox icon
  const zoom = e.target.closest('[data-zoom]');
  if (zoom) {
    e.stopPropagation();
    const pid = zoom.dataset.zoom;
    lbImg.src = `/api/photos/${pid}/original`;
    lbMeta.innerHTML = '';
    state.lbPhotos = [{ id: pid }];
    state.lbIndex = 0;
    lightbox.classList.remove('hidden');
    return;
  }

  // Photo card click → toggle keep/delete
  const card = e.target.closest('.dupe-photo[data-gid]');
  if (card) {
    const gid = card.dataset.gid;
    const pid = card.dataset.pid;
    const total = +card.dataset.total;
    const sel = dupSelection[gid];
    if (!sel) return;

    const isDel = sel.has(pid);
    const keepCount = total - sel.size;

    if (!isDel) {
      // Want to mark for deletion — need at least 1 kept
      if (keepCount <= 1) {
        show_toast('Almeno una foto deve essere mantenuta', 'warning');
        return;
      }
      sel.add(pid);
    } else {
      sel.delete(pid); // unmark → keep it
    }

    // Update just this card (no full re-render)
    const nowDel = sel.has(pid);
    card.className = `dupe-photo ${nowDel ? 'dupe-photo-del' : 'dupe-photo-keep'}`;
    card.querySelector('.dupe-photo-badge').innerHTML = nowDel
      ? '<span class="dupe-badge-del">✕ Elimina</span>'
      : '<span class="dupe-badge-keep">✓ Tieni</span>';

    // Update header count and apply button
    const delCount = sel.size;
    const countEl = document.getElementById(`del-count-${gid}`);
    if (countEl) {
      countEl.innerHTML = delCount > 0
        ? `<span style="color:var(--danger);font-weight:600">${delCount} da eliminare</span>`
        : `<span style="color:var(--text-3)">nessuna selezionata</span>`;
    }
    const applyBtn = document.getElementById(`apply-btn-${gid}`);
    if (applyBtn) {
      applyBtn.disabled = delCount === 0;
      applyBtn.textContent = `Elimina${delCount > 0 ? ` (${delCount})` : ''}`;
    }
    return;
  }

  // Reset button
  const resetBtn = e.target.closest('[data-reset]');
  if (resetBtn) {
    const gid = resetBtn.dataset.reset;
    delete dupSelection[gid];
    const group = _dupGroups.find(g => g.id === gid);
    if (group) {
      const el = document.getElementById(`grp-${gid}`);
      if (el) el.outerHTML = _render_group_html(group);
    }
    return;
  }

  // Apply / delete button
  const applyBtn = e.target.closest('[data-apply]');
  if (applyBtn && !applyBtn.disabled) {
    const gid = applyBtn.dataset.apply;
    const sel = dupSelection[gid];
    if (!sel || sel.size === 0) return;
    const ids = [...sel];
    const fromDisk = document.getElementById(`disk-del-${gid}`)?.checked || false;
    const diskNote = fromDisk
      ? '\n⚠️ I file verranno eliminati definitivamente dal disco.'
      : '\nI record verranno rimossi dal database; i file resteranno sul dispositivo.';
    const confirmed = await confirm_dialog(
      `Elimina ${ids.length} foto`,
      `Confermi l\'eliminazione di ${ids.length} foto?${diskNote}`
    );
    if (!confirmed) return;
    try {
      await api.delete('/api/photos', { ids, delete_from_disk: fromDisk });
      delete dupSelection[gid];
      show_toast(`${ids.length} foto eliminate`, 'success');
      document.getElementById(`grp-${gid}`)?.remove();
      _dupGroups = _dupGroups.filter(g => g.id !== gid);
      badgeDupes.textContent = _dupGroups.length;
      badgeDupes.hidden = _dupGroups.length === 0;
      if (!_dupGroups.length) {
        dupesList.innerHTML = `<div class="empty-state">
          <svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>
          <p>Nessun duplicato rimasto</p></div>`;
      }
    } catch (err) {
      show_toast('Errore: ' + err.message, 'danger');
    }
  }
});

// ── Render list from API ───────────────────────────────────────────────────
async function render_duplicates_list() {
  try {
    const data = await api.get('/api/duplicates');
    _dupGroups = data.groups;
    badgeDupes.textContent = _dupGroups.length;
    badgeDupes.hidden = _dupGroups.length === 0;

    if (!_dupGroups.length) {
      dupesList.innerHTML = `<div class="empty-state">
        <svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>
        <p>Nessun duplicato trovato</p>
        <small>Clicca "Rileva duplicati" per avviare la scansione</small>
      </div>`;
      return;
    }
    dupesList.innerHTML = _dupGroups.map(g => _render_group_html(g)).join('');
    btnBulkDelete.disabled = _dupGroups.length === 0;
  } catch (err) {
    show_toast('Errore caricamento duplicati: ' + err.message, 'danger');
  }
}

// ── Bulk-delete wizard ─────────────────────────────────────────────────────
const modalBulkDel   = document.getElementById('modal-bulk-del');
const bulkDelFill    = document.getElementById('bulk-del-fill');
const bulkDelCounter = document.getElementById('bulk-del-counter');
const bulkDelGroupInfo = document.getElementById('bulk-del-group-info');
const bulkDelPhotos  = document.getElementById('bulk-del-photos');
const bulkDelDisk    = document.getElementById('bulk-del-disk');
const btnBulkApply   = document.getElementById('btn-bulk-apply');
const btnBulkSkip    = document.getElementById('btn-bulk-skip');
const btnBulkStop    = document.getElementById('btn-bulk-stop');
const btnBulkDelete  = document.getElementById('btn-bulk-delete');

const _bulk = {
  groups: [], index: 0, total: 0,
  photosDeleted: 0, groupsProcessed: 0,
  running: false, sel: null,
};

function _bulk_open() {
  if (!_dupGroups.length) return;
  Object.assign(_bulk, {
    groups: [..._dupGroups], index: 0, total: _dupGroups.length,
    photosDeleted: 0, groupsProcessed: 0, running: true, sel: null,
  });
  overlay.classList.remove('hidden');
  modalBulkDel.classList.remove('hidden');
  _bulk_show_group();
}

function _bulk_close(withSummary = false) {
  _bulk.running = false;
  modalBulkDel.classList.add('hidden');
  overlay.classList.add('hidden');
  if (withSummary) {
    const g = _bulk.groupsProcessed;
    const p = _bulk.photosDeleted;
    const msg = p > 0
      ? `Completato: ${p} foto eliminate (${g} gruppi elaborati su ${_bulk.total})`
      : g > 0
        ? `Completato: ${g} gruppi elaborati, nessuna foto eliminata`
        : 'Nessun gruppo elaborato';
    show_toast(msg, p > 0 ? 'success' : 'info');
    if (p > 0) render_duplicates_list();
  }
}

function _bulk_show_group() {
  if (!_bulk.running) return;
  if (_bulk.index >= _bulk.groups.length) { _bulk_close(true); return; }

  const group = _bulk.groups[_bulk.index];
  const pct = (_bulk.index / _bulk.total) * 100;
  bulkDelFill.style.width = pct + '%';
  bulkDelCounter.textContent = `Gruppo ${_bulk.index + 1} di ${_bulk.total}`;

  // init selection: keep photo with largest file_size, delete rest
  const best = group.photos.reduce((a, b) => b.file_size > a.file_size ? b : a);
  _bulk.sel = new Set(group.photos.filter(p => p.id !== best.id).map(p => p.id));

  bulkDelGroupInfo.innerHTML =
    `<span class="method-badge method-${group.method}">${_method_label(group.method)}</span>`
    + (group.similarity < 1 ? `<span>~${Math.round(group.similarity * 100)}% simili</span>` : '')
    + `<span>${group.photos.length} foto nel gruppo</span>`;

  bulkDelPhotos.innerHTML = group.photos.map(p => {
    const del = _bulk.sel.has(p.id);
    return `<div class="dupe-photo ${del ? 'dupe-photo-del' : 'dupe-photo-keep'}" data-bpid="${p.id}">
      <div class="dupe-photo-badge">${del ? '<span class="dupe-badge-del">✕ Elimina</span>' : '<span class="dupe-badge-keep">✓ Tieni</span>'}</div>
      <div class="dupe-photo-zoom" data-zoom="${p.id}">🔍</div>
      <img src="/api/photos/${p.id}/thumbnail" alt="${p.file_name}" />
      <div class="dupe-photo-info">
        <strong title="${p.file_name}">${p.file_name}</strong>
        <span>${fmt_size(p.file_size)}</span>
        <span>${fmt_date(p.taken_at || p.file_date)}</span>
        ${(p.width && p.height) ? `<span>${p.width}×${p.height}</span>` : ''}
      </div>
    </div>`;
  }).join('');

  _bulk_sync_apply_btn();
}

function _bulk_sync_apply_btn() {
  const n = _bulk.sel ? _bulk.sel.size : 0;
  btnBulkApply.disabled = n === 0;
  btnBulkApply.textContent = n > 0 ? `Elimina ${n} e avanti →` : 'Nessuna selezione';
}

// photo card click → toggle keep/delete
bulkDelPhotos.addEventListener('click', (e) => {
  const zoom = e.target.closest('[data-zoom]');
  if (zoom) {
    lbImg.src = `/api/photos/${zoom.dataset.zoom}/original`;
    lbMeta.innerHTML = '';
    state.lbPhotos = [{ id: zoom.dataset.zoom }];
    state.lbIndex = 0;
    lightbox.classList.remove('hidden');
    return;
  }
  const card = e.target.closest('.dupe-photo[data-bpid]');
  if (!card || !_bulk.sel) return;
  const pid = parseInt(card.dataset.bpid, 10);
  const total = _bulk.groups[_bulk.index].photos.length;
  const isDel = _bulk.sel.has(pid);
  if (!isDel && (total - _bulk.sel.size) <= 1) {
    show_toast('Almeno una foto deve essere mantenuta', 'warning'); return;
  }
  isDel ? _bulk.sel.delete(pid) : _bulk.sel.add(pid);
  const nowDel = _bulk.sel.has(pid);
  card.className = `dupe-photo ${nowDel ? 'dupe-photo-del' : 'dupe-photo-keep'}`;
  card.querySelector('.dupe-photo-badge').innerHTML = nowDel
    ? '<span class="dupe-badge-del">✕ Elimina</span>'
    : '<span class="dupe-badge-keep">✓ Tieni</span>';
  _bulk_sync_apply_btn();
});

btnBulkApply.addEventListener('click', async () => {
  if (!_bulk.running || !_bulk.sel || _bulk.sel.size === 0) return;
  btnBulkApply.disabled = true;
  btnBulkSkip.disabled = true;
  const ids = [..._bulk.sel];
  try {
    await api.delete('/api/photos', { ids, delete_from_disk: bulkDelDisk.checked });
    _bulk.photosDeleted += ids.length;
    const gid = _bulk.groups[_bulk.index].id;
    _dupGroups = _dupGroups.filter(g => g.id !== gid);
    delete dupSelection[gid];
    badgeDupes.textContent = _dupGroups.length;
    badgeDupes.hidden = _dupGroups.length === 0;
  } catch (err) {
    show_toast('Errore eliminazione: ' + err.message, 'danger');
  }
  btnBulkSkip.disabled = false;
  _bulk.groupsProcessed++;
  _bulk.index++;
  _bulk_show_group();
});

btnBulkSkip.addEventListener('click', () => {
  if (!_bulk.running) return;
  _bulk.groupsProcessed++;
  _bulk.index++;
  _bulk_show_group();
});

btnBulkStop.addEventListener('click', () => _bulk_close(true));

btnBulkDelete.addEventListener('click', _bulk_open);

// ── Detect button (single clean handler) ──────────────────────────────────
btnDetect.addEventListener('click', async () => {
  if (btnDetect.disabled) return;
  // Clear stale selection state from previous detection
  Object.keys(dupSelection).forEach(k => delete dupSelection[k]);
  _dupGroups = [];

  dupesProgress.classList.remove('hidden');
  dupesFill.style.width = '0%';
  dupesLabel.textContent = 'Avvio rilevamento…';
  btnDetect.disabled = true;
  dupesList.innerHTML = '<div class="empty-state"><p>Rilevamento in corso…</p></div>';

  const use_ai = useAiCheck.checked;
  try {
    const response = await fetch('/api/duplicates/detect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ use_ai }),
    });
    if (!response.ok) {
      const text = await response.text();
      throw new Error(text || `HTTP ${response.status}`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let completed = false;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        try {
          const ev = JSON.parse(line.slice(6));
          if (ev.type === 'phase') {
            dupesLabel.textContent = ev.label;
          } else if (ev.type === 'phase_done') {
            dupesFill.style.width = ({ md5: '33', phash: '66', ai: '90' }[ev.phase] || '50') + '%';
          } else if (ev.type === 'complete') {
            completed = true;
            dupesFill.style.width = '100%';
            dupesLabel.textContent = `✓ Trovati ${ev.groups} gruppi di duplicati`;
            show_toast(`Trovati ${ev.groups} gruppi`, ev.groups > 0 ? 'warning' : 'success');
            await render_duplicates_list();
          }
        } catch (_) {}
      }
    }
    if (!completed) {
      // Stream ended without 'complete' — render whatever is in the DB
      await render_duplicates_list();
    }
  } catch (err) {
    dupesLabel.textContent = 'Errore: ' + err.message;
    show_toast('Errore rilevamento: ' + err.message, 'danger');
  } finally {
    btnDetect.disabled = false;
  }
});


// ── Organize ──────────────────────────────────────────────────────────────────
const orgTarget     = document.getElementById('org-target');
const orgMode       = document.getElementById('org-mode');
const orgCategory   = document.getElementById('org-category');
const btnOrgPreview = document.getElementById('btn-org-preview');
const btnOrgExecute = document.getElementById('btn-org-execute');
const orgPreview    = document.getElementById('org-preview');
const orgPreviewTitle = document.getElementById('org-preview-title');
const orgPreviewList  = document.getElementById('org-preview-list');
const orgResult     = document.getElementById('org-result');

function org_operation() {
  return document.querySelector('input[name="org-op"]:checked')?.value || 'copy';
}

btnOrgPreview.addEventListener('click', async () => {
  const target = orgTarget.value.trim();
  if (!target) { show_toast('Inserisci la cartella di destinazione', 'warning'); return; }
  try {
    const data = await api.post('/api/organize/preview', {
      target_folder: target,
      mode: orgMode.value,
      category: orgCategory.value || null,
    });
    orgPreviewTitle.textContent =
      `${data.total} foto da ${org_operation() === 'move' ? 'spostare' : 'copiare'}` +
      (data.skipped ? ` (${data.skipped} senza data saltate)` : '');
    orgPreviewList.innerHTML = data.moves.slice(0, 100).map(m =>
      `<div class="org-move-row">
        <span class="org-move-from" title="${m.from}">${m.file_name}</span>
        <span class="org-move-arrow">→</span>
        <span class="org-move-to" title="${m.to}">${m.to.split('/').slice(-3).join('/')}</span>
      </div>`
    ).join('') + (data.moves.length > 100 ? `<div style="color:var(--text-3);font-size:11px;padding-top:4px;">…e altre ${data.moves.length - 100} foto</div>` : '');
    orgPreview.classList.remove('hidden');
    orgResult.classList.add('hidden');
    btnOrgExecute.disabled = data.total === 0;
  } catch (err) {
    show_toast('Errore anteprima: ' + err.message, 'danger');
  }
});

btnOrgExecute.addEventListener('click', async () => {
  const op = org_operation();
  const confirmed = await confirm_dialog(
    op === 'move' ? 'Sposta foto' : 'Copia foto',
    `Procedere con l'operazione? Questa azione non è facilmente reversibile.`
  );
  if (!confirmed) return;
  btnOrgExecute.disabled = true;
  btnOrgPreview.disabled = true;
  try {
    const data = await api.post('/api/organize/execute', {
      target_folder: orgTarget.value.trim(),
      mode: orgMode.value,
      operation: op,
      category: orgCategory.value || null,
    });
    orgResult.classList.remove('hidden');
    orgResult.className = `org-result card ${data.errors.length ? 'err' : 'ok'}`;
    orgResult.innerHTML = `<strong>${data.done} / ${data.total} foto elaborate con successo</strong>` +
      (data.errors.length ? `<br/><span class="text-danger">${data.errors.length} errori:</span><ul>${data.errors.slice(0,10).map(e => `<li>${e.file}: ${e.error}</li>`).join('')}</ul>` : '');
    show_toast(`${data.done} foto elaborate`, data.errors.length ? 'warning' : 'success');
  } catch (err) {
    show_toast('Errore: ' + err.message, 'danger');
  } finally {
    btnOrgExecute.disabled = false;
    btnOrgPreview.disabled = false;
  }
});

// ── Categories ────────────────────────────────────────────────────────────────
const btnNewCat   = document.getElementById('btn-new-category');
const modalCat    = document.getElementById('modal-category');
const overlay     = document.getElementById('overlay');
const catName     = document.getElementById('cat-name');
const catColor    = document.getElementById('cat-color');
const catDesc     = document.getElementById('cat-desc');
const btnCatSave  = document.getElementById('btn-cat-save');
const btnCatCancel= document.getElementById('btn-cat-cancel');
const catsList    = document.getElementById('categories-list');

btnNewCat.addEventListener('click', () => { open_modal(modalCat); });
[btnCatCancel].forEach(b => b.addEventListener('click', () => close_modal(modalCat)));
overlay.addEventListener('click', () => {
  close_modal(modalCat);
  close_modal(document.getElementById('modal-confirm'));
});

btnCatSave.addEventListener('click', async () => {
  const name = catName.value.trim();
  if (!name) { show_toast('Inserisci un nome', 'warning'); return; }
  try {
    await api.post('/api/categories', { name, color: catColor.value, description: catDesc.value });
    close_modal(modalCat);
    catName.value = ''; catDesc.value = '';
    await load_categories();
    render_categories_view();
    show_toast('Categoria creata', 'success');
  } catch (err) {
    show_toast('Errore: ' + err.message, 'danger');
  }
});

async function load_categories() {
  const data = await api.get('/api/categories');
  state.categories = data.categories;
  // Populate category selects
  const options = `<option value="">Tutte le categorie</option>` +
    state.categories.map(c => `<option value="${c.name}">${c.name}</option>`).join('');
  galCategory.innerHTML = options;
  orgCategory.innerHTML = `<option value="">Tutte</option>` +
    state.categories.map(c => `<option value="${c.name}">${c.name}</option>`).join('');
}

async function render_categories_view() {
  await load_categories();
  const stats = await api.get('/api/stats');
  const countMap = {};
  (stats.by_category || []).forEach(bc => { countMap[bc.category] = bc.count; });

  if (!state.categories.length) {
    catsList.innerHTML = `<div class="empty-state">
      <svg viewBox="0 0 24 24"><path d="M20.59 13.41l-7.17 7.17a2 2 0 01-2.83 0L2 12V2h10l8.59 8.59a2 2 0 010 2.82z"/><line x1="7" y1="7" x2="7.01" y2="7"/></svg>
      <p>Nessuna categoria</p>
      <small>Clicca "+ Nuova" per crearne una</small>
    </div>`;
    return;
  }

  catsList.innerHTML = state.categories.map(c =>
    `<div class="category-item">
      <div class="cat-dot" style="background:${c.color}"></div>
      <span class="cat-name">${c.name}</span>
      <span class="cat-count">${countMap[c.name] || 0} foto</span>
      ${c.description ? `<span class="cat-desc">— ${c.description}</span>` : ''}
      <button class="cat-del" onclick="delete_category(${c.id},'${c.name}')" title="Elimina">×</button>
    </div>`
  ).join('');
}

window.delete_category = async function (id, name) {
  const confirmed = await confirm_dialog('Elimina categoria', `Eliminare la categoria "${name}"? Le foto verranno rimesse in "uncategorized".`);
  if (!confirmed) return;
  try {
    await api.delete(`/api/categories/${id}`, {});
    show_toast('Categoria eliminata', 'success');
    await load_categories();
    render_categories_view();
  } catch (err) {
    show_toast('Errore: ' + err.message, 'danger');
  }
};

// Override delete to accept path
api.delete = async function (path, body) {
  const r = await fetch(path, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
};

// ── Stats ─────────────────────────────────────────────────────────────────────
async function render_stats() {
  try {
    const s = await api.get('/api/stats');
    const ai = await api.get('/api/ai/status').catch(() => ({ available: false }));

    const content = document.getElementById('stats-content');
    content.innerHTML = `
      <div class="stat-card">
        <h4>Foto totali</h4>
        <div class="stat-value">${s.total_photos.toLocaleString()}</div>
        <div class="stat-sub">${fmt_size(s.total_size)}</div>
      </div>
      <div class="stat-card">
        <h4>Gruppi duplicati</h4>
        <div class="stat-value" style="color:${s.duplicate_groups > 0 ? 'var(--warning)' : 'var(--success)'}">${s.duplicate_groups}</div>
        <div class="stat-sub">${s.duplicate_groups > 0 ? 'Vai a Duplicati →' : 'Nessun duplicato'}</div>
      </div>
      <div class="stat-card">
        <h4>Stato AI (Ollama)</h4>
        <div class="stat-value" style="font-size:18px;color:${ai.available ? 'var(--success)' : 'var(--text-3)'}">${ai.available ? '● Attivo' : '○ Non disponibile'}</div>
        <div class="stat-sub">${ai.available ? 'Modello: ' + ai.model : 'Avvia Ollama con llava per abilitare l\'AI'}</div>
      </div>
      <div class="stat-card" style="grid-column: span 1">
        <h4>Per anno</h4>
        <ul class="stat-list">
          ${(s.by_year || []).map(y => `<li><span>${y.year}</span><span>${y.count.toLocaleString()}</span></li>`).join('') || '<li><span>—</span></li>'}
        </ul>
      </div>
      <div class="stat-card">
        <h4>Per categoria</h4>
        <ul class="stat-list">
          ${(s.by_category || []).map(c => `<li><span>${c.category}</span><span>${c.count.toLocaleString()}</span></li>`).join('') || '<li><span>—</span></li>'}
        </ul>
      </div>
    `;
  } catch (err) {
    show_toast('Errore statistiche: ' + err.message, 'danger');
  }
}

// ── Confirm dialog ────────────────────────────────────────────────────────────
const modalConfirm  = document.getElementById('modal-confirm');
const confirmTitle  = document.getElementById('confirm-title');
const confirmMsg    = document.getElementById('confirm-message');
const btnConfirmOk  = document.getElementById('btn-confirm-ok');
const btnConfirmCancel = document.getElementById('btn-confirm-cancel');

let _resolve_confirm = null;

function confirm_dialog(title, message) {
  return new Promise((resolve) => {
    confirmTitle.textContent = title;
    confirmMsg.textContent   = message;
    _resolve_confirm = resolve;
    open_modal(modalConfirm);
  });
}

btnConfirmOk.addEventListener('click', () => {
  close_modal(modalConfirm);
  _resolve_confirm?.(true);
});
btnConfirmCancel.addEventListener('click', () => {
  close_modal(modalConfirm);
  _resolve_confirm?.(false);
});

function open_modal(modal) {
  modal.classList.remove('hidden');
  overlay.classList.remove('hidden');
}
function close_modal(modal) {
  modal.classList.add('hidden');
  overlay.classList.add('hidden');
}

// ── Android Organizer ─────────────────────────────────────────────────────────
const btnAutoCat       = document.getElementById('btn-auto-cat');
const autoCatProgress  = document.getElementById('auto-cat-progress');
const autoCatFill      = document.getElementById('auto-cat-fill');
const autoCatLabel     = document.getElementById('auto-cat-label');
const autoCatResult    = document.getElementById('auto-cat-result');

const adbOrgCategory   = document.getElementById('adb-org-category');
const adbOrgCount      = document.getElementById('adb-org-count');
const adbOrgDest       = document.getElementById('adb-org-dest');
const btnBrowseAdbOrg  = document.getElementById('btn-browse-adb-org');
const btnAdbOrgExec    = document.getElementById('btn-adb-org-execute');
const adbOrgProgress   = document.getElementById('adb-org-progress');
const adbOrgFill       = document.getElementById('adb-org-fill');
const adbOrgLabel      = document.getElementById('adb-org-label');
const adbOrgResult     = document.getElementById('adb-org-result');

// Load ADB category summary whenever the section is activated
async function load_adb_org_categories() {
  try {
    const data = await api.get('/api/adb/organize/categories');
    adbOrgCategory.innerHTML = '<option value="">— Seleziona —</option>'
      + data.categories.map(c =>
          `<option value="${c.category}">${c.category} (${c.count})</option>`
        ).join('');
    adbOrgCount.textContent = '';
  } catch (err) {
    show_toast('Errore categorie ADB: ' + err.message, 'danger');
  }
}

adbOrgCategory.addEventListener('change', () => {
  const opt = adbOrgCategory.selectedOptions[0];
  if (opt && opt.value) {
    const m = opt.text.match(/\((\d+)\)/);
    adbOrgCount.textContent = m ? `${m[1]} foto` : '';
  } else {
    adbOrgCount.textContent = '';
  }
  _adb_org_check_ready();
});

adbOrgDest.addEventListener('input', _adb_org_check_ready);

function _adb_org_check_ready() {
  btnAdbOrgExec.disabled = !(adbOrgCategory.value && adbOrgDest.value.trim());
}

btnBrowseAdbOrg.addEventListener('click', () =>
  open_adb_browser(adbOrgDest.value.trim() || '/sdcard', (p) => {
    adbOrgDest.value = p;
    _adb_org_check_ready();
  })
);

// ── Auto-categorize ──────────────────────────────────────────────────────────
btnAutoCat.addEventListener('click', async () => {
  btnAutoCat.disabled = true;
  autoCatProgress.classList.remove('hidden');
  autoCatResult.classList.add('hidden');
  autoCatFill.style.width = '0%';
  autoCatLabel.textContent = 'Avvio…';

  try {
    const resp = await fetch('/api/ai/auto-categorize', { method: 'POST' });
    if (!resp.ok) throw new Error(await resp.text());
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    let total = 0, updated = 0;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop();
      for (const line of lines) {
        if (!line.startsWith('data:')) continue;
        const ev = JSON.parse(line.slice(5).trim());
        if (ev.type === 'start') {
          total = ev.total;
          autoCatLabel.textContent = `0 / ${total}`;
        } else if (ev.type === 'progress') {
          const pct = total ? (ev.current / total * 100) : 0;
          autoCatFill.style.width = pct + '%';
          autoCatLabel.textContent = `${ev.current} / ${total}  —  ${ev.file}${ev.category ? '  →  ' + ev.category : ''}`;
          if (ev.category) updated = ev.current;
        } else if (ev.type === 'complete') {
          updated = ev.updated; total = ev.total;
          autoCatFill.style.width = '100%';
        }
      }
    }

    autoCatProgress.classList.add('hidden');
    autoCatResult.classList.remove('hidden');
    autoCatResult.className = 'aorg-result';
    if (total === 0) {
      autoCatResult.textContent = 'Nessuna foto non classificata trovata.';
    } else {
      autoCatResult.textContent = `✓ ${updated} foto categorizzate su ${total} analizzate.`;
    }
    await load_categories();
    await load_adb_org_categories();
  } catch (err) {
    autoCatProgress.classList.add('hidden');
    show_toast('Errore categorizzazione: ' + err.message, 'danger');
  } finally {
    btnAutoCat.disabled = false;
  }
});

// ── ADB Organize execute ─────────────────────────────────────────────────────
btnAdbOrgExec.addEventListener('click', async () => {
  const category = adbOrgCategory.value;
  const destination = adbOrgDest.value.trim();
  const operation = document.querySelector('input[name="adb-org-op"]:checked')?.value || 'copy';
  if (!category || !destination) return;

  btnAdbOrgExec.disabled = true;
  adbOrgProgress.classList.remove('hidden');
  adbOrgResult.classList.add('hidden');
  adbOrgFill.style.width = '0%';
  adbOrgLabel.textContent = 'Avvio…';

  try {
    const resp = await fetch('/api/adb/organize/execute', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ category, destination, operation }),
    });
    if (!resp.ok) throw new Error(await resp.text());
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    let total = 0, moved = 0, errors = 0;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop();
      for (const line of lines) {
        if (!line.startsWith('data:')) continue;
        const ev = JSON.parse(line.slice(5).trim());
        if (ev.type === 'start') {
          total = ev.total;
          adbOrgLabel.textContent = `0 / ${total}`;
        } else if (ev.type === 'progress') {
          const pct = total ? (ev.current / total * 100) : 0;
          adbOrgFill.style.width = pct + '%';
          adbOrgLabel.textContent = `${ev.current} / ${total}  —  ${ev.file}`;
          if (ev.ok) moved++; else errors++;
        } else if (ev.type === 'complete') {
          moved = ev.moved; errors = ev.errors;
          adbOrgFill.style.width = '100%';
        }
      }
    }

    adbOrgProgress.classList.add('hidden');
    adbOrgResult.classList.remove('hidden');
    const verb = operation === 'move' ? 'spostate' : 'copiate';
    adbOrgResult.className = errors > 0 ? 'aorg-result danger' : 'aorg-result';
    adbOrgResult.textContent = `✓ ${moved} foto ${verb}${errors > 0 ? `, ${errors} errori` : ''}.`;
    if (operation === 'move') await load_adb_org_categories();
  } catch (err) {
    adbOrgProgress.classList.add('hidden');
    show_toast('Errore: ' + err.message, 'danger');
  } finally {
    btnAdbOrgExec.disabled = !(adbOrgCategory.value && adbOrgDest.value.trim());
  }
});

// ── Search & Organize ─────────────────────────────────────────────────────────
const searchQuery       = document.getElementById('search-query');
const searchUseAi       = document.getElementById('search-use-ai');
const btnSearchPhotos   = document.getElementById('btn-search-photos');
const btnSearchStop     = document.getElementById('btn-search-stop');
const searchProgress    = document.getElementById('search-progress');
const searchFill        = document.getElementById('search-fill');
const searchLabel       = document.getElementById('search-label');
const searchToolbar     = document.getElementById('search-toolbar');
const searchFoundCount  = document.getElementById('search-found-count');
const searchSelCount    = document.getElementById('search-sel-count');
const searchResults     = document.getElementById('search-results');
const searchCatInput    = document.getElementById('search-cat-input');
const searchCatDatalist = document.getElementById('search-cat-datalist');
const btnSearchAssign   = document.getElementById('btn-search-assign');
const btnSearchSelAll   = document.getElementById('btn-search-sel-all');
const btnSearchSelNone  = document.getElementById('btn-search-sel-none');
const btnSearchDelete   = document.getElementById('btn-search-delete');
const searchMoveDest    = document.getElementById('search-move-dest');
const btnSearchBrowseMove = document.getElementById('btn-search-browse-move');
const btnSearchMove     = document.getElementById('btn-search-move');
const btnSrwOpen        = document.getElementById('btn-srw-open');
const modalSearchReview = document.getElementById('modal-search-review');
const srwFill           = document.getElementById('srw-fill');
const srwCounter        = document.getElementById('srw-counter');
const srwImg            = document.getElementById('srw-img');
const srwInfo           = document.getElementById('srw-info');
const srwDest           = document.getElementById('srw-dest');
const btnSrwBrowse      = document.getElementById('btn-srw-browse');
const btnSrwDelete      = document.getElementById('btn-srw-delete');
const btnSrwMove        = document.getElementById('btn-srw-move');
const btnSrwSkip        = document.getElementById('btn-srw-skip');
const btnSrwStop        = document.getElementById('btn-srw-stop');

let _searchPhotos = [];   // all matched photos so far
let _searchSel    = new Set();
let _searchReader = null; // current stream reader (to cancel)

function _search_update_ui() {
  searchFoundCount.textContent = `${_searchPhotos.length} foto trovate`;
  const n = _searchSel.size;
  searchSelCount.textContent = n ? `${n} selezionate` : '';
  searchSelCount.style.display = n ? '' : 'none';
  btnSearchAssign.disabled = n === 0 || !searchCatInput.value.trim();
  btnSearchDelete.disabled = n === 0;
  btnSearchMove.disabled = n === 0 || !searchMoveDest.value.trim();
  btnSrwOpen.disabled = _searchPhotos.length === 0;
  btnSrwOpen.textContent = n > 0
    ? `Rivedi ${n} selezionate →`
    : `Rivedi ${_searchPhotos.length} foto →`;
  if (_searchPhotos.length > 0) searchToolbar.classList.remove('hidden');
}

function _search_add_card(photo) {
  const card = document.createElement('div');
  card.className = 'photo-card';
  card.dataset.id = photo.id;
  card.innerHTML =
    `<img src="/api/photos/${photo.id}/thumbnail" loading="lazy" alt="" />` +
    `<div class="photo-card-name">${photo.file_name}</div>`;
  card.addEventListener('click', () => {
    if (_searchSel.has(photo.id)) {
      _searchSel.delete(photo.id);
      card.classList.remove('selected');
    } else {
      _searchSel.add(photo.id);
      card.classList.add('selected');
    }
    _search_update_ui();
  });
  card.addEventListener('dblclick', e => {
    e.preventDefault();
    const idx = _searchPhotos.findIndex(p => p.id === photo.id);
    if (idx >= 0) {
      state.lbPhotos = _searchPhotos;
      state.lbIndex  = idx;
      show_lb_photo();
      lightbox.classList.remove('hidden');
    }
  });
  searchResults.appendChild(card);
}

searchQuery.addEventListener('keydown', e => { if (e.key === 'Enter') btnSearchPhotos.click(); });
searchCatInput.addEventListener('input', () => {
  btnSearchAssign.disabled = _searchSel.size === 0 || !searchCatInput.value.trim();
});
searchMoveDest.addEventListener('input', () => {
  btnSearchMove.disabled = _searchSel.size === 0 || !searchMoveDest.value.trim();
});

btnSearchSelAll.addEventListener('click', () => {
  _searchPhotos.forEach(p => _searchSel.add(p.id));
  document.querySelectorAll('#search-results .photo-card').forEach(c => c.classList.add('selected'));
  _search_update_ui();
});

btnSearchSelNone.addEventListener('click', () => {
  _searchSel.clear();
  document.querySelectorAll('#search-results .photo-card').forEach(c => c.classList.remove('selected'));
  _search_update_ui();
});

btnSearchAssign.addEventListener('click', async () => {
  const category = searchCatInput.value.trim();
  if (!category || _searchSel.size === 0) return;
  btnSearchAssign.disabled = true;
  try {
    const data = await api.post('/api/photos/bulk-categorize', {
      ids: [..._searchSel],
      category,
    });
    show_toast(`✓ ${data.updated} foto assegnate a "${category}"`, 'success');
    await load_categories();
    // Update datalist with new category
    searchCatDatalist.innerHTML = state.categories.map(c => `<option value="${c.name}" />`).join('');
    // Visual feedback: remove selected state
    _searchSel.clear();
    document.querySelectorAll('#search-results .photo-card').forEach(c => c.classList.remove('selected'));
    _search_update_ui();
  } catch (err) {
    show_toast('Errore: ' + err.message, 'danger');
    btnSearchAssign.disabled = false;
  }
});

btnSearchDelete.addEventListener('click', async () => {
  const ids = [..._searchSel];
  if (ids.length === 0) return;
  if (!confirm(`Eliminare ${ids.length} foto dal disco? L'operazione non è reversibile.`)) return;
  btnSearchDelete.disabled = true;
  try {
    const data = await api.delete('/api/photos', { ids, delete_from_disk: true });
    const deleted = new Set(ids);
    _searchPhotos = _searchPhotos.filter(p => !deleted.has(p.id));
    _searchSel.clear();
    document.querySelectorAll('#search-results .photo-card').forEach(card => {
      if (deleted.has(card.dataset.id)) card.remove();
    });
    show_toast(`✓ ${data.deleted_db} foto eliminate`, 'success');
    _search_update_ui();
  } catch (err) {
    show_toast('Errore eliminazione: ' + err.message, 'danger');
  } finally {
    btnSearchDelete.disabled = _searchSel.size === 0;
  }
});

btnSearchBrowseMove.addEventListener('click', async () => {
  try {
    const data = await api.get('/api/pick-folder');
    if (data.folder) {
      searchMoveDest.value = data.folder;
      btnSearchMove.disabled = _searchSel.size === 0;
    }
  } catch (err) {
    show_toast('Errore: ' + err.message, 'danger');
  }
});

btnSearchMove.addEventListener('click', async () => {
  const ids = [..._searchSel];
  const folder = searchMoveDest.value.trim();
  if (ids.length === 0 || !folder) return;
  const op = document.querySelector('input[name="search-move-op"]:checked').value;
  btnSearchMove.disabled = true;
  try {
    const data = await api.post('/api/photos/bulk-move', { ids, target_folder: folder, operation: op });
    const verb = op === 'move' ? 'spostate' : 'copiate';
    let msg = `✓ ${data.done}/${data.total} foto ${verb} in "${folder}"`;
    if (data.errors && data.errors.length > 0) msg += ` (${data.errors.length} errori)`;
    show_toast(msg, data.errors.length ? 'warning' : 'success');
    if (op === 'move') {
      _searchSel.clear();
      document.querySelectorAll('#search-results .photo-card').forEach(c => c.classList.remove('selected'));
      _search_update_ui();
    }
  } catch (err) {
    show_toast('Errore: ' + err.message, 'danger');
  } finally {
    btnSearchMove.disabled = _searchSel.size === 0 || !searchMoveDest.value.trim();
  }
});

// ── Search review wizard ──────────────────────────────────────────────────────
const _srw = { photos: [], index: 0, deleted: 0, moved: 0, skipped: 0, running: false };

function _srw_open() {
  const photos = _searchSel.size > 0
    ? _searchPhotos.filter(p => _searchSel.has(p.id))
    : [..._searchPhotos];
  if (!photos.length) { show_toast('Nessuna foto da rivedere', 'warning'); return; }
  Object.assign(_srw, { photos, index: 0, deleted: 0, moved: 0, skipped: 0, running: true });
  overlay.classList.remove('hidden');
  modalSearchReview.classList.remove('hidden');
  _srw_show();
}

function _srw_show() {
  if (!_srw.running) return;
  if (_srw.index >= _srw.photos.length) { _srw_close(true); return; }
  const p = _srw.photos[_srw.index];
  const pct = (_srw.index / _srw.photos.length) * 100;
  srwFill.style.width = pct + '%';
  srwCounter.textContent = `${_srw.index + 1} / ${_srw.photos.length}`;
  srwImg.src = `/api/photos/${p.id}/thumbnail`;
  srwImg.alt = p.file_name || '';
  srwInfo.innerHTML =
    `<span class="srw-fname">${p.file_name}</span>` +
    `<div class="srw-meta">${[
      p.file_size ? fmt_size(p.file_size) : '',
      p.taken_at  ? fmt_date(p.taken_at)  : '',
      p.category  ? '\uD83D\uDCC1 ' + p.category : '',
    ].filter(Boolean).map(s => `<span>${s}</span>`).join('')}</div>` +
    `<div class="srw-path" title="${p.file_path || ''}">${p.file_path || ''}</div>`;
  _srw_sync_move_btn();
}

function _srw_sync_move_btn() {
  const op = document.querySelector('input[name="srw-op"]:checked')?.value || 'copy';
  btnSrwMove.disabled = !srwDest.value.trim();
  btnSrwMove.textContent = op === 'move' ? '\uD83D\uDCC2 Sposta' : '\uD83D\uDCC2 Copia';
}

function _srw_close(withSummary = false) {
  _srw.running = false;
  modalSearchReview.classList.add('hidden');
  overlay.classList.add('hidden');
  if (withSummary) {
    const parts = [];
    if (_srw.deleted > 0) parts.push(`${_srw.deleted} eliminate`);
    if (_srw.moved   > 0) parts.push(`${_srw.moved} spostate/copiate`);
    if (_srw.skipped > 0) parts.push(`${_srw.skipped} saltate`);
    show_toast(parts.length ? '✓ ' + parts.join(', ') : 'Revisione completata', 'success');
  }
}

srwDest.addEventListener('input', _srw_sync_move_btn);
document.querySelectorAll('input[name="srw-op"]').forEach(r =>
  r.addEventListener('change', _srw_sync_move_btn));

btnSrwBrowse.addEventListener('click', async () => {
  try {
    const data = await api.get('/api/pick-folder');
    if (data.folder) { srwDest.value = data.folder; _srw_sync_move_btn(); }
  } catch (err) { show_toast('Errore: ' + err.message, 'danger'); }
});

btnSrwDelete.addEventListener('click', async () => {
  if (!_srw.running) return;
  const p = _srw.photos[_srw.index];
  btnSrwDelete.disabled = true;
  btnSrwMove.disabled   = true;
  btnSrwSkip.disabled   = true;
  try {
    await api.delete('/api/photos', { ids: [p.id], delete_from_disk: true });
    _srw.deleted++;
    _searchPhotos = _searchPhotos.filter(ph => ph.id !== p.id);
    _searchSel.delete(p.id);
    document.querySelector(`#search-results .photo-card[data-id="${p.id}"]`)?.remove();
    _search_update_ui();
  } catch (err) {
    show_toast('Errore eliminazione: ' + err.message, 'danger');
  } finally {
    btnSrwDelete.disabled = false;
    btnSrwSkip.disabled   = false;
    _srw_sync_move_btn();
    _srw.index++;
    _srw_show();
  }
});

btnSrwMove.addEventListener('click', async () => {
  if (!_srw.running) return;
  const p = _srw.photos[_srw.index];
  const folder = srwDest.value.trim();
  if (!folder) return;
  const op = document.querySelector('input[name="srw-op"]:checked').value;
  btnSrwDelete.disabled = true;
  btnSrwMove.disabled   = true;
  btnSrwSkip.disabled   = true;
  try {
    const data = await api.post('/api/photos/bulk-move', {
      ids: [p.id], target_folder: folder, operation: op,
    });
    if (data.errors && data.errors.length > 0) {
      show_toast(data.errors[0], 'danger');
    } else {
      _srw.moved++;
    }
  } catch (err) {
    show_toast('Errore: ' + err.message, 'danger');
  } finally {
    btnSrwDelete.disabled = false;
    btnSrwSkip.disabled   = false;
    _srw_sync_move_btn();
    _srw.index++;
    _srw_show();
  }
});

btnSrwSkip.addEventListener('click', () => {
  if (!_srw.running) return;
  _srw.skipped++;
  _srw.index++;
  _srw_show();
});

btnSrwStop.addEventListener('click', () => _srw_close(true));
btnSrwOpen.addEventListener('click', _srw_open);

btnSearchStop.addEventListener('click', () => {
  if (_searchReader) {
    _searchReader.cancel();
    _searchReader = null;
  }
  btnSearchStop.classList.add('hidden');
  btnSearchPhotos.disabled = false;
  searchLabel.textContent = `Interrotto — ${_searchPhotos.length} foto trovate`;
});

btnSearchPhotos.addEventListener('click', async () => {
  const query = searchQuery.value.trim();
  if (!query) { show_toast('Inserisci una query di ricerca', 'warning'); return; }

  // Reset state
  _searchPhotos = [];
  _searchSel.clear();
  searchResults.innerHTML = '';
  searchToolbar.classList.add('hidden');
  searchProgress.classList.remove('hidden');
  searchFill.style.width = '0%';
  searchLabel.textContent = 'Avvio ricerca…';
  btnSearchPhotos.disabled = true;
  btnSearchStop.classList.remove('hidden');

  // Populate datalist from current categories
  searchCatDatalist.innerHTML = state.categories.map(c => `<option value="${c.name}" />`).join('');

  try {
    const resp = await fetch('/api/search/photos', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, use_ai: searchUseAi.checked }),
    });
    if (!resp.ok) throw new Error(await resp.text());

    _searchReader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    let total = 0;

    while (true) {
      const { done, value } = await _searchReader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop();
      for (const line of lines) {
        if (!line.startsWith('data:')) continue;
        const ev = JSON.parse(line.slice(5).trim());
        if (ev.type === 'start') {
          total = ev.total;
          searchLabel.textContent = `Analisi 0 / ${total}…`;
        } else if (ev.type === 'progress') {
          const pct = total ? (ev.current / total * 100) : 0;
          searchFill.style.width = pct + '%';
          searchLabel.textContent = `Analisi ${ev.current} / ${total} — trovate: ${ev.found}`;
        } else if (ev.type === 'match') {
          _searchPhotos.push(ev.photo);
          _search_add_card(ev.photo);
          _search_update_ui();
        } else if (ev.type === 'complete') {
          searchFill.style.width = '100%';
          searchLabel.textContent = _searchPhotos.length === 0
            ? 'Nessuna foto trovata'
            : `✓ ${_searchPhotos.length} foto trovate`;
        }
      }
    }
  } catch (err) {
    if (err.name !== 'AbortError') {
      show_toast('Errore ricerca: ' + err.message, 'danger');
      searchLabel.textContent = 'Errore: ' + err.message;
    }
  } finally {
    _searchReader = null;
    btnSearchPhotos.disabled = false;
    btnSearchStop.classList.add('hidden');
    if (_searchPhotos.length === 0) {
      searchProgress.classList.add('hidden');
    }
  }
});

// ── Bootstrap ─────────────────────────────────────────────────────────────────
(async function init() {
  await load_categories();
  await refresh_gallery();
  await render_stats();

  // Check AI availability quietly
  try {
    const s = await api.get('/api/ai/status');
    state.aiAvailable = s.available;
    if (s.available) useAiCheck.disabled = false;
  } catch (_) {}
})();
