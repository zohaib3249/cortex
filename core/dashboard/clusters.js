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
    tree: null,            // last fetched hierarchical tree root
    orphans: [],           // clusters whose parent_id didn't resolve
    selectedId: null,
    typeFilter: '',
    frameworkFilter: '',
    search: '',
    collapsed: new Set(),  // node ids currently collapsed (kept across reloads)
    knownFrameworks: [],   // frameworks observed in the last loaded tree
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

  // Single hierarchical view: project (parent) → app → feature.
  // Renamed from the old flat-list renderer; alias kept so existing
  // call sites still work.
  function renderList() { renderTree(); }

  // ── tree rendering ────────────────────────────────────────────────
  // Recursive: builds a <div class="ctree-node"> per cluster with a
  // header row + a children container. Caret toggle is delegated.

  function filterTree(node) {
    // Filters honor type, framework, AND the search box. A node is
    // kept if it matches OR any descendant matches; that way ancestor
    // app/project rows stay visible when you search inside.
    const q = state.search.trim().toLowerCase();
    const tf = state.typeFilter;
    const ff = state.frameworkFilter;
    const anyFilter = !!(q || tf || ff);

    function matchSelf(n) {
      if (!n) return false;
      // Type filter applies to features only (apps/project have no type yet).
      if (tf && n.level === 'feature' && n.type !== tf && n.kind !== tf) return false;
      // Framework filter applies to features. Apps don't carry framework
      // metadata today, so we keep them visible and let descendant match
      // promote the row.
      if (ff && n.level === 'feature' && (n.framework || '') !== ff) return false;
      if (!q) return true;
      const hay = (n.name + ' ' + (n.entry_point || '')).toLowerCase();
      return hay.includes(q);
    }
    function walk(n) {
      if (!n) return null;
      const kids = (n.children || []).map(walk).filter(Boolean);
      const selfMatch = matchSelf(n);
      // Project / app rows: keep when ANY descendant matches, OR when no
      // filter is active at all.
      if (n.level !== 'feature' && (kids.length || !anyFilter)) {
        return { ...n, children: kids };
      }
      if (selfMatch) return { ...n, children: kids };
      if (kids.length) return { ...n, children: kids };
      return null;
    }
    return walk(node);
  }

  function collectFrameworks(node, into) {
    if (!node) return;
    if (node.framework) into.add(node.framework);
    for (const ch of (node.children || [])) collectFrameworks(ch, into);
  }

  function renderFrameworkChips() {
    const root = document.getElementById('clusters-framework-chips');
    if (!root) return;
    const present = new Set();
    collectFrameworks(state.tree, present);
    (state.orphans || []).forEach((o) => o.framework && present.add(o.framework));
    state.knownFrameworks = [...present].sort();
    // Rebuild: keep the "All frameworks" anchor, replace the rest.
    root.querySelectorAll('.cluster-chip[data-framework]:not([data-framework=""])').forEach((b) => b.remove());
    for (const fw of state.knownFrameworks) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'cluster-chip' + (state.frameworkFilter === fw ? ' active' : '');
      btn.dataset.framework = fw;
      btn.textContent = fw;
      root.appendChild(btn);
    }
    // Reset the active state of the "All" chip when needed.
    const allChip = root.querySelector('.cluster-chip[data-framework=""]');
    if (allChip) allChip.classList.toggle('active', !state.frameworkFilter);
  }

  function countLeaves(node) {
    if (!node) return 0;
    if (!node.children || !node.children.length) return node.level === 'feature' ? 1 : 0;
    let n = node.level === 'feature' ? 1 : 0;
    for (const ch of node.children) n += countLeaves(ch);
    return n;
  }

  function renderTreeNode(node, depth) {
    const isLeaf = !node.children || node.children.length === 0;
    const collapsed = state.collapsed.has(node.id);
    const wrap = document.createElement('div');
    wrap.className = 'ctree-node' + (isLeaf ? ' leaf' : '') + (collapsed ? ' collapsed' : '');
    wrap.dataset.id = String(node.id);

    const row = document.createElement('div');
    row.className = 'ctree-row' + (isLeaf ? '' : ' parent') + (node.id === state.selectedId ? ' active' : '');
    const dotClass = node.kind || node.type || 'feature';
    const leafCount = countLeaves(node);
    const subCount = !isLeaf
      ? `<span class="ctree-count">${leafCount}</span>`
      : `<span class="ctree-count">${node.member_count || 0}</span>`;
    const caretChar = isLeaf ? '' : (collapsed ? '▸' : '▾');
    row.innerHTML =
      `<span class="ctree-caret">${caretChar}</span>` +
      `<span class="ctree-dot ${esc(dotClass)}"></span>` +
      `<span class="ctree-name" title="${esc(node.name)}">${esc(node.name)}</span>` +
      subCount;
    row.addEventListener('click', () => {
      // Parent row: clicking anywhere toggles expand/collapse AND
      // selects the cluster so its detail loads on the right.
      if (!isLeaf) {
        if (collapsed) state.collapsed.delete(node.id);
        else state.collapsed.add(node.id);
      }
      selectCluster(node.id);
    });
    wrap.appendChild(row);

    if (!isLeaf) {
      const childWrap = document.createElement('div');
      childWrap.className = 'ctree-children';
      for (const ch of node.children) {
        childWrap.appendChild(renderTreeNode(ch, depth + 1));
      }
      wrap.appendChild(childWrap);
    }
    return wrap;
  }

  function renderTree() {
    const treeRoot = document.getElementById('clusters-tree');
    const empty = document.getElementById('clusters-empty');
    if (!treeRoot) return;
    const scrollTop = treeRoot.parentElement?.scrollTop || 0;

    treeRoot.innerHTML = '';

    if (!state.tree && !state.orphans.length) {
      if (empty) empty.style.display = '';
      document.getElementById('clusters-stat').textContent = '0 clusters';
      return;
    }
    if (empty) empty.style.display = 'none';

    const filtered = state.tree ? filterTree(state.tree) : null;
    const totalLeaves = state.tree ? countLeaves(state.tree) : 0;
    const shownLeaves = filtered ? countLeaves(filtered) : 0;

    if (filtered) treeRoot.appendChild(renderTreeNode(filtered, 0));

    if (state.orphans.length) {
      const label = document.createElement('div');
      label.className = 'ctree-section-label';
      label.textContent = `Unparented (${state.orphans.length})`;
      treeRoot.appendChild(label);
      for (const o of state.orphans) {
        // Single-row leaves; reuse renderTreeNode so styling stays consistent.
        treeRoot.appendChild(renderTreeNode({ ...o, children: [] }, 0));
      }
    }

    document.getElementById('clusters-stat').textContent =
      `${shownLeaves}/${totalLeaves} features`;
    if (treeRoot.parentElement) treeRoot.parentElement.scrollTop = scrollTop;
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
      const treeData = await (await fetch('/api/clusters/tree')).json();
      const firstLoad = state.tree === null;
      state.tree = treeData.tree || null;
      state.orphans = treeData.orphans || [];
      // Default-collapse every non-project parent on the FIRST paint so
      // the user sees a clean app list instead of every feature inlined.
      // Subsequent reloads (live updates, manual refresh) keep whatever
      // the user has already toggled.
      if (firstLoad && state.tree) {
        const collapseAppsOnly = (n) => {
          if (!n) return;
          if (n.level === 'app' && (n.children || []).length) {
            state.collapsed.add(n.id);
          }
          for (const ch of (n.children || [])) collapseAppsOnly(ch);
        };
        collapseAppsOnly(state.tree);
      }
      renderFrameworkChips();
      renderTree();
      // Drop selection if the chosen cluster no longer exists.
      const idStillExists =
        treeContainsId(state.tree, state.selectedId) ||
        state.orphans.some((o) => o.id === state.selectedId);
      if (state.selectedId && !idStillExists) {
        state.selectedId = null;
        const detail = document.getElementById('cluster-detail');
        if (detail) detail.innerHTML = '<div class="cluster-detail-empty">Select a cluster on the left.</div>';
      }
    } catch {}
  }
  window.loadClusters = loadClusters;

  function treeContainsId(node, id) {
    if (!node || id == null) return false;
    if (node.id === id) return true;
    return (node.children || []).some((ch) => treeContainsId(ch, id));
  }

  // ── filter chips + search + rebuild button ─────────────────────────
  document.getElementById('clusters-type-chips')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.cluster-chip');
    if (!btn) return;
    document.querySelectorAll('#clusters-type-chips .cluster-chip').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    state.typeFilter = btn.dataset.type || '';
    renderTree();
  });
  document.getElementById('clusters-framework-chips')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.cluster-chip');
    if (!btn) return;
    document.querySelectorAll('#clusters-framework-chips .cluster-chip').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    state.frameworkFilter = btn.dataset.framework || '';
    renderTree();
  });
  document.getElementById('clusters-search')?.addEventListener('input', (e) => {
    state.search = e.target.value;
    renderTree();
  });
  document.getElementById('clusters-expand-all')?.addEventListener('click', () => {
    state.collapsed.clear();
    renderTree();
  });
  document.getElementById('clusters-collapse-all')?.addEventListener('click', () => {
    // Collapse every parent in the tree (project + every app); leaves
    // get no entry so they keep their default behavior.
    const collapseParents = (n) => {
      if (!n) return;
      if ((n.children || []).length) state.collapsed.add(n.id);
      for (const ch of (n.children || [])) collapseParents(ch);
    };
    collapseParents(state.tree);
    renderTree();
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
        // Match the row whichever view is current.
        const row = document.querySelector(`.cluster-row[data-id="${id}"]`);
        if (row) {
          row.classList.remove('pulse');
          void row.offsetWidth;
          row.classList.add('pulse');
        }
        const tNode = document.querySelector(`.ctree-node[data-id="${id}"]`);
        if (tNode) {
          tNode.classList.remove('row-pulse');
          void tNode.offsetWidth;
          tNode.classList.add('row-pulse');
        }
        if (state.selectedId === id) selectCluster(id);
      }
      // Coalesce list refresh.
      clearTimeout(window._clusterListRefreshTimer);
      window._clusterListRefreshTimer = setTimeout(loadClusters, 800);
    }
  };
})();
