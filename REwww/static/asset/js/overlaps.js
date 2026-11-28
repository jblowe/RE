/* Overlaps tab: cognate sets that share reflexes.
 *
 * Built from /api/overlaps/<run> (src/overlaps.py: view_model). A reflex
 * "overlaps" when it is in more than one set; a cluster is a chain of sets
 * linked by shared reflexes. Left, a sidebar lists the overlapping reflexes (or
 * the clusters). Right, the selected cluster is drawn as a matrix (reflexes by
 * sets) or as a graph of sets, with a panel for the details of a set, or the
 * differences between two ticked sets.
 *
 * Read-only. Data is only ever put into the page with textContent.
 */
const OverlapsPane = (function () {
  'use strict';

  let runId = null;          // the run the model belongs to
  let model = null;          // the /api/overlaps payload
  let requested = null;      // run id of the request in flight, if any
  let built = false;         // the pane's DOM exists
  const els = {};
  const st = {
    mode: 'reflexes',        // sidebar: 'reflexes' | 'clusters'
    view: 'matrix',          // main: 'matrix' | 'graph'
    scope: 'cluster',        // when a reflex is selected: 'reflex' | 'neighbors' | 'cluster'
    reflex: null,            // selected reflex (index into model.reflexes)
    cluster: null,           // selected cluster (number, 1-based)
    focus: null,             // set shown in the detail panel (index into model.sets)
    checked: [],             // ticked sets, in the order ticked
    q: '', lang: '', min: 2, sort: 'sets',
    onlyShared: false,       // matrix: hide reflexes that are in only one shown set
  };

  /* ── small helpers ─────────────────────────────────────────────────────── */

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  const SVG_NS = 'http://www.w3.org/2000/svg';
  function s(tag, attrs, ...kids) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    for (const kid of kids.flat(Infinity)) if (kid) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return el;
  }

  const pluralize = (n, one, many) => `${n} ${n === 1 ? one : (many || one + 's')}`;
  const cluster = n => model.clusters[n - 1];
  const reflexLabel = r => (r.lxf ? `${r.lx} » ${r.lxf}` : r.lx);

  function firstPfm(set) {
    const first = set.recons.length ? set.recons[0].pfm : '';
    return set.recons.length > 1 ? `${first} +${set.recons.length - 1}` : first;
  }

  function setTitle(set) {
    const forms = set.recons.map(r => `${r.pfm} [${r.rcn.trim().replace(/\s+/g, ' ')}]`).join('\n');
    return `Set ${set.id}${set.mel ? ' · ' + set.mel : ''}${set.melgloss ? ' · ' + set.melgloss : ''}\n${forms}`;
  }

  /* ── loading ───────────────────────────────────────────────────────────── */

  function setNavVisible(visible, count) {
    const li = document.getElementById('nav-overlaps');
    if (li) li.style.display = visible ? '' : 'none';
    const badge = document.getElementById('overlaps-badge');
    if (badge) badge.textContent = visible && count ? String(count) : '';
    const link = document.getElementById('tab-overlaps-nav');
    if (link) link.classList.toggle('disabled', !visible);
  }

  function clear() {
    runId = model = requested = null;
    built = false;
    Object.keys(els).forEach(k => delete els[k]);
    st.mode = 'reflexes'; st.view = 'matrix'; st.scope = 'cluster';
    st.reflex = st.cluster = st.focus = null;
    st.checked = []; st.q = ''; st.lang = ''; st.min = 2; st.sort = 'sets'; st.onlyShared = false;
    setNavVisible(false);
    const root = document.getElementById('overlaps-root');
    if (root) root.replaceChildren(h('p', { class: 'text-muted', text: 'Run a project to populate this tab.' }));
  }

  /* Called when a run has finished: fetch its overlaps and show the tab only
     when there are some. */
  function reset(id) {
    clear();
    if (!id) return Promise.resolve();
    runId = requested = id;
    return fetch(`/api/overlaps/${id}`)
      .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(data => {
        if (requested !== id) return;           // another run was loaded meanwhile
        model = data;
        const m = data.metrics;
        setNavVisible(m.clusters > 0, m.reflexes_in_multiple_sets);
        const pane = document.getElementById('tab-overlaps');
        if (pane && pane.classList.contains('active')) show();
      })
      .catch(() => { if (requested === id) setNavVisible(false); });
  }

  function show() {
    const root = document.getElementById('overlaps-root');
    if (!root) return;
    if (!model) {
      root.replaceChildren(h('p', { class: 'text-muted', text: 'Loading…' }));
      return;
    }
    if (!built) build(root);
  }

  /* ── structure ─────────────────────────────────────────────────────────── */

  function build(root) {
    built = true;
    const m = model.metrics;

    els.search = h('input', { type: 'search', class: 'form-control form-control-sm',
                              placeholder: 'form, gloss or id', 'aria-label': 'Search reflexes',
                              oninput: e => { st.q = e.target.value.trim().toLowerCase(); renderList(); } });
    els.lang = h('select', { class: 'custom-select custom-select-sm', 'aria-label': 'Language',
                             onchange: e => { st.lang = e.target.value; renderList(); } },
                 h('option', { value: '', text: 'all languages' }),
                 model.languages.map(l => h('option', { value: l, text: l })));
    els.min = h('select', { class: 'custom-select custom-select-sm', 'aria-label': 'Minimum',
                            onchange: e => { st.min = +e.target.value; renderList(); } });
    els.sort = h('select', { class: 'custom-select custom-select-sm', 'aria-label': 'Sort',
                             onchange: e => { st.sort = e.target.value; renderList(); } });
    els.modeBtns = ['reflexes', 'clusters'].map(mode =>
      h('button', { type: 'button', class: 'btn btn-outline-secondary', 'data-mode': mode,
                    text: mode === 'reflexes' ? 'Reflexes' : 'Clusters',
                    onclick: () => { st.mode = mode; syncControls(); renderList(); } }));
    els.count = h('div', { class: 'ov-count text-muted' });
    els.list = h('div', { class: 'ov-list', role: 'listbox', 'aria-label': 'Overlaps' });

    const sidebar = h('aside', { class: 'ov-sidebar' },
      h('div', { class: 'btn-group btn-group-sm ov-mode', role: 'group' }, els.modeBtns),
      els.search,
      h('div', { class: 'ov-filters' }, els.lang, els.min, els.sort),
      els.count,
      els.list);

    els.title = h('div', { class: 'ov-title' });
    els.tools = h('div', { class: 'ov-tools' });
    els.canvas = h('div', { class: 'ov-canvas' });
    els.detail = h('div', { class: 'ov-detail' });
    const main = h('section', { class: 'ov-main' },
      renderSummary(m), els.title, els.tools, els.canvas, els.detail);

    root.replaceChildren(h('div', { class: 'ov-layout' }, sidebar, main));
    root.addEventListener('click', onRcnClick);
    syncControls();
    renderList();
    renderMain();
  }

  function renderSummary(m) {
    return h('div', { class: 'ov-summary text-muted' },
      `${m.reflexes_in_multiple_sets} of ${m.reflexes} reflexes are in more than one set; ` +
      `${m.sets_overlapping} of ${m.sets} sets overlap another, in ${pluralize(m.clusters, 'cluster')} ` +
      `(largest: ${pluralize(m.largest_cluster_sets, 'set')}). `,
      h('span', { class: 'ov-legend' },
        Object.entries(model.cause_labels).map(([cause, label]) =>
          h('span', { class: `ov-key ov-cause-${cause}`, text: label }))));
  }

  function fillSelect(select, options, value) {
    select.replaceChildren(...options.map(([v, label]) => h('option', { value: v, text: label })));
    select.value = value;
  }

  function syncControls() {
    els.modeBtns.forEach(b => b.classList.toggle('active', b.dataset.mode === st.mode));
    if (st.mode === 'reflexes') {
      fillSelect(els.min, [[2, 'in 2+ sets'], [3, 'in 3+ sets'], [4, 'in 4+ sets']], st.min);
      fillSelect(els.sort, [['sets', 'most sets'], ['lang', 'language'], ['form', 'form']],
                 ['sets', 'lang', 'form'].includes(st.sort) ? st.sort : 'sets');
      els.lang.disabled = false;
    } else {
      fillSelect(els.min, [[2, '2+ sets'], [3, '3+ sets'], [4, '4+ sets'], [6, '6+ sets']], st.min);
      fillSelect(els.sort, [['size', 'most sets'], ['refl', 'most reflexes'], ['num', 'number']],
                 ['size', 'refl', 'num'].includes(st.sort) ? st.sort : 'size');
      els.lang.disabled = true;
    }
    st.min = +els.min.value;
    st.sort = els.sort.value;
  }

  /* ── sidebar ───────────────────────────────────────────────────────────── */

  function matches(r) {
    if (st.lang && r.lg !== st.lang) return false;
    if (!st.q) return true;
    return [r.lx, r.lxf, r.gl, r.id].some(v => v && v.toLowerCase().includes(st.q));
  }

  function clusterLabel(c) {
    const seen = [];
    for (const i of c.sets) {
      const set = model.sets[i];
      if (set.recons.length && !seen.includes(set.recons[0].pfm)) seen.push(set.recons[0].pfm);
    }
    return seen.slice(0, 3).join(' / ') + (seen.length > 3 ? ' …' : '');
  }

  function renderList() {
    const items = [];
    if (st.mode === 'reflexes') {
      let rows = model.reflexes.map((r, i) => [r, i]).filter(([r]) => r.sets.length >= st.min && matches(r));
      const langRank = l => model.languages.indexOf(l);
      const sorters = {
        sets: (a, b) => b[0].sets.length - a[0].sets.length || a[1] - b[1],
        lang: (a, b) => langRank(a[0].lg) - langRank(b[0].lg) || a[0].lx.localeCompare(b[0].lx),
        form: (a, b) => a[0].lx.localeCompare(b[0].lx) || a[0].lg.localeCompare(b[0].lg),
      };
      rows.sort(sorters[st.sort] || sorters.sets);
      els.count.textContent = pluralize(rows.length, 'reflex', 'reflexes');
      for (const [r, i] of rows) {
        items.push(h('button', { type: 'button', role: 'option',
                                 class: 'ov-item' + (i === st.reflex ? ' active' : ''),
                                 'aria-selected': i === st.reflex ? 'true' : 'false',
                                 title: `${r.lg} ${r.lx} “${r.gl}” ${r.id}`,
                                 onclick: () => selectReflex(i) },
          h('span', { class: 'ov-lg', text: r.lg }),
          h('span', { class: 'ov-item-form', text: reflexLabel(r) }),
          h('span', { class: 'ov-item-gl', text: r.gl }),
          h('span', { class: 'ov-n', title: `${r.sets.length} sets` },
            h('span', { class: 'ov-bar', style: `width:${Math.min(r.sets.length, 10) * 7}px` }),
            String(r.sets.length))));
      }
    } else {
      let rows = model.clusters.filter(c => c.sets.length >= st.min);
      const sorters = {
        size: (a, b) => b.sets.length - a.sets.length || a.n - b.n,
        refl: (a, b) => b.reflexes.length - a.reflexes.length || a.n - b.n,
        num: (a, b) => a.n - b.n,
      };
      rows = rows.slice().sort(sorters[st.sort] || sorters.size);
      els.count.textContent = pluralize(rows.length, 'cluster');
      for (const c of rows) {
        const mel = model.sets[c.sets[0]].melgloss.split(',')[0];
        items.push(h('button', { type: 'button', role: 'option',
                                 class: 'ov-item' + (c.n === st.cluster && st.reflex === null ? ' active' : ''),
                                 'aria-selected': c.n === st.cluster ? 'true' : 'false',
                                 onclick: () => selectCluster(c.n) },
          h('span', { class: 'ov-lg', text: `#${c.n}` }),
          h('span', { class: 'ov-item-form', text: clusterLabel(c) }),
          h('span', { class: 'ov-item-gl', text: mel }),
          h('span', { class: 'ov-n', title: `${c.sets.length} sets, ${c.reflexes.length} reflexes` },
            `${c.sets.length}·${c.reflexes.length}`)));
      }
    }
    if (!items.length) items.push(h('p', { class: 'text-muted ov-none', text: 'None match.' }));
    els.list.replaceChildren(...items);
    const active = els.list.querySelector('.ov-item.active');
    if (active && active.scrollIntoView) active.scrollIntoView({ block: 'nearest' });
  }

  /* ── selection ─────────────────────────────────────────────────────────── */

  function resetFocus() { st.focus = null; st.checked = []; }

  function selectReflex(i) {
    st.reflex = i;
    st.cluster = model.reflexes[i].cluster;
    st.scope = cluster(st.cluster).sets.length <= 8 ? 'cluster' : 'reflex';
    resetFocus();
    renderList();
    renderMain();
  }

  function selectCluster(n) {
    st.cluster = n;
    st.reflex = null;
    st.scope = 'cluster';
    resetFocus();
    renderList();
    renderMain();
  }

  function shownSets() {
    const c = cluster(st.cluster);
    if (st.reflex === null || st.scope === 'cluster') return c.sets;
    let keep = new Set(model.reflexes[st.reflex].sets);
    if (st.scope === 'neighbors') {
      const base = new Set(keep);
      for (const p of c.pairs) if (base.has(p.a) || base.has(p.b)) { keep.add(p.a); keep.add(p.b); }
    }
    return c.sets.filter(i => keep.has(i));
  }

  function shownReflexes(sets) {
    const inSets = new Set(sets);
    const c = cluster(st.cluster);
    let rows = c.reflexes.filter(i => model.reflexes[i].sets.some(x => inSets.has(x)));
    if (st.onlyShared) {
      rows = rows.filter(i => model.reflexes[i].sets.filter(x => inSets.has(x)).length > 1);
    }
    return rows;
  }

  function pairBetween(a, b) {
    return cluster(st.cluster).pairs.find(p => (p.a === a && p.b === b) || (p.a === b && p.b === a));
  }

  /* ── main area ─────────────────────────────────────────────────────────── */

  function renderMain() {
    if (st.cluster === null) {
      els.title.replaceChildren();
      els.tools.replaceChildren();
      els.canvas.replaceChildren(h('p', { class: 'text-muted ov-hint',
        text: 'Choose a reflex or a cluster on the left to see the sets it belongs to.' }));
      els.detail.replaceChildren();
      return;
    }
    const c = cluster(st.cluster);
    const sets = shownSets();
    st.checked = st.checked.filter(i => sets.includes(i));
    if (st.focus !== null && !sets.includes(st.focus)) st.focus = null;

    const r = st.reflex === null ? null : model.reflexes[st.reflex];
    els.title.replaceChildren(...[
      r ? h('span', {}, h('span', { class: 'ov-lg', text: r.lg }), ' ',
            h('strong', { text: reflexLabel(r) }), ` “${r.gl}” is in ${pluralize(r.sets.length, 'set')}. `)
        : null,
      h('span', { class: 'text-muted',
                  text: `Cluster ${c.n}: ${pluralize(c.sets.length, 'set')}, ${pluralize(c.reflexes.length, 'reflex', 'reflexes')}` +
                        (sets.length < c.sets.length ? `; showing ${sets.length}` : '') + '.' })
    ].filter(Boolean));

    renderTools(c, r);
    els.canvas.replaceChildren(st.view === 'graph' ? renderGraph(sets) : renderMatrix(sets));
    renderDetail(sets);
  }

  function segmented(options, current, onPick, label) {
    return h('div', { class: 'btn-group btn-group-sm', role: 'group', 'aria-label': label },
      options.map(([value, text]) =>
        h('button', { type: 'button', class: 'btn btn-outline-secondary' + (value === current ? ' active' : ''),
                      text, onclick: () => onPick(value) })));
  }

  function renderTools(c, r) {
    const tools = [segmented([['matrix', 'Matrix'], ['graph', 'Graph']], st.view,
                             v => { st.view = v; renderMain(); }, 'View')];
    if (r && c.sets.length > r.sets.length) {
      tools.push(segmented([['reflex', 'This reflex’s sets'], ['neighbors', '+ neighbours'], ['cluster', 'Whole cluster']],
                           st.scope, v => { st.scope = v; renderMain(); }, 'Scope'));
    }
    if (st.view === 'matrix') {
      tools.push(h('label', { class: 'ov-check' },
        h('input', { type: 'checkbox', checked: st.onlyShared ? true : null,
                     onchange: e => { st.onlyShared = e.target.checked; renderMain(); } }),
        ' only shared reflexes'));
    }
    els.tools.replaceChildren(...tools);
  }

  /* ── matrix ────────────────────────────────────────────────────────────── */

  function toggleChecked(i) {
    const at = st.checked.indexOf(i);
    if (at >= 0) st.checked.splice(at, 1); else st.checked.push(i);
    renderMain();
  }

  function renderMatrix(sets) {
    const rows = shownReflexes(sets);
    const members = new Map(sets.map(i => [i, new Set(model.sets[i].reflexes)]));
    const thead = h('tr', {}, h('th', { class: 'ov-corner' }, 'reflex'),
      sets.map(i => {
        const set = model.sets[i];
        return h('th', { class: 'ov-col' + (i === st.focus ? ' focus' : ''), title: setTitle(set) },
          h('label', { class: 'ov-tick', title: 'Tick two sets to compare them' },
            h('input', { type: 'checkbox', checked: st.checked.includes(i) ? true : null,
                         'aria-label': `Compare set ${set.id}`, onchange: () => toggleChecked(i) })),
          h('button', { type: 'button', class: 'ov-setid', text: set.id,
                        onclick: () => { st.focus = i; renderMain(); } }),
          h('div', { class: 'ov-pfm', text: firstPfm(set) }),
          h('div', { class: 'ov-mel', text: [set.mel, set.melgloss.split(',')[0]].filter(Boolean).join(' ') }));
      }));

    const body = [];
    let lastLang = null;
    for (const ri of rows) {
      const r = model.reflexes[ri];
      if (r.lg !== lastLang) {
        lastLang = r.lg;
        body.push(h('tr', { class: 'ov-langrow' }, h('th', { colspan: sets.length + 1, text: r.lg })));
      }
      const shown = sets.filter(i => members.get(i).has(ri));
      body.push(h('tr', { class: (shown.length > 1 ? 'ov-shared' : '') + (ri === st.reflex ? ' ov-selected' : '') },
        h('th', { class: 'ov-rowlabel', title: `${r.lg} ${reflexLabel(r)} “${r.gl}” ${r.id}` },
          h('button', { type: 'button', class: 'ov-rowbtn', onclick: () => selectReflex(ri) },
            h('span', { class: 'ov-form', text: reflexLabel(r) }), ' ',
            h('small', { class: 'ov-gl', text: r.gl }))),
        sets.map(i => h('td', { class: members.get(i).has(ri) ? 'ov-in' : '' },
                        members.get(i).has(ri) ? '●' : ''))));
    }

    const only = sets.map(i => {
      const others = new Set();
      sets.filter(j => j !== i).forEach(j => members.get(j).forEach(x => others.add(x)));
      return [...members.get(i)].filter(x => !others.has(x)).length;
    });
    const tfoot = [
      h('tr', { class: 'ov-foot' }, h('th', { text: 'reflexes' }),
        sets.map(i => h('td', { text: String(model.sets[i].reflexes.length) }))),
      h('tr', { class: 'ov-foot' }, h('th', { text: 'only in this set' }),
        only.map(n => h('td', { text: String(n) }))),
    ];
    return h('div', { class: 'ov-matrix-wrap' },
      h('table', { class: 'ov-matrix' }, h('thead', {}, thead), h('tbody', {}, body), h('tfoot', {}, tfoot)));
  }

  /* ── graph ─────────────────────────────────────────────────────────────── */

  /* A small force-directed layout, deterministic (starts on a circle). */
  function layout(count, edges, width, height) {
    const pos = Array.from({ length: count }, (_, i) => {
      const a = (2 * Math.PI * i) / Math.max(count, 1);
      return { x: width / 2 + Math.cos(a) * width / 3, y: height / 2 + Math.sin(a) * height / 3, dx: 0, dy: 0 };
    });
    const k = Math.sqrt((width * height) / Math.max(count, 1)) * 0.75;
    for (let step = 0; step < 300; step++) {
      for (const p of pos) { p.dx = 0; p.dy = 0; }
      for (let i = 0; i < count; i++) for (let j = i + 1; j < count; j++) {
        let dx = pos[i].x - pos[j].x, dy = pos[i].y - pos[j].y;
        const d = Math.max(Math.hypot(dx, dy), 0.01), f = (k * k) / d;
        dx /= d; dy /= d;
        pos[i].dx += dx * f; pos[i].dy += dy * f; pos[j].dx -= dx * f; pos[j].dy -= dy * f;
      }
      for (const [a, b, w] of edges) {
        let dx = pos[a].x - pos[b].x, dy = pos[a].y - pos[b].y;
        const d = Math.max(Math.hypot(dx, dy), 0.01), f = (d * d) / k * (0.6 + 0.2 * w);
        dx /= d; dy /= d;
        pos[a].dx -= dx * f; pos[a].dy -= dy * f; pos[b].dx += dx * f; pos[b].dy += dy * f;
      }
      const cool = 1 - step / 300;
      for (const p of pos) {
        p.dx += (width / 2 - p.x) * 0.05; p.dy += (height / 2 - p.y) * 0.05;
        const d = Math.max(Math.hypot(p.dx, p.dy), 0.01), cap = 14 * cool + 0.5;
        p.x += (p.dx / d) * Math.min(d, cap); p.y += (p.dy / d) * Math.min(d, cap);
        p.x = Math.min(width - 40, Math.max(40, p.x)); p.y = Math.min(height - 28, Math.max(28, p.y));
      }
    }
    return pos;
  }

  function renderGraph(sets) {
    const width = Math.max(560, Math.min(980, els.canvas.clientWidth || 760));
    const height = Math.max(300, Math.min(560, 150 + sets.length * 28));
    const index = new Map(sets.map((i, n) => [i, n]));
    const pairs = cluster(st.cluster).pairs.filter(p => index.has(p.a) && index.has(p.b));
    const pos = layout(sets.length, pairs.map(p => [index.get(p.a), index.get(p.b), Math.min(p.shared.length, 4)]),
                       width, height);

    const svg = s('svg', { class: 'ov-graph', viewBox: `0 0 ${width} ${height}`, width, height,
                           role: 'img', 'aria-label': 'Graph of overlapping sets' });
    for (const p of pairs) {
      const a = pos[index.get(p.a)], b = pos[index.get(p.b)];
      svg.append(s('line', { class: `ov-edge ov-cause-${p.cause}`, x1: a.x, y1: a.y, x2: b.x, y2: b.y,
                             'stroke-width': 1.5 + Math.min(p.shared.length, 8) }));
      svg.append(s('text', { class: 'ov-edge-n', x: (a.x + b.x) / 2, y: (b.y + a.y) / 2 - 3, 'text-anchor': 'middle' },
                   String(p.shared.length)));
    }
    sets.forEach((i, n) => {
      const set = model.sets[i];
      const radius = 9 + 3.2 * Math.sqrt(set.reflexes.length);
      const g = s('g', { class: 'ov-node' + (i === st.focus ? ' focus' : '') + (st.checked.includes(i) ? ' checked' : ''),
                         transform: `translate(${pos[n].x},${pos[n].y})`, tabindex: 0, role: 'button',
                         'aria-label': `Set ${set.id}` });
      g.append(s('title', {}, setTitle(set)));
      g.append(s('circle', { r: radius }));
      g.append(s('text', { class: 'ov-node-id', y: 4, 'text-anchor': 'middle' }, set.id));
      g.append(s('text', { class: 'ov-node-pfm', y: radius + 12, 'text-anchor': 'middle' }, firstPfm(set)));
      g.addEventListener('click', e => { if (e.shiftKey) toggleChecked(i); else { st.focus = i; renderMain(); } });
      g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); st.focus = i; renderMain(); } });
      svg.append(g);
    });
    return h('div', { class: 'ov-graph-wrap' }, svg,
             h('p', { class: 'text-muted ov-graph-hint',
                      text: 'Circles are sets (size = reflexes); a line joins sets sharing reflexes, labelled with how many. ' +
                            'Click a set for details; shift-click two to compare.' }));
  }

  /* ── detail ────────────────────────────────────────────────────────────── */

  function reconList(set) {
    return h('ul', { class: 'ov-recons' }, set.recons.map(r =>
      h('li', {}, h('span', { class: 'ov-pfm-big', text: r.pfm }), ' ',
        h('small', { class: 'text-muted' }, '[', rcnLinks(r.rcn), ']'))));
  }

  function rcnLinks(text) {
    const out = [];
    (text || '').trim().split(/\s+/).filter(Boolean).forEach((id, n) => {
      if (n) out.push(' ');
      out.push(h('a', { class: 'rcn-link', href: '#', 'data-corr-id': id, text: id }));
    });
    return out;
  }

  function memberTable(set, shownSets) {
    const rows = set.reflexes.map(ri => model.reflexes[ri]).map((r, n) => [r, set.reflexes[n]]);
    rows.sort((a, b) => model.languages.indexOf(a[0].lg) - model.languages.indexOf(b[0].lg)
                        || a[0].lx.localeCompare(b[0].lx));
    return h('table', { class: 'ov-members' }, h('tbody', {}, rows.map(([r, ri]) => {
      const others = r.sets.filter(x => x !== model.sets.indexOf(set));
      return h('tr', {},
        h('td', {}, h('span', { class: 'ov-lg', text: r.lg })),
        h('td', { class: 'ov-form', text: reflexLabel(r) }),
        h('td', { class: 'ov-gl', text: r.gl }),
        h('td', { class: 'ov-also' }, others.length ? ['also in ', others.map((x, n) => [
          n ? ', ' : null,
          h('button', { type: 'button', class: 'ov-link', text: model.sets[x].id,
                        onclick: () => { if (!shownSets.includes(x)) st.scope = 'cluster'; st.focus = x; renderMain(); } })]
        )] : ''));
    })));
  }

  function setCard(i, shownSets) {
    const set = model.sets[i];
    return h('div', { class: 'ov-card' },
      h('div', { class: 'ov-card-head' },
        h('strong', { text: `Set ${set.id}` }),
        h('span', { class: 'text-muted', text: [set.mel, set.melgloss].filter(Boolean).join(' · ') }),
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary', text: 'Show in Sets tab',
                      onclick: () => showInSets(set.id) })),
      reconList(set),
      memberTable(set, shownSets));
  }

  function diffCard(a, b) {
    const A = model.sets[a], B = model.sets[b];
    const inA = new Set(A.reflexes), inB = new Set(B.reflexes);
    const col = (title, ids) => h('div', { class: 'ov-diffcol' }, h('h6', { text: `${title} (${ids.length})` }),
      ids.map(ri => { const r = model.reflexes[ri];
        return h('div', { class: 'ov-diffitem' }, h('span', { class: 'ov-lg', text: r.lg }), ' ',
                 h('span', { class: 'ov-form', text: reflexLabel(r) }), ' ', h('small', { class: 'ov-gl', text: r.gl })); }));
    const pair = pairBetween(a, b);
    const same = (x, y) => (x === y ? x : `${x || '—'} vs ${y || '—'}`);
    return h('div', { class: 'ov-card' },
      h('div', { class: 'ov-card-head' }, h('strong', { text: `Set ${A.id} compared with set ${B.id}` }),
        pair ? h('span', { class: `ov-key ov-cause-${pair.cause}`, text: model.cause_labels[pair.cause] })
             : h('span', { class: 'text-muted', text: 'no shared reflex' })),
      h('div', { class: 'ov-diffmeta' },
        h('div', {}, h('b', { text: 'Reconstructions: ' }), A.recons.map(r => r.pfm).join(', '), '  vs  ',
          B.recons.map(r => r.pfm).join(', ')),
        h('div', {}, h('b', { text: 'MEL: ' }), same([A.mel, A.melgloss].filter(Boolean).join(' '),
                                                    [B.mel, B.melgloss].filter(Boolean).join(' '))) ),
      h('div', { class: 'ov-diff' },
        col(`only in ${A.id}`, A.reflexes.filter(x => !inB.has(x))),
        col('in both', A.reflexes.filter(x => inB.has(x))),
        col(`only in ${B.id}`, B.reflexes.filter(x => !inA.has(x)))));
  }

  function renderDetail(sets) {
    let content;
    if (st.checked.length === 2) content = diffCard(st.checked[0], st.checked[1]);
    else if (st.focus !== null) content = setCard(st.focus, sets);
    else content = h('p', { class: 'text-muted ov-hint',
      text: 'Click a set’s number for its details, or tick two sets to see how they differ.' });
    els.detail.replaceChildren(...[
      st.checked.length > 2 ? h('p', { class: 'text-muted', text: 'Tick exactly two sets to compare them.' }) : null,
      content].filter(Boolean));
  }

  /* ── links to other tabs ───────────────────────────────────────────────── */

  function showInSets(setId) {
    activateTab('tab-sets');
    const cell = document.querySelector(`#sets-content [data-set-num="${CSS.escape(setId)}"]`);
    if (!cell) return;
    const row = cell.closest('tr') || cell;
    row.scrollIntoView({ behavior: 'smooth', block: 'center' });
    row.classList.add('ov-flash');
    setTimeout(() => row.classList.remove('ov-flash'), 2000);
  }

  function onRcnClick(e) {
    const link = e.target.closest('a.rcn-link');
    if (!link) return;
    e.preventDefault();
    activateTab('tab-parameters');
    scrollToTocCorr(link.dataset.corrId, document.getElementById('parameters-view-content'));
  }

  return { reset, clear, show };
})();
