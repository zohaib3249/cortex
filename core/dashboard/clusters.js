/**
 * Cortex dashboard — Clusters tab.
 *
 * Three responsibilities:
 *   1. Fetch /api/clusters (with optional type / search filters)
 *   2. Render a clickable left-pane list, push selected cluster details
 *      into the right pane (header + members table)
 *   3. Live-update: subscribe to CLUSTERS_REBUILT + CLUSTER_UPDATED via
 *      window.cortexOnWsEvent (hook owned by ops.js) and refresh affected
 *      rows without resetting scroll.
 */
(function () {
  const state = {
    clusters: [],          // last fetched list
    selectedId: null,
    typeFilter: '',
    search: '',
  };

  function esc(s) {
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function relTime(ts) {
    if (!ts) return '—';
    const secs = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (secs < 60) return `${secs}s ago`;
    if (secs < 3600) return `${Math.floor(secs / 60)}m ago`;
    if (secs < 86400) return `${Math.floor(secs / 3600)}h ago`;
    return `${Math.floor(secs / 86400)}d ago`;
  }

  function applyClientFilter(clusters) {
    const q = state.search.trim().toLowerCase();
    if (!q) return clusters;
    return clusters.filter((c) =>
      c.name.toLowerCase().includes(q) ||
      (c.entry_point || '').toLowerCase().includes(q)
    );
  }

  function renderList() {
    const root = document.getElementById('clusters-list');
    if (!root) return;
    const empty = document.getElementById('clusters-empty');
    const filtered = applyClientFilter(state.clusters);
    document.getElementById('clusters-stat').textContent =
      `${filtered.length}/${state.clusters.length} clusters`;

    if (!state.clusters.length) {
      if (empty) empty.style.display = '';
      root.querySelectorAll('.cluster-row').forEach((r) => r.remove());
      return;
    }
    if (empty) empty.style.display = 'none';

    // Re-render rows (cheap; clusters max ~500). Preserve scroll.
    const scrollTop = root.scrollTop;
    root.querySelectorAll('.cluster-row').forEach((r) => r.remove());
    for (const c of filtered) {
      const row = document.createElement('div');
      row.className = 'cluster-row' + (c.id === state.selectedId ? ' active' : '');
      row.dataset.id = String(c.id);
      const fw = c.framework ? `<span class="framework-badge">${esc(c.framework)}</span>` : '';
      row.innerHTML =
        `<div class="row1">` +
          `<span class="dot ${esc(c.type)}"></span>` +
          `<span class="cname" title="${esc(c.name)}">${esc(c.name)}</span>` +
        `</div>` +
        `<div class="cmeta">${fw}<span>${c.member_count} members</span><span>${relTime(c.last_updated)}</span></div>`;
      row.addEventListener('click', () => selectCluster(c.id));
      root.appendChild(row);
    }
    root.scrollTop = scrollTop;
  }

  async function selectCluster(id) {
    state.selectedId = id;
    renderList();
    const detail = document.getElementById('cluster-detail');
    detail.innerHTML = '<div class="cluster-detail-empty">Loading…</div>';
    try {
      const data = await (await fetch(`/api/clusters/${id}`)).json();
      if (data.error) {
        detail.innerHTML = `<div class="cluster-detail-empty">${esc(data.error)}</div>`;
        return;
      }
      renderDetail(data);
    } catch (e) {
      detail.innerHTML = `<div class="cluster-detail-empty">Error: ${esc(String(e))}</div>`;
    }
  }

  function renderDetail(c) {
    const detail = document.getElementById('cluster-detail');
    const rows = (c.members || []).map((m) =>
      `<tr><td class="role">${esc(m.role || '')}</td><td>${esc(m.symbol)}</td><td>${esc(m.file)}</td></tr>`
    ).join('');
    detail.innerHTML =
      `<div class="cluster-detail-header">` +
        `<h2>${esc(c.name)}</h2>` +
        `<div class="cluster-detail-meta">` +
          `<span>type: <b>${esc(c.type)}</b></span>` +
          (c.framework ? `<span>framework: <b>${esc(c.framework)}</b></span>` : '') +
          `<span>cohesion: <b>${(c.cohesion_score ?? 0).toFixed(2)}</b></span>` +
          `<span>members: <b>${c.member_count}</b></span>` +
          (c.entry_point ? `<span>entry: <code>${esc(c.entry_point)}</code></span>` : '') +
          `<span>updated: ${esc(relTime(c.last_updated))}</span>` +
        `</div>` +
      `</div>` +
      `<table class="cluster-members-table">` +
        `<thead><tr><th>Role</th><th>Symbol</th><th>File</th></tr></thead>` +
        `<tbody>${rows || '<tr><td colspan="3" style="text-align:center;color:var(--muted)">no members</td></tr>'}</tbody>` +
      `</table>`;
  }

  async function loadClusters() {
    try {
      const params = new URLSearchParams();
      if (state.typeFilter) params.set('type', state.typeFilter);
      const data = await (await fetch(`/api/clusters?${params.toString()}`)).json();
      state.clusters = data.clusters || [];
      renderList();
      // Keep selection if still present.
      if (state.selectedId && !state.clusters.some((c) => c.id === state.selectedId)) {
        state.selectedId = null;
        const detail = document.getElementById('cluster-detail');
        if (detail) detail.innerHTML = '<div class="cluster-detail-empty">Select a cluster on the left.</div>';
      }
    } catch {}
  }
  window.loadClusters = loadClusters;

  // ── filter chips + search + rebuild button ─────────────────────────
  document.getElementById('clusters-type-chips')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.cluster-chip');
    if (!btn) return;
    document.querySelectorAll('.cluster-chip').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    state.typeFilter = btn.dataset.type || '';
    loadClusters();
  });
  document.getElementById('clusters-search')?.addEventListener('input', (e) => {
    state.search = e.target.value;
    renderList();
  });
  document.getElementById('clusters-refresh')?.addEventListener('click', () => loadClusters());
  document.getElementById('clusters-rebuild')?.addEventListener('click', async () => {
    try {
      await fetch('/api/clusters/rebuild', { method: 'POST' });
    } catch {}
    // The CLUSTERS_REBUILT event will push a refresh; do an optimistic
    // reload after a short delay too, in case events are blocked.
    setTimeout(loadClusters, 2000);
  });

  // ── live updates via the shared WS hook ────────────────────────────
  // ops.js already owns `window.cortexOnWsEvent` for REINDEX_*; chain into
  // it without overwriting, so both modules see events.
  const prev = window.cortexOnWsEvent;
  window.cortexOnWsEvent = function (ev) {
    if (prev) {
      try { prev(ev); } catch {}
    }
    if (ev.type === 'CLUSTERS_REBUILT') {
      loadClusters();
      return;
    }
    if (ev.type === 'CLUSTER_UPDATED') {
      // Pulse the affected row; lazy-reload the list to refresh counters.
      const id = ev.data?.id;
      if (id != null) {
        const row = document.querySelector(`.cluster-row[data-id="${id}"]`);
        if (row) {
          row.classList.remove('pulse');
          // force reflow so the animation restarts even on repeat events
          void row.offsetWidth;
          row.classList.add('pulse');
        }
        if (state.selectedId === id) selectCluster(id);
      }
      // Coalesce list refresh.
      clearTimeout(window._clusterListRefreshTimer);
      window._clusterListRefreshTimer = setTimeout(loadClusters, 800);
    }
  };
})();
