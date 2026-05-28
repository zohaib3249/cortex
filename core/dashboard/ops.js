/**
 * Cortex dashboard — Operations view (reindex, MCP tools, CLI).
 */
(function () {
  const state = {
    tools: [],
    reindexRunning: false,
    toolOptionsCache: {},
  };

  function esc(s) {
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function showView(name) {
    const views = {
      dashboard: document.getElementById('view-dashboard'),
      feed: document.getElementById('view-feed'),
      logs: document.getElementById('view-logs'),
      clusters: document.getElementById('view-clusters'),
      operations: document.getElementById('view-operations'),
    };
    const buttons = {
      dashboard: document.getElementById('nav-dashboard'),
      feed: document.getElementById('nav-feed'),
      logs: document.getElementById('nav-logs'),
      clusters: document.getElementById('nav-clusters'),
      operations: document.getElementById('nav-operations'),
    };
    for (const [key, el] of Object.entries(views)) {
      if (el) el.classList.toggle('hidden-view', key !== name);
    }
    for (const [key, btn] of Object.entries(buttons)) {
      if (btn) btn.classList.toggle('active', key === name);
    }
    if (name === 'operations') loadTools();
    if (name === 'logs' && typeof window.loadLogBacklog === 'function') {
      window.loadLogBacklog();
    }
    if (name === 'feed' && typeof window._rerenderFeed === 'function') {
      window._rerenderFeed();
    }
    if (name === 'clusters' && typeof window.loadClusters === 'function') {
      window.loadClusters();
    }
  }

  document.getElementById('nav-dashboard')?.addEventListener('click', () => showView('dashboard'));
  document.getElementById('nav-feed')?.addEventListener('click', () => showView('feed'));
  document.getElementById('nav-logs')?.addEventListener('click', () => showView('logs'));
  document.getElementById('nav-clusters')?.addEventListener('click', () => showView('clusters'));
  document.getElementById('nav-operations')?.addEventListener('click', () => showView('operations'));

  /* —— Reindex log —— */
  const reindexLog = document.getElementById('reindex-log');
  const reindexStatus = document.getElementById('reindex-status');

  function appendReindexLine(line, level) {
    if (!reindexLog) return;
    const div = document.createElement('div');
    div.className = 'reindex-line' + (level === 'error' ? ' err' : '');
    div.textContent = line;
    reindexLog.appendChild(div);
    reindexLog.scrollTop = reindexLog.scrollHeight;
  }

  window.cortexOnWsEvent = function (ev) {
    if (ev.type === 'REINDEX_LOG' && ev.data?.line) {
      appendReindexLine(ev.data.line, ev.data.level);
      if (reindexStatus) reindexStatus.textContent = ev.data.line.slice(0, 120);
    }
    if (ev.type === 'REINDEX_DONE') {
      state.reindexRunning = false;
      syncReindexButtons();
      if (reindexStatus) {
        reindexStatus.textContent = ev.data?.error
          ? 'Failed: ' + ev.data.error
          : `Done — ${ev.data?.indexed ?? '?'} files`;
      }
      if (typeof scheduleDashboardRefresh === 'function') scheduleDashboardRefresh();
    }
  };

  async function refreshDbStatus() {
    const el = document.getElementById('db-status-text');
    if (!el) return;
    try {
      const d = await (await fetch('/api/db/status')).json();
      el.innerHTML = d.writable
        ? `<span class="ok">DB writable</span> · ${esc(d.journal_mode)} · ${esc(d.path)}`
        : `<span class="warn">DB locked</span> — ${esc(d.hint || '')}`;
    } catch (e) {
      el.textContent = String(e);
    }
  }

  function syncReindexButtons() {
    const start = document.getElementById('reindex-start');
    if (start) start.disabled = state.reindexRunning;
  }

  document.getElementById('reindex-start')?.addEventListener('click', async () => {
    const workers = parseInt(document.getElementById('reindex-workers')?.value || '0', 10);
    const full = document.getElementById('reindex-full')?.checked;
    const withSkills = document.getElementById('reindex-skills')?.checked;
    if (reindexLog) reindexLog.innerHTML = '';
    state.reindexRunning = true;
    syncReindexButtons();
    try {
      const r = await fetch('/api/reindex', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ workers, full, with_skills: withSkills }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || r.statusText);
      appendReindexLine('Reindex job started…', 'info');
    } catch (e) {
      state.reindexRunning = false;
      syncReindexButtons();
      appendReindexLine(String(e), 'error');
    }
  });

  document.getElementById('reindex-clear')?.addEventListener('click', () => {
    if (reindexLog) reindexLog.innerHTML = '';
  });

  /* —— Searchable select —— */
  function createSearchSelect(field, onPick) {
    const wrap = document.createElement('div');
    wrap.className = 'search-select';
    const input = document.createElement('input');
    input.type = 'search';
    input.placeholder = 'Type to filter…';
    input.autocomplete = 'off';
    const list = document.createElement('div');
    list.className = 'search-select-list';
    let options = [];
    let debounce;

    async function loadOptions(q) {
      if (field.options === 'text') return;
      const kind = field.options;
      const key = kind + ':' + q;
      list.innerHTML = '<div class="search-select-item muted">Loading…</div>';
      try {
        const url = `/api/tools/options?kind=${encodeURIComponent(kind)}&q=${encodeURIComponent(q)}&limit=400`;
        const data = await (await fetch(url)).json();
        options = data.options || [];
        renderList();
      } catch (e) {
        list.innerHTML = `<div class="search-select-item err">${esc(e)}</div>`;
      }
    }

    function renderList() {
      list.innerHTML = '';
      const slice = options.slice(0, 80);
      if (!slice.length) {
        list.innerHTML = '<div class="search-select-item muted">No matches</div>';
        return;
      }
      slice.forEach((opt) => {
        const row = document.createElement('button');
        row.type = 'button';
        row.className = 'search-select-item';
        row.textContent = opt.label || opt.value;
        row.title = opt.value;
        row.addEventListener('click', () => {
          input.value = opt.value;
          list.classList.remove('open');
          onPick(opt.value);
        });
        list.appendChild(row);
      });
    }

    input.addEventListener('focus', () => {
      list.classList.add('open');
      loadOptions(input.value.trim());
    });
    input.addEventListener('input', () => {
      clearTimeout(debounce);
      debounce = setTimeout(() => loadOptions(input.value.trim()), 200);
    });
    document.addEventListener('click', (e) => {
      if (!wrap.contains(e.target)) list.classList.remove('open');
    });
    wrap.appendChild(input);
    wrap.appendChild(list);
    return { wrap, input };
  }

  /* —— Tools runner —— */
  async function loadTools() {
    const sel = document.getElementById('tool-select');
    if (!sel || sel.options.length > 1) return;
    try {
      const d = await (await fetch('/api/tools')).json();
      state.tools = d.tools || [];
      sel.innerHTML = '<option value="">— select tool —</option>';
      state.tools.forEach((t) => {
        const o = document.createElement('option');
        o.value = t.name;
        o.textContent = `${t.name} (${t.skill})`;
        sel.appendChild(o);
      });
    } catch (e) {
      console.error(e);
    }
  }

  const toolForm = document.getElementById('tool-form');
  const toolSelect = document.getElementById('tool-select');
  const toolResult = document.getElementById('tool-result');

  toolSelect?.addEventListener('change', () => {
    if (!toolForm) return;
    toolForm.innerHTML = '';
    const name = toolSelect.value;
    const tool = state.tools.find((t) => t.name === name);
    if (!tool) return;
    const args = {};
    tool.fields.forEach((field) => {
      const row = document.createElement('label');
      row.className = 'tool-field';
      const lab = document.createElement('span');
      lab.textContent = field.name + (field.required ? ' *' : '');
      row.appendChild(lab);
      if (field.options !== 'text') {
        const { wrap, input } = createSearchSelect(field, (v) => {
          args[field.name] = v;
        });
        input.name = field.name;
        input.dataset.field = field.name;
        if (field.default != null) input.placeholder = String(field.default);
        row.appendChild(wrap);
      } else if (field.type === 'boolean') {
        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.name = field.name;
        if (field.default) cb.checked = true;
        row.appendChild(cb);
      } else if (field.type === 'integer') {
        const inp = document.createElement('input');
        inp.type = 'number';
        inp.name = field.name;
        if (field.default != null) inp.value = field.default;
        row.appendChild(inp);
      } else {
        const inp = document.createElement('input');
        inp.type = 'text';
        inp.name = field.name;
        if (field.default != null) inp.placeholder = String(field.default);
        row.appendChild(inp);
      }
      toolForm.appendChild(row);
    });
    toolForm.dataset.toolName = name;
  });

  document.getElementById('tool-run')?.addEventListener('click', async () => {
    const name = toolForm?.dataset.toolName;
    if (!name) return;
    const arguments_ = {};
    toolForm.querySelectorAll('[name]').forEach((el) => {
      if (el.type === 'checkbox') {
        if (el.checked) arguments_[el.name] = true;
      } else if (el.value !== '') {
        arguments_[el.name] = el.type === 'number' ? Number(el.value) : el.value;
      }
    });
    if (toolResult) toolResult.textContent = 'Running…';
    try {
      const r = await fetch('/api/tools/call', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, arguments: arguments_ }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || r.statusText);
      if (toolResult) toolResult.textContent = d.text || JSON.stringify(d.parsed, null, 2);
    } catch (e) {
      if (toolResult) toolResult.textContent = String(e);
    }
  });

  /* —— CLI terminal (single panel, cortex path> prompt) —— */
  const cliScroll = document.getElementById('cli-scroll');
  const cliInput = document.getElementById('cli-input');
  const cliPromptLabel = document.getElementById('cli-prompt-label');
  const cliForm = document.getElementById('cli-form');
  const cliTerm = { cwd: '', history: [], histIdx: -1 };

  function cliPrompt() {
    const p = cliTerm.cwd || '~';
    return `cortex ${p}>`;
  }

  function updateCliPromptLabel() {
    if (cliPromptLabel) cliPromptLabel.textContent = cliPrompt() + ' ';
  }

  function cliAppend(text, className) {
    if (!cliScroll) return;
    const div = document.createElement('div');
    if (className) div.className = className;
    div.textContent = text;
    cliScroll.appendChild(div);
    cliScroll.scrollTop = cliScroll.scrollHeight;
  }

  function cliAppendBlock(text, className) {
    if (!text) return;
    text.split('\n').forEach((line) => cliAppend(line, className));
  }

  async function initCliCwd() {
    try {
      const d = await (await fetch('/api/status')).json();
      cliTerm.cwd = d.repo_path || d.project_name || '';
      updateCliPromptLabel();
      cliAppend('Cortex web terminal — type help', 'line-dim');
      cliAppend(`project: ${d.project_name || '?'}`, 'line-dim');
    } catch {
      cliTerm.cwd = '';
      updateCliPromptLabel();
      cliAppend('Cortex web terminal (daemon offline — start via shell: cortex start)', 'line-dim');
    }
  }

  async function runCliLine(command) {
    const cmd = command.trim();
    if (!cmd) return;
    cliAppend(cliPrompt() + ' ' + cmd, 'line-prompt');
    if (cliInput) cliInput.value = '';
    cliTerm.history.push(cmd);
    cliTerm.histIdx = cliTerm.history.length;

    const parts = cmd.split(/\s+/);
    const head = parts[0].toLowerCase();

    if (head === 'clear' || head === 'cls') {
      if (cliScroll) cliScroll.innerHTML = '';
      return;
    }

    try {
      const r = await fetch('/api/cli', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command: cmd, cwd: cliTerm.cwd || null }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || r.statusText);
      if (d.cwd) {
        cliTerm.cwd = d.cwd;
        updateCliPromptLabel();
      }
      if (d.output) cliAppendBlock(d.output.replace(/\r/g, ''));
      if (d.stderr) cliAppendBlock(d.stderr.replace(/\r/g, ''), 'line-err');
      if (d.exit_code !== 0 && !d.output && !d.stderr) {
        cliAppend(`exit ${d.exit_code}`, 'line-err');
      }
    } catch (e) {
      cliAppend(String(e), 'line-err');
    }
  }

  cliForm?.addEventListener('submit', (e) => {
    e.preventDefault();
    runCliLine(cliInput?.value || '');
  });

  cliInput?.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (!cliTerm.history.length) return;
      cliTerm.histIdx = Math.max(0, cliTerm.histIdx - 1);
      if (cliInput) cliInput.value = cliTerm.history[cliTerm.histIdx] || '';
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (!cliTerm.history.length) return;
      cliTerm.histIdx = Math.min(cliTerm.history.length, cliTerm.histIdx + 1);
      if (cliInput) {
        cliInput.value =
          cliTerm.histIdx >= cliTerm.history.length ? '' : cliTerm.history[cliTerm.histIdx];
      }
    }
  });

  initCliCwd();

  document.querySelectorAll('.ops-tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.tab;
      document.querySelectorAll('.ops-tab').forEach((b) => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.ops-pane').forEach((p) => {
        p.classList.toggle('active', p.id === 'ops-pane-' + tab);
      });
      if (tab === 'reindex') refreshDbStatus();
      if (tab === 'cli') {
        initCliCwd();
        cliInput?.focus();
      }
    });
  });

  refreshDbStatus();
  fetch('/api/reindex/status')
    .then((r) => r.json())
    .then((d) => {
      state.reindexRunning = !!d.running;
      syncReindexButtons();
    })
    .catch(() => {});
})();
