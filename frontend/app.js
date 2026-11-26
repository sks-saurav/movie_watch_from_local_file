(() => {
  'use strict';

  const FALLBACK_GRADIENTS = [
    'linear-gradient(145deg, #2b1024 0%, #591224 55%, #16161c 100%)',
    'linear-gradient(145deg, #0f2027 0%, #203a43 55%, #121820 100%)',
    'linear-gradient(145deg, #1e1b38 0%, #372554 55%, #13131b 100%)',
    'linear-gradient(145deg, #1a2a1d 0%, #274a34 55%, #121714 100%)',
    'linear-gradient(145deg, #331e12 0%, #61321c 55%, #171311 100%)',
    'linear-gradient(145deg, #1b2838 0%, #2a475e 55%, #10161e 100%)',
  ];

  const state = {
    movies: [],
    moviesById: new Map(),
    config: {
      movies_dir: '',
      dir_exists: true,
      vlc_found: true,
      has_tmdb_key: false,
      watching: false,
    },
    viewMode: 'browse', // 'browse' | 'grid'
    sortBy: 'recent', // 'recent' | 'title' | 'year' | 'rating'
    searchQuery: '',
    activeGenre: 'All',
    heroIndex: 0,
    heroMovieId: null,
    activeModalMovieId: null,
    pendingDeleteMovieId: null,
    deleteInProgress: false,
    recentlyDeletedIds: new Set(),
    rematchOpen: false,
    scanning: false,
    pendingMetadata: 0,
    sse: null,
  };

  const dom = {};
  let clickTimer = null;

  document.addEventListener('DOMContentLoaded', init);

  function cacheDom() {
    dom.navbar = document.getElementById('navbar');
    dom.brandHome = document.getElementById('brandHome');
    dom.watchPill = document.getElementById('watchPill');
    dom.watchDot = document.getElementById('watchDot');
    dom.watchLabel = document.getElementById('watchLabel');
    dom.syncPill = document.getElementById('syncPill');
    dom.syncLabel = document.getElementById('syncLabel');
    dom.searchInput = document.getElementById('searchInput');
    dom.clearSearchBtn = document.getElementById('clearSearchBtn');
    dom.viewBrowseBtn = document.getElementById('viewBrowseBtn');
    dom.viewGridBtn = document.getElementById('viewGridBtn');
    dom.sortSelect = document.getElementById('sortSelect');
    dom.rescanBtn = document.getElementById('rescanBtn');
    dom.settingsBtn = document.getElementById('settingsBtn');
    dom.warningBanner = document.getElementById('warningBanner');
    dom.heroSection = document.getElementById('heroSection');
    dom.genreFilterBar = document.getElementById('genreFilterBar');
    dom.searchHeader = document.getElementById('searchHeader');
    dom.libraryContainer = document.getElementById('libraryContainer');
    dom.emptyState = document.getElementById('emptyState');
    dom.movieModal = document.getElementById('movieModal');
    dom.movieModalBody = document.getElementById('movieModalBody');
    dom.closeMovieModal = document.getElementById('closeMovieModal');
    dom.settingsModal = document.getElementById('settingsModal');
    dom.closeSettingsModal = document.getElementById('closeSettingsModal');
    dom.cancelSettingsBtn = document.getElementById('cancelSettingsBtn');
    dom.settingsForm = document.getElementById('settingsForm');
    dom.settingsMoviesDir = document.getElementById('settingsMoviesDir');
    dom.settingsDirStatus = document.getElementById('settingsDirStatus');
    dom.settingsWatchStatus = document.getElementById('settingsWatchStatus');
    dom.settingsVlcStatus = document.getElementById('settingsVlcStatus');
    dom.tmdbKeyInput = document.getElementById('tmdbKeyInput');
    dom.toggleTmdbKeyBtn = document.getElementById('toggleTmdbKeyBtn');
    dom.tmdbKeyHint = document.getElementById('tmdbKeyHint');
    dom.saveSettingsBtn = document.getElementById('saveSettingsBtn');
    dom.deleteConfirmModal = document.getElementById('deleteConfirmModal');
    dom.closeDeleteModal = document.getElementById('closeDeleteModal');
    dom.deleteModalMessage = document.getElementById('deleteModalMessage');
    dom.deleteModalFile = document.getElementById('deleteModalFile');
    dom.cancelDeleteBtn = document.getElementById('cancelDeleteBtn');
    dom.confirmDeleteBtn = document.getElementById('confirmDeleteBtn');
    dom.toastContainer = document.getElementById('toastContainer');
  }

  function init() {
    cacheDom();
    bindEvents();
    fetchLibrary();
    connectSSE();
    window.addEventListener('pagehide', () => {
      if (state.sse) {
        state.sse.close();
        state.sse = null;
      }
    });
  }

  function bindEvents() {
    window.addEventListener('scroll', () => {
      dom.navbar.classList.toggle('scrolled', window.scrollY > 12);
    }, { passive: true });

    dom.brandHome.addEventListener('click', (e) => {
      e.preventDefault();
      state.viewMode = 'browse';
      state.activeGenre = 'All';
      state.searchQuery = '';
      dom.searchInput.value = '';
      syncControlsUI();
      render();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });

    dom.searchInput.addEventListener('input', () => {
      state.searchQuery = dom.searchInput.value;
      dom.clearSearchBtn.classList.toggle('hidden', state.searchQuery.length === 0);
      render();
    });

    dom.clearSearchBtn.addEventListener('click', () => {
      state.searchQuery = '';
      dom.searchInput.value = '';
      dom.clearSearchBtn.classList.add('hidden');
      dom.searchInput.focus();
      render();
    });

    dom.viewBrowseBtn.addEventListener('click', () => setViewMode('browse'));
    dom.viewGridBtn.addEventListener('click', () => setViewMode('grid'));

    dom.sortSelect.addEventListener('change', () => {
      state.sortBy = dom.sortSelect.value;
      render();
    });

    dom.rescanBtn.addEventListener('click', triggerRescan);
    dom.settingsBtn.addEventListener('click', openSettingsModal);
    dom.closeSettingsModal.addEventListener('click', closeSettingsModal);
    dom.cancelSettingsBtn.addEventListener('click', closeSettingsModal);
    dom.closeMovieModal.addEventListener('click', closeMovieModal);
    dom.closeDeleteModal.addEventListener('click', closeDeleteModal);
    dom.cancelDeleteBtn.addEventListener('click', closeDeleteModal);
    dom.confirmDeleteBtn.addEventListener('click', executeDeleteMovie);

    dom.movieModal.addEventListener('click', (e) => {
      if (e.target === dom.movieModal) closeMovieModal();
    });
    dom.settingsModal.addEventListener('click', (e) => {
      if (e.target === dom.settingsModal) closeSettingsModal();
    });
    dom.deleteConfirmModal.addEventListener('click', (e) => {
      if (e.target === dom.deleteConfirmModal) closeDeleteModal();
    });

    dom.toggleTmdbKeyBtn.addEventListener('click', () => {
      const isPassword = dom.tmdbKeyInput.type === 'password';
      dom.tmdbKeyInput.type = isPassword ? 'text' : 'password';
      dom.toggleTmdbKeyBtn.textContent = isPassword ? 'Hide' : 'Show';
    });

    dom.settingsForm.addEventListener('submit', handleSaveSettings);

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        if (!dom.deleteConfirmModal.classList.contains('hidden')) {
          closeDeleteModal();
          return;
        }
        if (!dom.movieModal.classList.contains('hidden')) {
          closeMovieModal();
          return;
        }
        if (!dom.settingsModal.classList.contains('hidden')) {
          closeSettingsModal();
          return;
        }
      }
      if (e.key === '/' && document.activeElement !== dom.searchInput) {
        const tag = (document.activeElement && document.activeElement.tagName) || '';
        if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') {
          e.preventDefault();
          dom.searchInput.focus();
        }
      }
    });
  }

  function setViewMode(mode) {
    state.viewMode = mode;
    syncControlsUI();
    render();
  }

  function syncControlsUI() {
    dom.viewBrowseBtn.classList.toggle('active', state.viewMode === 'browse');
    dom.viewGridBtn.classList.toggle('active', state.viewMode === 'grid');
    dom.clearSearchBtn.classList.toggle('hidden', state.searchQuery.length === 0);
  }

  // ---- API Calls ----

  async function fetchLibrary() {
    try {
      const res = await fetch('/api/movies');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setMovies(Array.isArray(data.movies) ? data.movies : []);
      if (data.config) updateConfig(data.config);
      render();
    } catch (err) {
      showToast(`Failed to load library: ${err.message}`, 'error');
    }
  }

  async function triggerRescan() {
    if (dom.rescanBtn.disabled) return;
    dom.rescanBtn.disabled = true;
    dom.rescanBtn.classList.add('loading');
    try {
      const res = await fetch('/api/rescan', { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      const summary = [];
      if (data.added_count) summary.push(`${data.added_count} added`);
      if (data.removed_count) summary.push(`${data.removed_count} removed`);
      if (data.updated_count) summary.push(`${data.updated_count} updated`);
      const msg = summary.length
        ? `Scan complete (${summary.join(', ')})`
        : `Scan complete — ${data.movies_count} movie${data.movies_count === 1 ? '' : 's'} in library`;
      showToast(msg, 'success');
      await fetchLibrary();
    } catch (err) {
      showToast(`Rescan failed: ${err.message}`, 'error');
    } finally {
      dom.rescanBtn.disabled = false;
      dom.rescanBtn.classList.remove('loading');
    }
  }

  async function playMovieInVLC(movie) {
    if (!movie) return;
    const title = getMovieTitle(movie);
    try {
      const res = await fetch(`/api/movies/${movie.id}/play`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok || data.error) {
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      showToast(`Launching in VLC: ${title}`, 'success');
    } catch (err) {
      showToast(`Could not launch VLC: ${err.message}`, 'error');
    }
  }

  async function submitRematch(movieId, title, yearRaw) {
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      showToast('Please enter a movie title to search.', 'error');
      return;
    }
    let year = null;
    if (yearRaw && yearRaw.trim() !== '') {
      const parsed = Number.parseInt(yearRaw.trim(), 10);
      if (!Number.isNaN(parsed)) year = parsed;
    }
    try {
      const res = await fetch(`/api/movies/${movieId}/rematch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: cleanTitle, year }),
      });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
      if (data.movie) {
        upsertMovie(data.movie);
        state.rematchOpen = false;
        render();
        if (state.activeModalMovieId === movieId) {
          renderMovieModal(data.movie);
        }
      }
      showToast(`Queued metadata refresh for "${cleanTitle}"`, 'info');
    } catch (err) {
      showToast(`Rematch failed: ${err.message}`, 'error');
    }
  }

  async function handleSaveSettings(e) {
    e.preventDefault();
    dom.saveSettingsBtn.disabled = true;
    try {
      const res = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tmdb_api_key: dom.tmdbKeyInput.value.trim() }),
      });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
      if (data.config) updateConfig(data.config);
      closeSettingsModal();
      renderConfigUI();
      showToast('Settings saved. Metadata queue updated.', 'success');
    } catch (err) {
      showToast(`Failed to save settings: ${err.message}`, 'error');
    } finally {
      dom.saveSettingsBtn.disabled = false;
    }
  }

  // ---- SSE Real-Time Sync ----

  function connectSSE() {
    if (state.sse) {
      state.sse.close();
    }
    const es = new EventSource('/api/events');
    state.sse = es;

    es.addEventListener('connected', (event) => {
      try {
        const cfg = JSON.parse(event.data);
        updateConfig(cfg);
        renderConfigUI();
      } catch (_) {
        // ignore malformed frame
      }
    });

    es.addEventListener('library_sync', (event) => {
      try {
        const payload = JSON.parse(event.data);
        const added = Array.isArray(payload.added) ? payload.added : [];
        const removedIds = Array.isArray(payload.removed_ids) ? payload.removed_ids : [];
        const updated = Array.isArray(payload.updated) ? payload.updated : [];

        for (const id of removedIds) {
          state.moviesById.delete(Number(id));
          if (state.activeModalMovieId === Number(id)) {
            closeMovieModal();
          }
        }
        for (const m of added) upsertMovie(m);
        for (const m of updated) upsertMovie(m);
        state.movies = Array.from(state.moviesById.values());

        if (payload.config) updateConfig(payload.config);

        if (added.length > 0) {
          showToast(`Added ${added.length} new movie${added.length === 1 ? '' : 's'} to library`, 'info');
        }
        const unexpectedRemovedCount = removedIds.filter(
          (id) => !state.recentlyDeletedIds.has(Number(id))
        ).length;
        if (unexpectedRemovedCount > 0) {
          showToast(
            `Removed ${unexpectedRemovedCount} missing movie${unexpectedRemovedCount === 1 ? '' : 's'}`,
            'info'
          );
        }
        for (const id of removedIds) {
          if (state.pendingDeleteMovieId === Number(id) && !state.deleteInProgress) {
            closeDeleteModal();
          }
        }

        render();
      } catch (_) {
        // ignore malformed frame
      }
    });

    es.addEventListener('movie_updated', (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (!payload.movie) return;
        const movie = payload.movie;
        upsertMovie(movie);
        updateMovieCardInPlace(movie);
        if (state.heroMovieId === movie.id) {
          renderHero();
        }
        if (state.activeModalMovieId === movie.id && !dom.movieModal.classList.contains('hidden')) {
          renderMovieModal(movie);
        }
      } catch (_) {
        // ignore malformed frame
      }
    });

    es.addEventListener('scan_status', (event) => {
      try {
        const payload = JSON.parse(event.data);
        state.scanning = Boolean(payload.scanning);
        state.pendingMetadata = Number(payload.pending_metadata || 0);
        renderSyncStatus();
      } catch (_) {
        // ignore malformed frame
      }
    });

    es.onerror = () => {
      dom.watchPill.classList.remove('active');
      dom.watchPill.classList.add('warning');
      dom.watchLabel.textContent = 'Reconnecting…';
    };
  }

  // ---- State Helpers ----

  function setMovies(movies) {
    state.moviesById.clear();
    for (const m of movies) {
      state.moviesById.set(Number(m.id), m);
    }
    state.movies = Array.from(state.moviesById.values());
  }

  function upsertMovie(movie) {
    state.moviesById.set(Number(movie.id), movie);
    state.movies = Array.from(state.moviesById.values());
  }

  function updateConfig(cfg) {
    state.config = { ...state.config, ...cfg };
  }

  // ---- Filtering, Sorting & Grouping ----

  function getMovieTitle(movie) {
    return movie.display_title || movie.clean_title || movie.file_name || 'Untitled';
  }

  function filterMovies(movies) {
    const q = state.searchQuery.trim().toLowerCase();
    return movies.filter((m) => {
      if (q) {
        const genres = Array.isArray(m.genres) ? m.genres.join(' ') : '';
        const haystack = [
          m.display_title,
          m.clean_title,
          m.file_name,
          m.year ? String(m.year) : '',
          genres,
        ]
          .join(' ')
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });
  }

  function sortMovies(movies, sortKey = state.sortBy) {
    const copy = movies.slice();
    copy.sort((a, b) => {
      if (sortKey === 'title') {
        return getMovieTitle(a).localeCompare(getMovieTitle(b), undefined, { sensitivity: 'base' });
      }
      if (sortKey === 'year') {
        const ay = a.year || 0;
        const by = b.year || 0;
        if (by !== ay) return by - ay;
        return getMovieTitle(a).localeCompare(getMovieTitle(b), undefined, { sensitivity: 'base' });
      }
      if (sortKey === 'rating') {
        const ar = typeof a.rating === 'number' ? a.rating : -1;
        const br = typeof b.rating === 'number' ? b.rating : -1;
        if (br !== ar) return br - ar;
        return getMovieTitle(a).localeCompare(getMovieTitle(b), undefined, { sensitivity: 'base' });
      }
      // 'recent'
      const aa = Number(a.added_at || 0);
      const ba = Number(b.added_at || 0);
      if (ba !== aa) return ba - aa;
      return getMovieTitle(a).localeCompare(getMovieTitle(b), undefined, { sensitivity: 'base' });
    });
    return copy;
  }

  function getAvailableGenres(movies) {
    const counts = new Map();
    let hasOther = false;
    for (const m of movies) {
      const genres = Array.isArray(m.genres) ? m.genres : [];
      if (genres.length === 0) {
        hasOther = true;
      } else {
        for (const g of genres) {
          counts.set(g, (counts.get(g) || 0) + 1);
        }
      }
    }
    const sorted = Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([name]) => name);
    return { genres: sorted, hasOther };
  }

  function getFeaturedCandidates() {
    if (state.movies.length === 0) return [];
    const matchedWithArt = state.movies.filter(
      (m) => m.metadata_status === 'matched' && (m.backdrop_url || m.poster_url)
    );
    if (matchedWithArt.length > 0) {
      return sortMovies(matchedWithArt, 'rating').slice(0, 8);
    }
    const withArt = state.movies.filter((m) => m.backdrop_url || m.poster_url);
    if (withArt.length > 0) return withArt.slice(0, 8);
    return sortMovies(state.movies, 'recent').slice(0, 5);
  }

  // ---- Renderers ----

  function render() {
    renderConfigUI();
    renderSyncStatus();

    const hasMovies = state.movies.length > 0;
    const isSearching = state.searchQuery.trim().length > 0;

    if (!hasMovies) {
      dom.heroSection.classList.add('hidden');
      dom.genreFilterBar.classList.add('hidden');
      dom.searchHeader.classList.add('hidden');
      dom.libraryContainer.innerHTML = '';
      renderEmptyState();
      return;
    }

    dom.emptyState.classList.add('hidden');

    if (state.viewMode === 'browse' && !isSearching) {
      dom.genreFilterBar.classList.add('hidden');
      dom.searchHeader.classList.add('hidden');
      renderHero();
      renderBrowseRows();
    } else {
      dom.heroSection.classList.add('hidden');
      renderGridOrSearch(isSearching);
    }
  }

  function renderConfigUI() {
    const cfg = state.config;
    const dirs = Array.isArray(cfg.movies_dirs) ? cfg.movies_dirs : (cfg.movies_dir ? [cfg.movies_dir] : []);
    const missingDirs = Array.isArray(cfg.missing_dirs) ? cfg.missing_dirs : [];
    const folderName = dirs.length === 1 ? getFolderBasename(dirs[0]) : '';

    dom.watchPill.classList.remove('active', 'warning');
    if (cfg.watching && dirs.length > 0) {
      dom.watchPill.classList.add('active');
      dom.watchLabel.textContent =
        dirs.length === 1 && folderName
          ? `Watching · ${folderName}`
          : `Watching · ${dirs.length} folders`;
      dom.watchPill.title = `Live watching:\n${dirs.join('\n')}`;
    } else if (dirs.length === 0) {
      dom.watchPill.classList.add('warning');
      dom.watchLabel.textContent = 'No Folders';
      dom.watchPill.title = 'No movie folders configured';
    } else if (!cfg.any_dir_exists && !cfg.dir_exists) {
      dom.watchPill.classList.add('warning');
      dom.watchLabel.textContent = 'Folders Missing';
      dom.watchPill.title = `Missing: ${missingDirs.join(', ') || dirs.join(', ')}`;
    } else {
      dom.watchPill.classList.add('warning');
      dom.watchLabel.textContent = 'Watcher Paused';
      dom.watchPill.title = dirs.join('\n') || 'Watcher inactive';
    }

    const issues = [];
    if (dirs.length === 0) {
      issues.push('No movie folders are configured yet. Add one or more folders on the Manage Folders page.');
    } else if (missingDirs.length > 0) {
      issues.push(
        `Configured folder${missingDirs.length > 1 ? 's' : ''} not found: ${missingDirs
          .map((d) => `<code>${escapeHtml(d)}</code>`)
          .join(', ')}`
      );
    }
    if (!cfg.vlc_found) {
      issues.push(
        `VLC Media Player was not detected automatically. Install VLC or set <code>vlc_path</code> in <code>config.json</code> to enable playback.`
      );
    }

    if (issues.length > 0) {
      dom.warningBanner.classList.remove('hidden');
      dom.warningBanner.innerHTML = `
        <div class="warning-banner-content">
          <svg class="warning-banner-icon" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>
            <line x1="12" y1="9" x2="12" y2="13"/>
            <line x1="12" y1="17" x2="12.01" y2="17"/>
          </svg>
          <div>
            <h3>Setup Attention Needed</h3>
            <p>${issues.join('<br>')}</p>
          </div>
        </div>
        <a href="/folders" class="btn btn-primary btn-sm">Manage Folders</a>
      `;
    } else {
      dom.warningBanner.classList.add('hidden');
      dom.warningBanner.innerHTML = '';
    }
  }

  function renderSyncStatus() {
    const active = state.scanning || state.pendingMetadata > 0;
    dom.syncPill.classList.toggle('hidden', !active);
    if (!active) return;
    if (state.scanning && state.pendingMetadata > 0) {
      dom.syncLabel.textContent = `Scanning · ${state.pendingMetadata} queued`;
    } else if (state.scanning) {
      dom.syncLabel.textContent = 'Scanning folder…';
    } else {
      dom.syncLabel.textContent = `Fetching metadata (${state.pendingMetadata})`;
    }
  }

  function renderEmptyState() {
    dom.emptyState.classList.remove('hidden');
    const dirs = Array.isArray(state.config.movies_dirs) ? state.config.movies_dirs : [];
    const anyExists = Boolean(state.config.any_dir_exists || state.config.dir_exists);
    dom.emptyState.innerHTML = `
      <div class="empty-state-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2">
          <rect x="2" y="4" width="20" height="16" rx="2"/>
          <path d="M10 9l5 3-5 3V9z" fill="currentColor" stroke="none"/>
        </svg>
      </div>
      <h2>${dirs.length === 0 ? 'No movie folders configured' : anyExists ? 'Your library is empty' : 'Movies folders not found'}</h2>
      <p>
        ${
          dirs.length === 0
            ? 'Add one or more folders containing your movie files on the Manage Folders page.'
            : anyExists
              ? `No video files were found in your configured folder${dirs.length > 1 ? 's' : ''}. Drop movie files there or add another folder.`
              : `CineVault couldn't find your configured folder${dirs.length > 1 ? 's' : ''}. Check or update your paths on the Manage Folders page.`
        }
      </p>
      <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
        <a href="/folders" class="btn btn-primary">Manage Folders</a>
        <button type="button" class="btn btn-secondary" id="emptyRescanBtn">Rescan Library</button>
      </div>
    `;
    const btn = document.getElementById('emptyRescanBtn');
    if (btn) btn.addEventListener('click', triggerRescan);
  }

  function renderHero() {
    const candidates = getFeaturedCandidates();
    if (candidates.length === 0) {
      dom.heroSection.classList.add('hidden');
      return;
    }

    if (state.heroIndex >= candidates.length) state.heroIndex = 0;
    if (state.heroIndex < 0) state.heroIndex = candidates.length - 1;

    const movie = candidates[state.heroIndex];
    state.heroMovieId = movie.id;

    const title = getMovieTitle(movie);
    const artUrl = movie.backdrop_url || movie.poster_url || '';
    const runtime = formatRuntime(movie.runtime_minutes);
    const genres = Array.isArray(movie.genres) ? movie.genres.slice(0, 3) : [];
    const overview = movie.overview
      ? movie.overview
      : `Local video file (${movie.file_name}) ready to play in VLC.`;

    dom.heroSection.classList.remove('hidden');
    dom.heroSection.innerHTML = `
      ${
        artUrl
          ? `<img class="hero-backdrop" src="${escapeHtml(artUrl)}" alt="${escapeHtml(title)} backdrop">`
          : `<div class="hero-fallback-bg" style="background:${getFallbackGradient(movie)}"></div>`
      }
      <div class="hero-vignette"></div>
      <div class="hero-content">
        <div class="hero-info">
          <div class="hero-kicker">
            <span>FEATURED IN YOUR LIBRARY</span>
          </div>
          <h1 class="hero-title">${escapeHtml(title)}</h1>
          <div class="hero-meta">
            ${movie.rating ? `<span class="meta-rating">★ ${Number(movie.rating).toFixed(1)}</span>` : ''}
            ${movie.year ? `<span>${escapeHtml(String(movie.year))}</span>` : ''}
            ${runtime ? `<span>${escapeHtml(runtime)}</span>` : ''}
            ${movie.content_rating ? `<span class="meta-pill">${escapeHtml(movie.content_rating)}</span>` : ''}
            ${genres.map((g) => `<span class="meta-pill">${escapeHtml(g)}</span>`).join('')}
          </div>
          <p class="hero-overview">${escapeHtml(overview)}</p>
          <div class="hero-actions">
            <button type="button" class="btn btn-primary" id="heroPlayBtn">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                <polygon points="5 3 19 12 5 21 5 3"/>
              </svg>
              Play in VLC
            </button>
            <button type="button" class="btn btn-glass" id="heroInfoBtn">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
                <circle cx="12" cy="12" r="10"/>
                <line x1="12" y1="16" x2="12" y2="12"/>
                <line x1="12" y1="8" x2="12.01" y2="8"/>
              </svg>
              More Info
            </button>
          </div>
        </div>

        ${
          candidates.length > 1
            ? `
            <div class="hero-controls">
              <button type="button" class="hero-nav-btn" id="heroPrevBtn" title="Previous featured" aria-label="Previous featured movie">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2">
                  <polyline points="15 18 9 12 15 6"/>
                </svg>
              </button>
              <span class="hero-counter">${state.heroIndex + 1} / ${candidates.length}</span>
              <button type="button" class="hero-nav-btn" id="heroNextBtn" title="Next featured" aria-label="Next featured movie">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2">
                  <polyline points="9 18 15 12 9 6"/>
                </svg>
              </button>
            </div>`
            : ''
        }
      </div>
    `;

    const img = dom.heroSection.querySelector('.hero-backdrop');
    if (img) {
      img.addEventListener('error', () => {
        const bg = document.createElement('div');
        bg.className = 'hero-fallback-bg';
        bg.style.background = getFallbackGradient(movie);
        img.replaceWith(bg);
      });
    }

    document.getElementById('heroPlayBtn').addEventListener('click', () => playMovieInVLC(movie));
    document.getElementById('heroInfoBtn').addEventListener('click', () => openMovieModal(movie));

    const prevBtn = document.getElementById('heroPrevBtn');
    const nextBtn = document.getElementById('heroNextBtn');
    if (prevBtn) {
      prevBtn.addEventListener('click', () => {
        state.heroIndex = (state.heroIndex - 1 + candidates.length) % candidates.length;
        renderHero();
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener('click', () => {
        state.heroIndex = (state.heroIndex + 1) % candidates.length;
        renderHero();
      });
    }
  }

  function renderBrowseRows() {
    dom.libraryContainer.innerHTML = '';

    const recentlyAdded = sortMovies(state.movies, 'recent').slice(0, 20);
    const rows = [{ title: 'Recently Added', movies: recentlyAdded }];

    const { genres, hasOther } = getAvailableGenres(state.movies);
    for (const genre of genres) {
      const matching = sortMovies(
        state.movies.filter((m) => Array.isArray(m.genres) && m.genres.includes(genre))
      );
      if (matching.length > 0) {
        rows.push({ title: genre, movies: matching });
      }
    }

    if (hasOther) {
      const otherMovies = sortMovies(
        state.movies.filter((m) => !Array.isArray(m.genres) || m.genres.length === 0)
      );
      if (otherMovies.length > 0) {
        rows.push({ title: 'Other Movies', movies: otherMovies });
      }
    }

    const frag = document.createDocumentFragment();
    for (const row of rows) {
      frag.appendChild(createRowElement(row.title, row.movies));
    }
    dom.libraryContainer.appendChild(frag);
  }

  function createRowElement(title, movies) {
    const section = document.createElement('section');
    section.className = 'movie-row';

    const header = document.createElement('div');
    header.className = 'row-header';
    header.innerHTML = `
      <h2 class="row-title">${escapeHtml(title)} <span class="row-count">${movies.length}</span></h2>
    `;
    section.appendChild(header);

    const carousel = document.createElement('div');
    carousel.className = 'row-carousel';

    const leftBtn = document.createElement('button');
    leftBtn.type = 'button';
    leftBtn.className = 'row-arrow row-arrow-left';
    leftBtn.setAttribute('aria-label', `Scroll ${title} left`);
    leftBtn.innerHTML = `
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.4">
        <polyline points="15 18 9 12 15 6"/>
      </svg>
    `;

    const rightBtn = document.createElement('button');
    rightBtn.type = 'button';
    rightBtn.className = 'row-arrow row-arrow-right';
    rightBtn.setAttribute('aria-label', `Scroll ${title} right`);
    rightBtn.innerHTML = `
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.4">
        <polyline points="9 18 15 12 9 6"/>
      </svg>
    `;

    const track = document.createElement('div');
    track.className = 'row-track';
    for (const movie of movies) {
      track.appendChild(createMovieCard(movie));
    }

    leftBtn.addEventListener('click', () => {
      track.scrollBy({ left: -Math.max(320, track.clientWidth * 0.78), behavior: 'smooth' });
    });
    rightBtn.addEventListener('click', () => {
      track.scrollBy({ left: Math.max(320, track.clientWidth * 0.78), behavior: 'smooth' });
    });

    carousel.appendChild(leftBtn);
    carousel.appendChild(track);
    carousel.appendChild(rightBtn);
    section.appendChild(carousel);
    return section;
  }

  function renderGridOrSearch(isSearching) {
    const filtered = filterMovies(state.movies);
    const { genres, hasOther } = getAvailableGenres(filtered);

    if (
      state.activeGenre !== 'All' &&
      state.activeGenre !== 'Other Movies' &&
      !genres.includes(state.activeGenre)
    ) {
      state.activeGenre = 'All';
    }
    if (state.activeGenre === 'Other Movies' && !hasOther) {
      state.activeGenre = 'All';
    }

    // Genre filter pill bar
    const pillNames = ['All', ...genres];
    if (hasOther) pillNames.push('Other Movies');

    if (pillNames.length > 1) {
      dom.genreFilterBar.classList.remove('hidden');
      dom.genreFilterBar.innerHTML = '';
      for (const name of pillNames) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = `genre-pill${state.activeGenre === name ? ' active' : ''}`;
        btn.textContent = name;
        btn.addEventListener('click', () => {
          state.activeGenre = name;
          renderGridOrSearch(isSearching);
        });
        dom.genreFilterBar.appendChild(btn);
      }
    } else {
      dom.genreFilterBar.classList.add('hidden');
    }

    let finalMovies = filtered;
    if (state.activeGenre === 'Other Movies') {
      finalMovies = filtered.filter((m) => !Array.isArray(m.genres) || m.genres.length === 0);
    } else if (state.activeGenre !== 'All') {
      finalMovies = filtered.filter(
        (m) => Array.isArray(m.genres) && m.genres.includes(state.activeGenre)
      );
    }
    finalMovies = sortMovies(finalMovies);

    if (isSearching) {
      dom.searchHeader.classList.remove('hidden');
      dom.searchHeader.innerHTML = `
        <h2>Results for “${escapeHtml(state.searchQuery.trim())}”</h2>
        <span>${finalMovies.length} movie${finalMovies.length === 1 ? '' : 's'}</span>
      `;
    } else {
      dom.searchHeader.classList.remove('hidden');
      const label = state.activeGenre === 'All' ? 'All Movies' : state.activeGenre;
      dom.searchHeader.innerHTML = `
        <h2>${escapeHtml(label)}</h2>
        <span>${finalMovies.length} movie${finalMovies.length === 1 ? '' : 's'}</span>
      `;
    }

    dom.libraryContainer.innerHTML = '';
    if (finalMovies.length === 0) {
      dom.libraryContainer.innerHTML = `
        <div class="empty-state">
          <h2>No matching movies</h2>
          <p>Try clearing your search or selecting another genre filter.</p>
          <button type="button" class="btn btn-secondary" id="resetFilterBtn">Reset Filters</button>
        </div>
      `;
      const resetBtn = document.getElementById('resetFilterBtn');
      if (resetBtn) {
        resetBtn.addEventListener('click', () => {
          state.searchQuery = '';
          state.activeGenre = 'All';
          dom.searchInput.value = '';
          syncControlsUI();
          render();
        });
      }
      return;
    }

    const grid = document.createElement('div');
    grid.className = 'movie-grid';
    for (const movie of finalMovies) {
      grid.appendChild(createMovieCard(movie));
    }
    dom.libraryContainer.appendChild(grid);
  }

  function createMovieCard(movie) {
    const card = document.createElement('article');
    card.className = 'movie-card';
    card.dataset.movieId = String(movie.id);
    card.tabIndex = 0;
    card.setAttribute('role', 'button');
    card.setAttribute('aria-label', `${getMovieTitle(movie)} — click for details or double-click to play in VLC`);

    populateMovieCardContent(card, movie);

    card.addEventListener('click', () => {
      if (clickTimer !== null) {
        clearTimeout(clickTimer);
        clickTimer = null;
      }
      const id = Number(card.dataset.movieId);
      clickTimer = setTimeout(() => {
        clickTimer = null;
        const latest = state.moviesById.get(id) || movie;
        openMovieModal(latest);
      }, 220);
    });

    card.addEventListener('dblclick', (e) => {
      e.preventDefault();
      if (clickTimer !== null) {
        clearTimeout(clickTimer);
        clickTimer = null;
      }
      const id = Number(card.dataset.movieId);
      const latest = state.moviesById.get(id) || movie;
      playMovieInVLC(latest);
    });

    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        const id = Number(card.dataset.movieId);
        const latest = state.moviesById.get(id) || movie;
        openMovieModal(latest);
      }
    });

    return card;
  }

  function populateMovieCardContent(card, movie) {
    const title = getMovieTitle(movie);
    const primaryGenre = Array.isArray(movie.genres) && movie.genres.length > 0 ? movie.genres[0] : '';
    const hasRating = typeof movie.rating === 'number' && movie.rating > 0;

    card.innerHTML = '';

    if (movie.poster_url) {
      const img = document.createElement('img');
      img.className = 'movie-poster-img';
      img.src = movie.poster_url;
      img.alt = `${title} poster`;
      img.loading = 'lazy';
      img.addEventListener('error', () => {
        img.replaceWith(createFallbackPosterElement(movie));
      });
      card.appendChild(img);
    } else {
      card.appendChild(createFallbackPosterElement(movie));
    }

    if (hasRating) {
      const badge = document.createElement('span');
      badge.className = 'card-rating-badge';
      badge.textContent = `★ ${movie.rating.toFixed(1)}`;
      card.appendChild(badge);
    }

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'card-delete-btn';
    deleteBtn.title = 'Move to Recycle Bin';
    deleteBtn.setAttribute('aria-label', `Delete ${title}`);
    deleteBtn.innerHTML = `
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
        <polyline points="3 6 5 6 21 6"/>
        <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>
        <path d="M10 11v6"/>
        <path d="M14 11v6"/>
      </svg>
    `;
    deleteBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (clickTimer !== null) {
        clearTimeout(clickTimer);
        clickTimer = null;
      }
      const id = Number(card.dataset.movieId);
      const latest = state.moviesById.get(id) || movie;
      openDeleteModal(latest);
    });
    deleteBtn.addEventListener('dblclick', (e) => {
      e.stopPropagation();
      e.preventDefault();
    });
    deleteBtn.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.stopPropagation();
      }
    });
    card.appendChild(deleteBtn);

    const overlay = document.createElement('div');
    overlay.className = 'card-overlay';
    overlay.innerHTML = `
      <h3 class="card-overlay-title">${escapeHtml(title)}</h3>
      <div class="card-overlay-meta">
        ${movie.year ? `<span>${escapeHtml(String(movie.year))}</span>` : ''}
        ${primaryGenre ? `<span class="card-genre-badge">${escapeHtml(primaryGenre)}</span>` : ''}
      </div>
      <div class="card-play-hint">
        <svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true">
          <polygon points="5 3 19 12 5 21 5 3"/>
        </svg>
        Double-click to play in VLC
      </div>
    `;
    card.appendChild(overlay);
  }

  function createFallbackPosterElement(movie) {
    const title = getMovieTitle(movie);
    const ext = getFileExtension(movie.file_name);
    const isPending = movie.metadata_status === 'pending';

    const el = document.createElement('div');
    el.className = `poster-fallback${isPending ? ' is-pending' : ''}`;
    el.style.background = getFallbackGradient(movie);
    el.innerHTML = `
      <div class="poster-fallback-top">
        <span class="ext-badge">${escapeHtml(ext)}</span>
        ${isPending ? '<span class="pending-badge">Matching…</span>' : ''}
      </div>
      <div class="poster-fallback-main">
        <h3 class="poster-fallback-title">${escapeHtml(title)}</h3>
        ${movie.year ? `<div class="poster-fallback-year">${escapeHtml(String(movie.year))}</div>` : ''}
      </div>
    `;
    return el;
  }

  function updateMovieCardInPlace(movie) {
    const cards = document.querySelectorAll(`.movie-card[data-movie-id="${movie.id}"]`);
    cards.forEach((card) => {
      populateMovieCardContent(card, movie);
    });
  }

  // ---- Movie Detail Modal ----

  function openMovieModal(movie) {
    state.activeModalMovieId = Number(movie.id);
    state.rematchOpen = false;
    renderMovieModal(movie);
    dom.movieModal.classList.remove('hidden');
    syncBodyScrollLock();
  }

  function closeMovieModal() {
    state.activeModalMovieId = null;
    state.rematchOpen = false;
    dom.movieModal.classList.add('hidden');
    syncBodyScrollLock();
  }

  function renderMovieModal(movie) {
    const title = getMovieTitle(movie);
    const backdrop = movie.backdrop_url || movie.poster_url || '';
    const runtime = formatRuntime(movie.runtime_minutes);
    const genres = Array.isArray(movie.genres) ? movie.genres : [];
    const fileSize = formatBytes(movie.file_size);
    const statusText =
      movie.metadata_status === 'matched'
        ? `Matched${movie.metadata_source ? ` (${movie.metadata_source})` : ''}`
        : movie.metadata_status === 'pending'
          ? 'Fetching metadata…'
          : 'No online match found';

    dom.movieModalBody.innerHTML = `
      <div class="detail-hero">
        ${
          backdrop
            ? `<img class="detail-backdrop-img" src="${escapeHtml(backdrop)}" alt="${escapeHtml(title)} backdrop">`
            : `<div class="hero-fallback-bg" style="background:${getFallbackGradient(movie)}"></div>`
        }
        <div class="detail-hero-gradient"></div>
      </div>

      <div class="detail-body">
        <div class="detail-top-grid">
          <div class="detail-poster-wrap" id="modalPosterSlot"></div>
          <div>
            <h2 class="detail-title" id="modalTitle">${escapeHtml(title)}</h2>
            <div class="detail-meta-row">
              ${typeof movie.rating === 'number' && movie.rating > 0 ? `<span class="meta-rating">★ ${movie.rating.toFixed(1)}</span>` : ''}
              ${movie.year ? `<span>${escapeHtml(String(movie.year))}</span>` : ''}
              ${runtime ? `<span>${escapeHtml(runtime)}</span>` : ''}
              ${movie.content_rating ? `<span class="meta-pill">${escapeHtml(movie.content_rating)}</span>` : ''}
              <span class="meta-pill">${escapeHtml(statusText)}</span>
            </div>
            <div class="detail-cta-row">
              <button type="button" class="btn btn-primary" id="modalPlayBtn">
                <svg viewBox="0 0 24 24" width="17" height="17" fill="currentColor" aria-hidden="true">
                  <polygon points="5 3 19 12 5 21 5 3"/>
                </svg>
                Play in VLC
              </button>
              <button type="button" class="btn btn-secondary" id="toggleRematchBtn">
                Fix Match
              </button>
              <button type="button" class="btn btn-danger-ghost" id="modalDeleteBtn">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
                  <polyline points="3 6 5 6 21 6"/>
                  <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>
                  <path d="M10 11v6"/>
                  <path d="M14 11v6"/>
                </svg>
                Delete
              </button>
            </div>
          </div>
        </div>

        <p class="detail-overview">
          ${escapeHtml(movie.overview || 'No synopsis available for this file yet. You can use Fix Match below to search with a cleaner title or year.')}
        </p>

        ${
          genres.length > 0
            ? `<div class="detail-genres">
                ${genres
                  .map(
                    (g) =>
                      `<button type="button" class="detail-genre-btn" data-genre="${escapeHtml(g)}">${escapeHtml(g)}</button>`
                  )
                  .join('')}
              </div>`
            : ''
        }

        <div class="detail-file-card">
          <div>
            <span class="file-field-label">File Name</span>
            <span class="file-field-value">${escapeHtml(movie.file_name || '—')}</span>
          </div>
          <div>
            <span class="file-field-label">File Size</span>
            <span class="file-field-value">${escapeHtml(fileSize)}</span>
          </div>
          <div class="file-field-full">
            <span class="file-field-label">File Path</span>
            <span class="file-field-value">${escapeHtml(movie.file_path || '—')}</span>
          </div>
        </div>

        <div class="rematch-panel${state.rematchOpen ? '' : ' hidden'}" id="rematchPanel">
          <h4>Fix Metadata Match</h4>
          <p>Enter the exact movie title and optional release year to re-fetch poster and details.</p>
          <form class="rematch-form" id="rematchForm">
            <input
              type="text"
              class="text-input"
              id="rematchTitleInput"
              value="${escapeHtml(movie.clean_title || movie.display_title || '')}"
              placeholder="Movie title"
              required
            >
            <input
              type="number"
              class="text-input"
              id="rematchYearInput"
              value="${movie.year ? escapeHtml(String(movie.year)) : ''}"
              placeholder="Year"
              min="1888"
              max="2100"
            >
            <button type="submit" class="btn btn-primary btn-sm">Re-match</button>
          </form>
        </div>
      </div>
    `;

    const posterSlot = document.getElementById('modalPosterSlot');
    if (movie.poster_url) {
      const pImg = document.createElement('img');
      pImg.className = 'movie-poster-img';
      pImg.src = movie.poster_url;
      pImg.alt = `${title} poster`;
      pImg.addEventListener('error', () => {
        pImg.replaceWith(createFallbackPosterElement(movie));
      });
      posterSlot.appendChild(pImg);
    } else {
      posterSlot.appendChild(createFallbackPosterElement(movie));
    }

    const backdropImg = dom.movieModalBody.querySelector('.detail-backdrop-img');
    if (backdropImg) {
      backdropImg.addEventListener('error', () => {
        const bg = document.createElement('div');
        bg.className = 'hero-fallback-bg';
        bg.style.background = getFallbackGradient(movie);
        backdropImg.replaceWith(bg);
      });
    }

    document.getElementById('modalPlayBtn').addEventListener('click', () => playMovieInVLC(movie));
    document.getElementById('modalDeleteBtn').addEventListener('click', () => openDeleteModal(movie));

    document.getElementById('toggleRematchBtn').addEventListener('click', () => {
      state.rematchOpen = !state.rematchOpen;
      const panel = document.getElementById('rematchPanel');
      panel.classList.toggle('hidden', !state.rematchOpen);
      if (state.rematchOpen) {
        document.getElementById('rematchTitleInput').focus();
      }
    });

    document.getElementById('rematchForm').addEventListener('submit', (e) => {
      e.preventDefault();
      const newTitle = document.getElementById('rematchTitleInput').value;
      const newYear = document.getElementById('rematchYearInput').value;
      submitRematch(movie.id, newTitle, newYear);
    });

    dom.movieModalBody.querySelectorAll('.detail-genre-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const g = btn.dataset.genre;
        closeMovieModal();
        state.viewMode = 'grid';
        state.activeGenre = g;
        syncControlsUI();
        render();
      });
    });
  }

  // ---- Settings Modal ----

  function openSettingsModal() {
    const cfg = state.config;
    const dirs = Array.isArray(cfg.movies_dirs) ? cfg.movies_dirs : (cfg.movies_dir ? [cfg.movies_dir] : []);
    dom.settingsMoviesDir.textContent = dirs.length > 0 ? dirs.join('\n') : '(no folders configured)';
    dom.settingsMoviesDir.style.whiteSpace = 'pre-line';
    dom.settingsDirStatus.textContent = cfg.dir_exists
      ? `All OK (${dirs.length})`
      : cfg.any_dir_exists
        ? 'Partial'
        : 'Missing';
    dom.settingsDirStatus.className = `settings-stat-value ${cfg.dir_exists ? 'status-ok' : 'status-bad'}`;

    dom.settingsWatchStatus.textContent = cfg.watching ? 'Active' : 'Inactive';
    dom.settingsWatchStatus.className = `settings-stat-value ${cfg.watching ? 'status-ok' : 'status-bad'}`;

    dom.settingsVlcStatus.textContent = cfg.vlc_found ? 'Detected' : 'Not Found';
    dom.settingsVlcStatus.className = `settings-stat-value ${cfg.vlc_found ? 'status-ok' : 'status-bad'}`;

    dom.tmdbKeyInput.value = '';
    dom.tmdbKeyInput.type = 'password';
    dom.toggleTmdbKeyBtn.textContent = 'Show';
    dom.tmdbKeyInput.placeholder = cfg.has_tmdb_key
      ? 'TMDB key configured (leave blank to clear, or enter new key)'
      : 'Enter TMDB API key (v3 auth)…';

    dom.tmdbKeyHint.textContent = cfg.has_tmdb_key
      ? 'A TMDB API key is currently saved. Submitting an empty value will clear it.'
      : 'Optional: improves poster & metadata matching accuracy. Saving re-queues unmatched movies.';

    dom.settingsModal.classList.remove('hidden');
    document.body.style.overflow = 'hidden';
  }

  function closeSettingsModal() {
    dom.settingsModal.classList.add('hidden');
    syncBodyScrollLock();
  }

  function syncBodyScrollLock() {
    const anyOpen =
      !dom.movieModal.classList.contains('hidden') ||
      !dom.settingsModal.classList.contains('hidden') ||
      !dom.deleteConfirmModal.classList.contains('hidden');
    document.body.style.overflow = anyOpen ? 'hidden' : '';
  }

  // ---- Delete Confirmation Modal ----

  function openDeleteModal(movie) {
    if (!movie) return;
    state.pendingDeleteMovieId = Number(movie.id);
    const title = getMovieTitle(movie);
    dom.deleteModalMessage.textContent =
      `Are you sure you want to delete "${title}"? This will remove it from CineVault and move the file to your Recycle Bin.`;
    dom.deleteModalFile.innerHTML = `
      <div class="delete-modal-filename">${escapeHtml(movie.file_name || title)}</div>
      <div class="delete-modal-filepath">${escapeHtml(movie.file_path || '')}</div>
    `;
    dom.confirmDeleteBtn.disabled = false;
    dom.confirmDeleteBtn.textContent = 'Move to Recycle Bin';
    dom.cancelDeleteBtn.disabled = false;
    dom.deleteConfirmModal.classList.remove('hidden');
    syncBodyScrollLock();
    requestAnimationFrame(() => dom.cancelDeleteBtn.focus());
  }

  function closeDeleteModal() {
    if (state.deleteInProgress) return;
    state.pendingDeleteMovieId = null;
    dom.deleteConfirmModal.classList.add('hidden');
    syncBodyScrollLock();
  }

  async function executeDeleteMovie() {
    const movieId = state.pendingDeleteMovieId;
    if (!movieId || state.deleteInProgress) return;

    const movie = state.moviesById.get(movieId);
    const title = movie ? getMovieTitle(movie) : 'movie';

    state.deleteInProgress = true;
    state.recentlyDeletedIds.add(movieId);
    dom.confirmDeleteBtn.disabled = true;
    dom.cancelDeleteBtn.disabled = true;
    dom.confirmDeleteBtn.textContent = 'Moving to Recycle Bin…';

    try {
      const res = await fetch(`/api/movies/${movieId}`, { method: 'DELETE' });
      const rawText = await res.text();
      let data = {};
      if (rawText) {
        try {
          data = JSON.parse(rawText);
        } catch (_) {
          if (res.status === 501) {
            throw new Error(
              'CineVault server needs a restart to enable deletion. Close all CineVault tabs for 3 seconds and reopen the app.'
            );
          }
          throw new Error(`Unexpected server response (HTTP ${res.status})`);
        }
      }
      if (!res.ok || data.error) {
        throw new Error(data.error || `HTTP ${res.status}`);
      }

      state.moviesById.delete(movieId);
      state.movies = Array.from(state.moviesById.values());
      state.deleteInProgress = false;
      closeDeleteModal();
      if (state.activeModalMovieId === movieId) {
        closeMovieModal();
      }
      render();
      showToast(`Moved "${title}" to Recycle Bin`, 'success');
      setTimeout(() => state.recentlyDeletedIds.delete(movieId), 5000);
    } catch (err) {
      state.deleteInProgress = false;
      state.recentlyDeletedIds.delete(movieId);
      dom.confirmDeleteBtn.disabled = false;
      dom.cancelDeleteBtn.disabled = false;
      dom.confirmDeleteBtn.textContent = 'Move to Recycle Bin';
      showToast(`Could not delete movie: ${err.message}`, 'error');
    }
  }

  // ---- Toasts ----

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

  // ---- Utilities ----

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function getFallbackGradient(movie) {
    const seed = Number(movie.id || 0) + (movie.file_name ? movie.file_name.length : 0);
    return FALLBACK_GRADIENTS[Math.abs(seed) % FALLBACK_GRADIENTS.length];
  }

  function getFileExtension(fileName) {
    if (!fileName || !fileName.includes('.')) return 'VIDEO';
    const ext = fileName.split('.').pop();
    return (ext || 'VIDEO').toUpperCase().slice(0, 6);
  }

  function getFolderBasename(pathStr) {
    if (!pathStr) return '';
    const parts = pathStr.replace(/[/\\]+$/, '').split(/[/\\]/);
    return parts[parts.length - 1] || pathStr;
  }

  function formatRuntime(minutes) {
    const mins = Number(minutes);
    if (!mins || mins <= 0) return '';
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    if (h === 0) return `${m}m`;
    return m === 0 ? `${h}h` : `${h}h ${m}m`;
  }

  function formatBytes(bytes) {
    const num = Number(bytes);
    if (!num || num <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.min(units.length - 1, Math.floor(Math.log(num) / Math.log(1024)));
    const val = num / Math.pow(1024, i);
    return `${val >= 100 || i === 0 ? val.toFixed(0) : val.toFixed(2)} ${units[i]}`;
  }
})();
