(() => {
  'use strict';

  const state = {
    directories: [],
    config: {
      movies_dirs: [],
      watching: false,
      dir_exists: false,
    },
    editingIndex: null,
    busy: false,
    sse: null,
  };

  const dom = {};

  document.addEventListener('DOMContentLoaded', init);

  function init() {
    dom.watchPill = document.getElementById('watchPill');
    dom.watchLabel = document.getElementById('watchLabel');
    dom.rescanAllBtn = document.getElementById('rescanAllBtn');
    dom.foldersSummaryPill = document.getElementById('foldersSummaryPill');
    dom.addFolderForm = document.getElementById('addFolderForm');
    dom.newFolderInput = document.getElementById('newFolderInput');
    dom.browseNewFolderBtn = document.getElementById('browseNewFolderBtn');
    dom.addFolderSubmitBtn = document.getElementById('addFolderSubmitBtn');
    dom.foldersList = document.getElementById('foldersList');
    dom.toastContainer = document.getElementById('toastContainer');

    bindEvents();
    fetchDirectories();
    connectSSE();
    window.addEventListener('pagehide', () => {
      if (state.sse) {
        state.sse.close();
        state.sse = null;
      }
    });
  }

  function bindEvents() {
    dom.addFolderForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const candidate = dom.newFolderInput.value.trim();
      if (!candidate) return;
      const currentPaths = state.directories.map((d) => d.path);
      if (currentPaths.some((p) => normalizeCompare(p) === normalizeCompare(candidate))) {
        showToast('That folder is already in your list.', 'info');
        return;
      }
      const ok = await saveDirectories([...currentPaths, candidate], `Added folder: ${candidate}`);
      if (ok) {
        dom.newFolderInput.value = '';
      }
    });

    dom.browseNewFolderBtn.addEventListener('click', async () => {
      const selected = await browseNativeFolder(dom.browseNewFolderBtn);
      if (selected) {
        dom.newFolderInput.value = selected;
        dom.newFolderInput.focus();
      }
    });

    dom.rescanAllBtn.addEventListener('click', async () => {
      if (dom.rescanAllBtn.disabled) return;
      dom.rescanAllBtn.disabled = true;
      dom.rescanAllBtn.classList.add('loading');
      try {
        const res = await fetch('/api/rescan', { method: 'POST' });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
        showToast(`Rescan complete — ${data.movies_count} total movies`, 'success');
        await fetchDirectories();
      } catch (err) {
        showToast(`Rescan failed: ${err.message}`, 'error');
      } finally {
        dom.rescanAllBtn.disabled = false;
        dom.rescanAllBtn.classList.remove('loading');
      }
    });
  }

  async function fetchDirectories() {
    try {
      const res = await fetch('/api/directories');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.directories = Array.isArray(data.directories) ? data.directories : [];
      if (data.config) state.config = data.config;
      render();
    } catch (err) {
      showToast(`Failed to load folders: ${err.message}`, 'error');
    }
  }

  async function saveDirectories(paths, successMessage) {
    if (state.busy) return false;
    state.busy = true;
    dom.addFolderSubmitBtn.disabled = true;
    try {
      const res = await fetch('/api/directories', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ directories: paths }),
      });
      const data = await res.json();
      if (!res.ok || data.error) {
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      state.directories = Array.isArray(data.directories) ? data.directories : [];
      if (data.config) state.config = data.config;
      state.editingIndex = null;
      render();
      if (successMessage) showToast(successMessage, 'success');
      return true;
    } catch (err) {
      showToast(`Could not update folders: ${err.message}`, 'error');
      return false;
    } finally {
      state.busy = false;
      dom.addFolderSubmitBtn.disabled = false;
    }
  }

  async function browseNativeFolder(triggerBtn) {
    if (triggerBtn) triggerBtn.disabled = true;
    try {
      const res = await fetch('/api/browse-folder', { method: 'POST' });
      const data = await res.json();
      if (!res.ok || data.error) {
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      return data.path || '';
    } catch (err) {
      showToast(`Folder picker unavailable: ${err.message}. You can paste the path directly.`, 'error');
      return '';
    } finally {
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  function connectSSE() {
    if (state.sse) state.sse.close();
    const es = new EventSource('/api/events');
    state.sse = es;

    es.addEventListener('connected', (event) => {
      try {
        const cfg = JSON.parse(event.data);
        state.config = cfg;
        if (Array.isArray(cfg.dir_statuses)) {
          state.directories = cfg.dir_statuses;
          if (state.editingIndex === null) render();
          else renderStatusBar();
        }
      } catch (_) {
        // ignore
      }
    });

    es.addEventListener('library_sync', (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.config) {
          state.config = payload.config;
          if (Array.isArray(payload.config.dir_statuses)) {
            state.directories = payload.config.dir_statuses;
            if (state.editingIndex === null) render();
            else renderStatusBar();
          }
        }
      } catch (_) {
        // ignore
      }
    });

    es.onerror = () => {
      dom.watchPill.classList.remove('active');
      dom.watchPill.classList.add('warning');
      dom.watchLabel.textContent = 'Reconnecting…';
    };
  }

  function renderStatusBar() {
    const total = state.directories.length;
    const totalMovies = state.directories.reduce((acc, d) => acc + (Number(d.movie_count) || 0), 0);
    dom.foldersSummaryPill.textContent = `${total} folder${total === 1 ? '' : 's'} · ${totalMovies} movie${totalMovies === 1 ? '' : 's'}`;

    dom.watchPill.classList.remove('active', 'warning');
    if (state.config.watching) {
      dom.watchPill.classList.add('active');
      dom.watchLabel.textContent = `Watching · ${total} folder${total === 1 ? '' : 's'}`;
    } else if (total === 0) {
      dom.watchPill.classList.add('warning');
      dom.watchLabel.textContent = 'No Folders';
    } else {
      dom.watchPill.classList.add('warning');
      dom.watchLabel.textContent = 'Watcher Paused';
    }
  }

  function render() {
    renderStatusBar();
    dom.foldersList.innerHTML = '';

    if (state.directories.length === 0) {
      dom.foldersList.innerHTML = `
        <div class="folders-empty">
          <p>No movie folders configured yet. Add one above to scan your hard drive.</p>
        </div>
      `;
      return;
    }

    state.directories.forEach((dir, index) => {
      const item = document.createElement('div');
      item.className = 'folder-item';

      if (state.editingIndex === index) {
        item.innerHTML = `
          <form class="folder-edit-form" data-index="${index}">
            <input type="text" class="text-input folder-edit-input" value="${escapeHtml(dir.path)}" required>
            <button type="button" class="btn btn-secondary btn-sm folder-edit-browse">Browse…</button>
            <button type="submit" class="btn btn-primary btn-sm">Save</button>
            <button type="button" class="btn btn-ghost btn-sm folder-edit-cancel">Cancel</button>
          </form>
        `;

        const form = item.querySelector('.folder-edit-form');
        const input = item.querySelector('.folder-edit-input');
        const browseBtn = item.querySelector('.folder-edit-browse');
        const cancelBtn = item.querySelector('.folder-edit-cancel');

        browseBtn.addEventListener('click', async () => {
          const picked = await browseNativeFolder(browseBtn);
          if (picked) {
            input.value = picked;
            input.focus();
          }
        });

        cancelBtn.addEventListener('click', () => {
          state.editingIndex = null;
          render();
        });

        form.addEventListener('submit', async (e) => {
          e.preventDefault();
          const updatedPath = input.value.trim();
          if (!updatedPath) return;
          const next = state.directories.map((d, i) => (i === index ? updatedPath : d.path));
          await saveDirectories(next, `Updated folder path to: ${updatedPath}`);
        });

        dom.foldersList.appendChild(item);
        requestAnimationFrame(() => input.focus());
        return;
      }

      const statusBadge = dir.watching
        ? '<span class="folder-badge badge-ok">Watching</span>'
        : dir.exists
          ? '<span class="folder-badge badge-ok">Available</span>'
          : '<span class="folder-badge badge-warn">Not Found</span>';

      const count = Number(dir.movie_count || 0);
      item.innerHTML = `
        <div class="folder-item-info">
          <div class="folder-path-row">
            <svg class="folder-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
              <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>
            </svg>
            <span class="folder-path-text">${escapeHtml(dir.path)}</span>
          </div>
          <div class="folder-meta-row">
            ${statusBadge}
            <span class="folder-badge badge-count">${count} movie${count === 1 ? '' : 's'}</span>
            ${
              dir.resolved_path && dir.resolved_path !== dir.path
                ? `<span class="folder-resolved-note">Resolved: ${escapeHtml(dir.resolved_path)}</span>`
                : ''
            }
          </div>
        </div>
        <div class="folder-item-actions">
          <button type="button" class="btn btn-secondary btn-sm folder-edit-btn">Edit</button>
          <button type="button" class="btn btn-danger-ghost btn-sm folder-remove-btn">Remove</button>
        </div>
      `;

      item.querySelector('.folder-edit-btn').addEventListener('click', () => {
        state.editingIndex = index;
        render();
      });

      item.querySelector('.folder-remove-btn').addEventListener('click', async () => {
        const next = state.directories.filter((_, i) => i !== index).map((d) => d.path);
        await saveDirectories(next, `Removed folder: ${dir.path}`);
      });

      dom.foldersList.appendChild(item);
    });
  }

  function showToast(message, variant = 'info') {
    const toast = document.createElement('div');
    toast.className = `toast toast-${variant}`;
    toast.textContent = message;
    dom.toastContainer.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(8px)';
      toast.style.transition = 'opacity 180ms ease, transform 180ms ease';
      setTimeout(() => toast.remove(), 200);
    }, 3600);
  }

  function normalizeCompare(p) {
    return String(p || '').trim().replace(/[/\\]+$/, '').toLowerCase();
  }

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }
})();
