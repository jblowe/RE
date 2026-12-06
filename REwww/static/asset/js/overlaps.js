/* Overlaps tab: cognate sets that share reflexes.
 *
 * Built from /api/overlaps/<run> (src/overlaps.py: view_model). A reflex
 * "overlaps" when it is in more than one set; a cluster is a chain of sets
 * linked by shared reflexes. Left, a sidebar lists the overlapping reflexes (or
 * the clusters). Right, the selected cluster is drawn as a matrix (reflexes by
 * sets), as a graph of sets or as an Euler diagram of two to ten of its sets
 * with the reflexes written in its regions (laid out by overlaps.py, through
 * /api/overlaps/euler, so REgtk draws the same one), with a panel for the
 * details of a set, the differences between two ticked sets, or the reflexes
 * of a region.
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
    view: 'matrix',          // main: 'matrix' | 'graph' | 'venn' (the Euler diagram)
    scope: 'cluster',        // when a reflex is selected: 'reflex' | 'neighbors' | 'cluster'
    reflex: null,            // selected reflex (index into model.reflexes)
    cluster: null,           // selected cluster (number, 1-based)
    focus: null,             // set shown in the detail panel (index into model.sets)
    checked: [],             // ticked sets, in the order ticked
    q: '', lang: '', min: 2, sort: 'sets',
    onlyShared: false,       // matrix: hide reflexes that are in only one shown set
    venn: [],                // Euler: the sets drawn (2 to EULER_MAX), in the order chosen
    vennFor: null,           // Euler: the cluster, reflex and sets shown venn was chosen for
    vennRegion: null,        // Euler: the sets compared (a mask: a region clicked, or names shift-clicked)
    vennGlosses: true,       // Euler: the reflexes drawn listed beside it with their meanings
    eulerKey: null,          // Euler: the layout request of the diagram wanted now
    draft: null,             // a merge being prepared: {sets: [set indexes], mel, note}
    saved: null,             // the merge just recorded: {id, file, existed}
    merge: null,             // sidebar 'merges': the decision shown (its id)
    note: '',                // what the last run changed of what is shown (see restore)
  };
  let carried = null;        // what was shown when a run started, to show again after it (see keep)
  let decisions = [];        // the project's merge decisions, with their status for this run
  let decisionsFile = '';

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

  // 'play, jouer': a set's (or a cluster's) meaning, its reflexes' glosses the
  // commonest first, not its MEL's (as morphology.meaning_text: '; ' between
  // them where one has a comma).
  function meaningText(glosses, most = 2) {
    const shown = (glosses || []).slice(0, most);
    const between = shown.some(g => g.includes(',')) ? '; ' : ', ';
    return shown.join(between) + ((glosses || []).length > most ? between + '…' : '');
  }

  // A set's meaning with its MEL's id: 'play, jouer · m0125'.
  const meaningAndMel = set => [meaningText(set.meaning), set.mel].filter(Boolean).join(' · ');

  const cluster = n => model.clusters[n - 1];
  const reflexLabel = r => (r.lxf ? `${r.lx} » ${r.lxf}` : r.lx);

  // A set's (first) reconstruction, with the correspondence ids that tell it
  // from the other sets of its cluster with the same one (view_model's tag).
  function firstPfm(set) {
    const first = set.recons.length ? set.recons[0].pfm : '';
    return first + (set.tag ? ` [${set.tag}]` : '') + (set.recons.length > 1 ? ` +${set.recons.length - 1}` : '');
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
    closePop();
    const root = document.getElementById('overlaps-root');
    // a run starting: what is shown is kept, to be shown again with the new
    // run's sets, and stays in view (dimmed) until they come (reset clears
    // again when they do)
    const stale = !!(root && ((model && built) || root.classList.contains('ov-stale')));
    if (model) carried = keep();
    runId = model = requested = null;
    built = false;
    Object.keys(els).forEach(k => delete els[k]);
    st.mode = 'reflexes'; st.view = 'matrix'; st.scope = 'cluster';
    st.reflex = st.cluster = st.focus = null;
    st.checked = []; st.q = ''; st.lang = ''; st.min = 2; st.sort = 'sets'; st.onlyShared = false;
    st.venn = []; st.vennFor = st.vennRegion = null;
    st.draft = st.saved = st.merge = null;
    decisions = []; decisionsFile = '';
    st.note = '';
    if (stale) {
      root.classList.add('ov-stale');
      if (!root.querySelector('.ov-stale-note')) {
        root.prepend(h('p', { class: 'ov-stale-note text-muted', text: 'From the last run: updated when a run finishes.' }));
      }
      return;
    }
    setNavVisible(false);
    if (root) root.replaceChildren(h('p', { class: 'text-muted', text: 'Run a project to populate this tab.' }));
  }

  /* ── across runs ───────────────────────────────────────────────────────── */

  const reflexKey = r => `${r.lg}\t${r.lx}\t${r.gl}`;
  // what a set is, across runs: its reconstructions with their ids, its MEL
  const setSignature = set => set.recons.map(r => `${r.pfm} ${(r.rcn || '').trim().split(/\s+/).join(' ')}`).sort().join('|') +
                              `#${set.mel}`;

  // What is shown, to show it again after a run: the reflex chosen (by its
  // language, form and gloss), the cluster (its reflexes), the sets drawn,
  // compared and focused (their signatures and reflexes), the view and filters.
  function keep() {
    const identity = i => ({ signature: setSignature(model.sets[i]),
                             reflexes: new Set(model.sets[i].reflexes.map(ri => reflexKey(model.reflexes[ri]))) });
    const kept = { mode: st.mode, view: st.view, scope: st.scope, q: st.q, lang: st.lang, min: st.min, sort: st.sort,
                   onlyShared: st.onlyShared, vennGlosses: st.vennGlosses, reflex: null, cluster: null, venn: [], compared: [], focus: null };
    if (st.reflex !== null) {
      const r = model.reflexes[st.reflex];
      Object.assign(kept, { reflex: reflexKey(r), was: r.sets.length, label: `${r.lg} ${r.lx} “${r.gl}”` });
    }
    if (st.cluster !== null) {
      const c = cluster(st.cluster);
      kept.cluster = new Set(c.reflexes.map(ri => reflexKey(model.reflexes[ri])));
      kept.sets = c.sets.length;
      if (st.vennFor === `${st.cluster}|${st.reflex}|${shownSets().join(',')}`) {   // drawn for what is shown
        kept.venn = st.venn.map(identity);
        kept.compared = st.venn.filter((_, b) => (st.vennRegion || 0) >> b & 1).map(identity);
      }
      if (st.focus !== null) kept.focus = identity(st.focus);
    }
    return kept;
  }

  // Show again what keep kept, in the new run's sets: the same reflex if it
  // is still in more than one set, else the cluster with most of the old
  // one's reflexes; each set drawn, compared or focused found by its
  // signature, else as the set sharing most of its reflexes (half at least);
  // and a note of what changed (as REgtk's Overlapping Sets window does).
  function restore(kept) {
    Object.assign(st, { mode: kept.mode, view: kept.view, q: kept.q, min: kept.min, sort: kept.sort,
                        onlyShared: kept.onlyShared, vennGlosses: kept.vennGlosses,
                        lang: model.languages.includes(kept.lang) ? kept.lang : '' });
    const index = new Map(model.reflexes.map((r, i) => [reflexKey(r), i]));
    const ri = kept.reflex !== null ? index.get(kept.reflex) : undefined;
    st.note = '';
    if (ri !== undefined && model.reflexes[ri].sets.length > 1) {
      st.reflex = ri;
      st.cluster = model.reflexes[ri].cluster;
      st.scope = kept.scope;
      if (model.reflexes[ri].sets.length !== kept.was) st.note = `Before this run it was in ${kept.was}.`;
    } else if (kept.cluster) {
      let best = 0;
      for (const c of model.clusters) {
        const shared = c.reflexes.filter(x => kept.cluster.has(reflexKey(model.reflexes[x]))).length;
        if (shared > best) { best = shared; st.cluster = c.n; }
      }
      st.scope = 'cluster';
      if (kept.reflex !== null) {
        const now = ri === undefined ? 1 : model.reflexes[ri].sets.length;
        st.note = `${kept.label} is in ${now === 1 ? 'one set' : `${now} sets`} now; before this run it was in ${kept.was}.`;
      } else if (st.cluster !== null && cluster(st.cluster).sets.length !== kept.sets) {
        st.note = `Before this run it had ${kept.sets} sets.`;
      }
    }
    if (st.cluster === null) return;
    const sets = shownSets();
    const find = (identity, taken) => {
      const same = sets.find(i => !taken.includes(i) && setSignature(model.sets[i]) === identity.signature);
      if (same !== undefined) return same;
      let best = null, score = 0;
      for (const i of sets) {
        if (taken.includes(i)) continue;
        const keys = model.sets[i].reflexes.map(x => reflexKey(model.reflexes[x]));
        const shared = keys.filter(k => identity.reflexes.has(k)).length;
        const ratio = shared / (identity.reflexes.size + keys.length - shared);
        if (ratio > score) { score = ratio; best = i; }
      }
      return score >= 0.5 ? best : null;
    };
    const venn = [];
    for (const identity of kept.venn) {
      const i = find(identity, venn);
      if (i !== null) venn.push(i);
    }
    if (venn.length >= 2) {                // else vennSets chooses them, as for a reflex chosen
      st.venn = venn.slice(0, EULER_MAX);
      st.vennFor = `${st.cluster}|${st.reflex}|${sets.join(',')}`;
      const compared = new Set(kept.compared.map(identity => find(identity, [])));
      st.vennRegion = st.venn.reduce((mask, i, b) => (compared.has(i) ? mask | 1 << b : mask), 0) || null;
    }
    if (kept.focus) st.focus = find(kept.focus, []);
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
        if (carried) restore(carried);
        carried = null;
        loadDecisions();
        const m = data.metrics;
        setNavVisible(m.clusters > 0, m.reflexes_in_multiple_sets);
        const pane = document.getElementById('tab-overlaps');
        if (pane && pane.classList.contains('active')) show();
        else unstale();       // drawn again when the tab is shown
      })
      .catch(() => { if (requested === id) { setNavVisible(false); unstale(); } });
  }

  /* The project's merge decisions, each with its status for this run. */
  function loadDecisions() {
    const id = runId;
    return fetch(`/api/overlaps/${id}/merges`)
      .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(data => {
        if (runId !== id) return;
        decisions = data.merges;
        decisionsFile = data.file;
        if (built) { syncControls(); if (st.mode === 'merges') renderList(); }
      })
      .catch(() => {});
  }

  function show() {
    const root = document.getElementById('overlaps-root');
    if (!root) return;
    if (!model) {
      if (!root.classList.contains('ov-stale')) root.replaceChildren(h('p', { class: 'text-muted', text: 'Loading…' }));
      return;
    }
    if (!built) build(root);
  }

  // The last run's overlaps, kept in view while a run was under way, go.
  function unstale() {
    const root = document.getElementById('overlaps-root');
    if (!root || !root.classList.contains('ov-stale')) return;
    root.classList.remove('ov-stale');
    if (!built) root.replaceChildren(h('p', { class: 'text-muted', text: model ? 'Loading…' : 'Run a project to populate this tab.' }));
  }

  /* ── structure ─────────────────────────────────────────────────────────── */

  function build(root) {
    built = true;
    const m = model.metrics;

    els.search = h('input', { type: 'search', class: 'form-control form-control-sm',
                              placeholder: 'form, gloss or id', 'aria-label': 'Search reflexes',
                              value: st.q, oninput: e => { st.q = e.target.value; renderList(); } });
    els.lang = h('select', { class: 'custom-select custom-select-sm', 'aria-label': 'Language',
                             onchange: e => { st.lang = e.target.value; renderList(); } },
                 h('option', { value: '', text: 'all languages' }),
                 model.languages.map(l => h('option', { value: l, text: l, selected: l === st.lang })));
    els.min = h('select', { class: 'custom-select custom-select-sm', 'aria-label': 'Minimum',
                            onchange: e => { st.min = +e.target.value; renderList(); } });
    els.sort = h('select', { class: 'custom-select custom-select-sm', 'aria-label': 'Sort',
                             onchange: e => { st.sort = e.target.value; renderList(); } });
    els.modeBtns = ['reflexes', 'clusters', 'merges'].map(mode =>
      h('button', { type: 'button', class: 'btn btn-outline-secondary', 'data-mode': mode,
                    onclick: () => { st.mode = mode; syncControls(); renderList(); renderMain(); } }));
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
    els.split = h('div', { class: 're-splitter re-splitter-row', role: 'separator',
                           'aria-orientation': 'horizontal',
                           title: 'Drag to resize (double-click to reset)' });
    const main = h('section', { class: 'ov-main' },
      renderSummary(m), els.title, els.tools, els.canvas, els.split, els.detail);

    root.classList.remove('ov-stale');
    root.replaceChildren(h('div', { class: 'ov-layout' }, sidebar, main));
    root.addEventListener('click', onRcnClick);
    setupSplitter(els.split, els.canvas, els.detail);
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
    els.modeBtns.forEach(b => {
      b.classList.toggle('active', b.dataset.mode === st.mode);
      b.textContent = { reflexes: 'Reflexes', clusters: 'Clusters',
                        merges: decisions.length ? `Merges (${decisions.length})` : 'Merges' }[b.dataset.mode];
    });
    const merging = st.mode === 'merges';
    els.search.disabled = merging;
    els.min.disabled = merging;
    els.sort.disabled = merging;
    if (merging) { els.lang.disabled = true; return; }
    els.min.disabled = false; els.sort.disabled = false;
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

  /* Vertical splitter between the matrix/graph and the details. The two panes
     share the space under the header in proportion; the proportion is kept in
     localStorage (same convention as the other panes) and a double-click
     restores the default. */
  const SPLIT_KEY = 're-split:overlaps-main:row';
  const SPLIT_MIN = 80;                                   // px, smallest pane

  function setupSplitter(handle, top, bottom) {
    const store = {
      get() { try { return JSON.parse(localStorage.getItem(SPLIT_KEY)); } catch (e) { return null; } },
      set(v) { try { localStorage.setItem(SPLIT_KEY, JSON.stringify(v)); } catch (e) { /* no storage */ } },
      del() { try { localStorage.removeItem(SPLIT_KEY); } catch (e) { /* no storage */ } },
    };
    const apply = ratio => {
      top.style.flex = `${ratio} 1 0`;
      bottom.style.flex = `${1 - ratio} 1 0`;
    };
    const saved = store.get();
    if (typeof saved === 'number' && saved > 0.05 && saved < 0.95) apply(saved);

    handle.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      const a0 = top.getBoundingClientRect().height;
      const total = a0 + bottom.getBoundingClientRect().height;
      if (total <= 2 * SPLIT_MIN) return;                 // tab not visible, or too small
      e.preventDefault();
      handle.setPointerCapture(e.pointerId);
      handle.classList.add('dragging');
      document.body.classList.add('re-splitting', 're-splitting-row');
      const start = e.clientY;
      let ratio = a0 / total;
      const move = ev => {
        const a = Math.max(SPLIT_MIN, Math.min(total - SPLIT_MIN, a0 + ev.clientY - start));
        ratio = a / total;
        apply(ratio);
      };
      const done = () => {
        handle.removeEventListener('pointermove', move);
        handle.removeEventListener('pointerup', done);
        handle.removeEventListener('pointercancel', done);
        handle.classList.remove('dragging');
        document.body.classList.remove('re-splitting', 're-splitting-row');
        store.set(ratio);
      };
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', done);
      handle.addEventListener('pointercancel', done);
    });
    handle.addEventListener('dblclick', () => {
      top.style.flex = '';
      bottom.style.flex = '';
      store.del();
    });
  }

  /* ── sidebar ───────────────────────────────────────────────────────────── */

  function matches(r) {
    if (st.lang && r.lg !== st.lang) return false;
    const q = st.q.trim().toLowerCase();
    if (!q) return true;
    return [r.lx, r.lxf, r.gl, r.id].some(v => v && v.toLowerCase().includes(q));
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
    if (st.mode === 'merges') { renderMergeList(); return; }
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
                                 'data-lex': r.id,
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
        const meaning = meaningText(c.meaning);
        items.push(h('button', { type: 'button', role: 'option',
                                 class: 'ov-item' + (c.n === st.cluster && st.reflex === null ? ' active' : ''),
                                 'aria-selected': c.n === st.cluster ? 'true' : 'false',
                                 onclick: () => selectCluster(c.n) },
          h('span', { class: 'ov-lg', text: `#${c.n}` }),
          h('span', { class: 'ov-item-form', text: clusterLabel(c) }),
          h('span', { class: 'ov-item-gl', text: meaning }),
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
    st.note = '';
    st.reflex = i;
    st.cluster = model.reflexes[i].cluster;
    st.scope = cluster(st.cluster).sets.length <= 8 ? 'cluster' : 'reflex';
    resetFocus();
    renderList();
    renderMain();
  }

  function selectCluster(n) {
    st.note = '';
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
    closePop();
    const merging = st.mode === 'merges';
    els.detail.style.display = els.split.style.display = merging ? 'none' : '';
    if (merging) { renderMergesMain(); return; }
    if (st.cluster === null) {
      els.title.replaceChildren(...(st.note ? [h('span', { class: 'ov-note', text: st.note })] : []));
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
    const note = st.note ? h('span', { class: 'ov-note', text: `${st.note} ` }) : null;
    els.title.replaceChildren(...[
      r ? h('span', {}, h('span', { class: 'ov-lg', text: r.lg }), ' ',
            h('strong', { text: reflexLabel(r) }), ` “${r.gl}” is in ${pluralize(r.sets.length, 'set')}. `)
        : null,
      note,
      h('span', { class: 'text-muted',
                  text: `Cluster ${c.n}: ${pluralize(c.sets.length, 'set')}, ${pluralize(c.reflexes.length, 'reflex', 'reflexes')}` +
                        (sets.length < c.sets.length ? `; showing ${sets.length}` : '') + '.' })
    ].filter(Boolean));

    renderTools(c, r);
    els.canvas.replaceChildren(st.view === 'graph' ? renderGraph(sets)
                               : st.view === 'venn' ? renderVenn(sets) : renderMatrix(sets));
    renderDetail(sets);
  }

  function segmented(options, current, onPick, label) {
    return h('div', { class: 'btn-group btn-group-sm', role: 'group', 'aria-label': label },
      options.map(([value, text]) =>
        h('button', { type: 'button', class: 'btn btn-outline-secondary' + (value === current ? ' active' : ''),
                      text, onclick: () => onPick(value) })));
  }

  function renderTools(c, r) {
    const views = [['matrix', 'Matrix'], ['graph', 'Graph'], ['venn', 'Euler']];
    const tools = [segmented(views, st.view, v => { st.view = v; renderMain(); }, 'View')];
    if (r && c.sets.length > r.sets.length) {
      tools.push(segmented([['reflex', 'This reflex’s sets'], ['neighbors', '+ neighbours'], ['cluster', 'Whole cluster']],
                           st.scope, v => { st.scope = v; renderMain(); }, 'Scope'));
    }
    if (st.checked.length >= 2) {
      tools.push(h('button', { type: 'button', class: 'btn btn-sm btn-primary',
                               text: `Merge ${st.checked.length} sets…`,
                               onclick: () => { st.draft = { sets: st.checked.slice(), mel: '', note: '' };
                                                st.saved = null; renderDetail(shownSets()); els.detail.scrollTop = 0; } }));
    }
    if (st.view === 'matrix') {
      tools.push(h('label', { class: 'ov-check' },
        h('input', { type: 'checkbox', checked: st.onlyShared ? true : null,
                     onchange: e => { st.onlyShared = e.target.checked; renderMain(); } }),
        ' only shared reflexes'));
    }
    if (st.view === 'venn') {
      tools.push(h('label', { class: 'ov-check',
                              title: 'List the reflexes drawn with their meanings beside the diagram, region by region (as Lowe and Mazaudon 1994 do)' },
        h('input', { type: 'checkbox', checked: st.vennGlosses ? true : null,
                     onchange: e => { st.vennGlosses = e.target.checked; renderMain(); } }),
        ' glosses'));
    }
    tools.push(helpButton());
    els.tools.replaceChildren(...tools);
  }

  // How to read the tab: behind a ? button, not always taking room.
  const HELP = [
    ['', 'A reflex is in several sets when their reconstructions or their meanings (MELs) differ. On the left, ' +
         'the reflexes in more than one set, or the clusters (chains of sets sharing reflexes); on the right, the ' +
         'sets of the one chosen.'],
    ['Matrix', 'a column per set, a row per reflex. Click a set’s number for its details; tick two sets to see ' +
               'how they differ, or more to merge them.'],
    ['Graph', 'circles are sets (size: reflexes); a line joins sets sharing reflexes, labelled with how many. ' +
              'Click a set for its details; shift-click two to compare them.'],
    ['Euler', 'a circle per set; each region has the reflexes in exactly those sets, and the list beside the ' +
              'diagram gives their meanings, region by region (the squares: the sets the region is in). Click a ' +
              'region, or its row in the list, to see what keeps its sets apart; click a set’s name for its MEL and ' +
              'correspondences, and shift-click names to compare those sets. Hover a word for its meaning and the ' +
              'sets it is in that are not drawn.'],
  ];
  let helpListening = false;
  function helpButton() {
    if (!helpListening) {           // closed by a click elsewhere, or Escape
      helpListening = true;
      const close = e => {
        const open = document.querySelector('.ov-help[open]');
        if (open && (e.type === 'keydown' ? e.key === 'Escape' : !open.contains(e.target))) open.removeAttribute('open');
      };
      document.addEventListener('mousedown', close, true);
      document.addEventListener('keydown', close, true);
    }
    return h('details', { class: 'ov-help' },
      h('summary', { class: 'btn btn-sm btn-outline-secondary', title: 'How to read this tab', 'aria-label': 'Help', text: '?' }),
      h('div', { class: 'ov-card ov-help-body' },
        HELP.map(([head, text]) => h('p', {}, head ? h('b', { text: `${head}: ` }) : null, text))));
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
          set.merged ? h('span', { class: 'ov-merged', title: `Made by merging sets (merge ${set.merged.id})`, text: ' ⧉' }) : null,
          h('div', { class: 'ov-pfm', text: firstPfm(set) }),
          h('div', { class: 'ov-mel', text: meaningAndMel(set) }));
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
        h('th', { class: 'ov-rowlabel', 'data-lex': r.id },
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
    return h('div', { class: 'ov-graph-wrap' }, svg);          // how to read it: the ? button (HELP)
  }

  /* ── Euler diagram ─────────────────────────────────────────────────────── */

  // The circles, and the room each region has for its words, come from
  // overlaps.euler_layout (POST /api/overlaps/euler, given the sizes of the
  // words as drawn here), which REgtk draws from too. Only the combinations
  // of sets that have reflexes are drawn; with up to four sets, if one cannot
  // be, the layout is the Venn diagram (kind 'venn').
  const EULER_MAX = 10;
  const eulerCache = new Map();   // request (JSON) -> layout, or {error}

  // The layout for a request: from the cache, or null while it is asked for
  // (the pane is drawn again when it comes, if it is still wanted).
  function eulerLayout(body) {
    const key = JSON.stringify(body);
    if (eulerCache.has(key)) return eulerCache.get(key);
    eulerCache.set(key, null);
    postJson('/api/overlaps/euler', body)
      .then(layout => layout, err => ({ error: err.message || String(err) }))
      .then(result => {
        eulerCache.set(key, result);
        while (eulerCache.size > 100) eulerCache.delete(eulerCache.keys().next().value);
        if (st.view === 'venn' && st.eulerKey === key) renderMain();
      });
    return null;
  }

  // The sets drawn: chosen with the check boxes; at first the selected
  // reflex's sets, if two to EULER_MAX, else the first EULER_MAX shown.
  function vennSets(sets) {
    const key = `${st.cluster}|${st.reflex}|${sets.join(',')}`;
    if (st.vennFor !== key) {
      st.vennFor = key;
      const own = st.reflex === null ? [] : sets.filter(i => model.reflexes[st.reflex].sets.includes(i));
      st.venn = (own.length >= 2 && own.length <= EULER_MAX ? own : sets).slice(0, EULER_MAX);
      st.vennRegion = null;
    }
    return st.venn;
  }

  function toggleVenn(i) {
    const at = st.venn.indexOf(i);
    if (at >= 0) st.venn.splice(at, 1);
    else { st.venn.push(i); if (st.venn.length > EULER_MAX) st.venn.shift(); }
    st.vennRegion = null;
    renderMain();
  }

  // A set as the diagram names it: its (first) reconstruction (with the
  // correspondence ids that tell it apart); if another set shown still has
  // the same name (the same correspondences, another MEL), the first of its
  // reflexes' glosses the others' lack, else its MEL, else its number.
  function vennName(i, sets) {
    const own = firstPfm(model.sets[i]);
    const alike = sets.filter(x => x !== i && firstPfm(model.sets[x]) === own);
    if (!alike.length) return own;
    const glosses = x => model.sets[x].meaning || [];
    const others = new Set(alike.flatMap(glosses));
    const gloss = glosses(i).find(g => !others.has(g));
    if (gloss) return `${own} (${gloss})`;
    const mel = model.sets[i].mel;
    return mel && alike.every(x => model.sets[x].mel !== mel) ? `${own} (${mel})` : `${own} (set ${model.sets[i].id})`;
  }

  function vennGloss(i, sets) {
    const gloss = meaningText(model.sets[i].meaning);
    return gloss && !vennName(i, sets).endsWith(`(${gloss})`) ? gloss : '';
  }

  // {mask: reflexes in exactly the chosen sets of mask (bit b: chosen[b])},
  // as overlaps.venn_regions, in the order of the languages.
  function vennRegions(chosen) {
    const regions = {};
    for (let mask = 1; mask < 1 << chosen.length; mask++) regions[mask] = [];
    const members = chosen.map(i => new Set(model.sets[i].reflexes));
    const all = [...new Set(chosen.flatMap(i => model.sets[i].reflexes))];
    for (const ri of all) regions[members.reduce((m, set, b) => m | (set.has(ri) ? 1 << b : 0), 0)].push(ri);
    const rank = lg => { const n = model.languages.indexOf(lg); return n < 0 ? model.languages.length : n; };
    for (const ids of Object.values(regions)) {
      ids.sort((a, b) => rank(model.reflexes[a].lg) - rank(model.reflexes[b].lg)
                         || model.reflexes[a].lx.localeCompare(model.reflexes[b].lx));
    }
    return regions;
  }

  // The region at (x, y) in the layout's units: bit b set when inside shape b
  // (0: outside them all), as overlaps.venn_mask_at.
  function vennMaskAt(venn, x, y) {
    return venn.shapes.reduce((mask, sh, b) => {
      const a = sh.angle * Math.PI / 180, dx = x - sh.cx, dy = y - sh.cy;
      const u = (dx * Math.cos(a) + dy * Math.sin(a)) / sh.rx;
      const v = (-dx * Math.sin(a) + dy * Math.cos(a)) / sh.ry;
      return Math.hypot(u, v) <= 1 ? mask | 1 << b : mask;
    }, 0);
  }

  // Where a region's lines of words go: ports of overlaps.py's _venn_try,
  // venn_place_lines and venn_arrange (keep them the same). A region's room
  // is its spans, [y, x0, x1] every venn.step units of height; sizes and
  // lineHeight are in layout units.
  function vennTry(venn, region, sizes, lineHeight) {
    if (!sizes.length) return [];
    if (!region.spans.length) return null;
    const step = venn.step, room = new Map(region.spans.map(([y, x0, x1]) => [y, [x0, x1]]));
    const first = region.spans[0][0], last = region.spans[region.spans.length - 1][0];
    const height = sizes.length * lineHeight;
    if (last - first < height) return null;
    const free = top => {       // [x0, x1] free all the way from top to top + lineHeight
      let x0 = -Infinity, x1 = Infinity;
      for (let row = Math.floor(top / step) * step; row <= Math.ceil((top + lineHeight) / step) * step; row += step) {
        const cell = room.get(row);
        if (!cell) return null;
        x0 = Math.max(x0, cell[0]); x1 = Math.min(x1, cell[1]);
      }
      return [x0, x1];
    };
    const tops = [];
    for (let top = first; top <= Math.floor(last - height); top += step) tops.push(top);
    const off = top => Math.abs(top + height / 2 - region.y);
    tops.sort((a, b) => off(a) - off(b) || a - b);
    for (const top of tops) {
      const placed = [];
      for (let k = 0; k < sizes.length; k++) {
        const gap = free(top + k * lineHeight);
        if (!gap || gap[1] - gap[0] < sizes[k]) break;
        placed.push([Math.min(Math.max(region.x, gap[0] + sizes[k] / 2), gap[1] - sizes[k] / 2),
                     top + k * lineHeight + lineHeight / 2]);
      }
      if (placed.length === sizes.length) return placed;
    }
    return null;
  }

  // [[line index or null for '+k more', x, y]]; [[null, x, y]] alone: no room, the count
  function vennPlaceLines(venn, region, widths, moreWidth, scale, pad = 3) {
    const count = widths.length;
    if (!count) return [];
    for (let n = count; n > (count > 1 ? 1 : 0); n--) {
      const lines = n === count ? [...Array(n).keys()] : [...Array(n - 1).keys(), null];
      const sizes = lines.map(i => ((i !== null ? widths[i] : moreWidth(count - n + 1)) + 2 * pad) / scale);
      const placed = vennTry(venn, region, sizes, venn.line_height / scale);
      if (placed) return lines.map((i, k) => [i, placed[k][0], placed[k][1]]);
    }
    return [[null, region.x, region.y]];
  }

  // [the smallest scale at which every region's lines fit (else the largest), {mask: lines placed}]
  function vennArrange(venn, widths, moreWidth) {
    const byMask = new Map(venn.regions.map(r => [r.mask, r]));
    const entries = Object.entries(widths).map(([mask, ws]) => [+mask, ws]);
    const scale = venn.scales.find(sc => entries.every(([mask, ws]) =>
      !ws.length || vennTry(venn, byMask.get(mask), ws.map(w => (w + 6) / sc), venn.line_height / sc)))
      || venn.scales[venn.scales.length - 1];
    const placed = {};
    for (const [mask, ws] of entries) placed[mask] = vennPlaceLines(venn, byMask.get(mask), ws, moreWidth, scale);
    return [scale, placed];
  }

  let measurer = null;
  function textWidth(text, font) {
    measurer = measurer || document.createElement('canvas').getContext('2d');
    measurer.font = font;
    return measurer.measureText(text).width;
  }

  // 'In A and B, not in C' for a region ('not in the other 5' past two).
  function regionText(mask, chosen, sets) {
    const names = chosen.map(i => vennName(i, sets));
    const inside = names.filter((_, b) => mask >> b & 1), outside = names.filter((_, b) => !(mask >> b & 1));
    const listed = (items, conj) => (items.length === 1 ? items[0]
                                     : `${items.slice(0, -1).join(', ')} ${conj} ${items[items.length - 1]}`);
    if (!outside.length) return inside.length > 2 ? `In all ${inside.length} sets` : `In both ${listed(inside, 'and')}`;
    if (inside.length === 1) return `Only in ${inside[0]}`;
    return `In ${listed(inside, 'and')}, not in ${outside.length > 2 ? `the other ${outside.length}` : listed(outside, 'or')}`;
  }

  function vennEllipse(sh, attrs) {
    return s('ellipse', Object.assign({ cx: sh.cx, cy: sh.cy, rx: sh.rx, ry: sh.ry,
                                        transform: `rotate(${sh.angle} ${sh.cx} ${sh.cy})` }, attrs || {}));
  }

  const EULER_TEXT = 12;            // overlaps.VENN_TEXT: the words' size the layout is for
  const HOMOPHONE_GLOSS_MOST = 24;  // the most of a meaning written beside reflexes that read the same
  const shortGloss = gloss => (gloss.length > 30 ? gloss.slice(0, 29) + '…' : gloss);
  let vennShown = null;             // the diagram drawn: {chosen, venn, cut: masks not all written}

  function renderVenn(sets) {
    const chosen = vennSets(sets);
    const regions = chosen.length >= 2 ? vennRegions(chosen) : {};
    // each region's reflexes written in it, a line each ('language form'),
    // as in Lowe and Mazaudon 1994, figures 19-21: the layout makes room
    // for them, and if they still do not fit the diagram grows (by grow),
    // the words keeping their size
    const family = getComputedStyle(els.canvas).fontFamily;
    const font = style => `${style} ${EULER_TEXT}px ${family}`;
    const moreText = k => `+${k} more`;
    // reflexes of a region that read the same (homophones, which
    // correspondences cannot tell apart) are written with their meanings;
    // the others' are in the list beside the diagram
    const reads = ri => `${model.reflexes[ri].lg} ${model.reflexes[ri].lx}`;
    const glossed = {};
    for (const [mask, ids] of Object.entries(regions)) {
      const count = new Map();
      ids.forEach(ri => count.set(reads(ri), (count.get(reads(ri)) || 0) + 1));
      glossed[mask] = new Set(ids.filter(ri => count.get(reads(ri)) > 1 && model.reflexes[ri].gl));
    }
    const glossText = ri => {
      const g = model.reflexes[ri].gl;
      return ` ‘${g.length > HOMOPHONE_GLOSS_MOST ? g.slice(0, HOMOPHONE_GLOSS_MOST - 1) + '…' : g}’`;
    };
    const glossFont = font('italic');
    const widths = {};
    for (const [mask, ids] of Object.entries(regions)) {
      if (ids.length) {
        widths[mask] = ids.map(ri => textWidth(reads(ri), font(ri === st.reflex ? 'bold' : 'normal'))
                                     + (glossed[mask].has(ri) ? textWidth(glossText(ri), glossFont) : 0));
      }
    }
    const labels = chosen.map(i => {          // each set's name (16px) and meaning (13px), as drawn
      const gloss = vennGloss(i, sets);
      return [Math.max(textWidth(`■ ${vennName(i, sets)}`, `bold 16px ${family}`),
                       gloss ? textWidth(shortGloss(gloss), `13px ${family}`) : 0), gloss ? 36 : 20];
    });
    const body = { n: chosen.length, zones: widths, labels };
    st.eulerKey = JSON.stringify(body);
    const venn = chosen.length >= 2 ? eulerLayout(body) : null;
    const ready = venn && !venn.error;
    const picker = h('div', { class: 'ov-venn-pick', role: 'group', 'aria-label': 'Sets in the diagram' },
      sets.map(i => {
        const at = chosen.indexOf(i), gloss = vennGloss(i, sets);
        return h('label', { class: 'ov-check' + (at >= 0 ? ' chosen' : ''), title: setTitle(model.sets[i]) },
          h('input', { type: 'checkbox', checked: at >= 0 ? true : null, 'data-set': model.sets[i].id,
                       onchange: () => toggleVenn(i) }), ' ',
          at >= 0 ? h('span', { class: 'ov-venn-swatch', style: `color: ${ready ? venn.shapes[at].colour : 'inherit'}`,
                                text: '■' }) : null,
          h('b', { text: vennName(i, sets) }), gloss ? ' ' : null,
          gloss ? h('small', { class: 'ov-gl', text: gloss }) : null);
      }));
    if (!ready) {
      if (venn || chosen.length < 2) st.vennRegion = null;   // (kept while the layout is on its way)
      vennShown = null;
      const text = chosen.length < 2 ? `Tick two to ${EULER_MAX} sets above.`
                 : venn ? `The diagram could not be drawn: ${venn.error}`
                 : 'Drawing the diagram…';
      return h('div', { class: 'ov-venn-wrap' }, picker, h('p', { class: 'text-muted ov-hint', text }));
    }
    const [grow, placed] = vennArrange(venn, widths, k => textWidth(moreText(k), font('italic')));
    vennShown = { chosen: chosen.slice(), venn, cut: new Set(Object.entries(regions).filter(([mask, ids]) =>
      ids.length && (placed[mask] || []).filter(([i]) => i !== null).length < ids.length).map(([mask]) => +mask)) };
    let wrap = null;                 // the diagram's box, made below (for the popovers)
    const pad = 24, least = grow * venn.text_min / venn.text_size;   // words text_min px or more
    const most = grow * 1.5;                                          // a small diagram not blown up
    const svg = s('svg', { class: 'ov-venn', viewBox: `${-pad} ${-pad} ${venn.width + 2 * pad} ${venn.height + 2 * pad}`,
                           style: `min-width: ${Math.ceil((venn.width + 2 * pad) * least)}px; ` +
                                  `min-height: ${Math.ceil((venn.height + 2 * pad) * least)}px; ` +
                                  `max-width: ${Math.ceil((venn.width + 2 * pad) * most)}px; ` +
                                  `max-height: ${Math.ceil((venn.height + 2 * pad) * most)}px; margin: 0 auto`,
                           role: 'img', 'aria-label': `${venn.kind === 'venn' ? 'Venn' : 'Euler'} diagram of ${chosen.length} sets` });
    for (const sh of venn.shapes) svg.append(vennEllipse(sh, { class: 'ov-venn-fill', fill: sh.colour }));
    if (st.vennRegion) {   // the region chosen: inside its sets' shapes, outside the others'
      const defs = s('defs', {});
      const out = s('mask', { id: 'ov-venn-out' },
        s('rect', { x: -pad, y: -pad, width: venn.width + 2 * pad, height: venn.height + 2 * pad, fill: '#fff' }));
      let paint = s('rect', { class: 'ov-venn-hl', x: -pad, y: -pad, width: venn.width + 2 * pad,
                              height: venn.height + 2 * pad });
      venn.shapes.forEach((sh, b) => {
        if (st.vennRegion >> b & 1) {
          defs.append(s('clipPath', { id: `ov-venn-in${b}` }, vennEllipse(sh)));
          paint = s('g', { 'clip-path': `url(#ov-venn-in${b})` }, paint);
        } else out.append(vennEllipse(sh, { fill: '#000' }));
      });
      defs.append(out);
      svg.append(defs, s('g', { mask: 'url(#ov-venn-out)' }, paint));
    }
    // the sets compared outlined thicker (and the one whose name is under the pointer)
    const edges = venn.shapes.map((sh, b) => vennEllipse(sh, {
      class: 'ov-venn-edge' + ((st.vennRegion || 0) >> b & 1 ? ' chosen' : ''), stroke: sh.colour }));
    svg.append(...edges);

    chosen.forEach((i, b) => {
      const sh = venn.shapes[b], gloss = vennGloss(i, sets);
      const label = s('text', { class: 'ov-venn-name', x: sh.label_x, y: sh.label_y + (gloss ? -7 : 4) / grow,
                                style: `font-size: ${16 / grow}px`, 'text-anchor': 'middle', tabindex: 0, role: 'button',
                                'aria-haspopup': 'dialog', 'data-set': model.sets[i].id },
                      s('tspan', { fill: sh.colour }, '■ '), vennName(i, sets));
      label.append(s('title', {}, setCardText(i, sets)));
      label.addEventListener('mouseenter', () => { edges[b].classList.add('hover'); });
      label.addEventListener('mouseleave', () => { edges[b].classList.remove('hover'); });
      label.addEventListener('click', e => {
        e.stopPropagation();
        if (e.shiftKey || e.ctrlKey || e.metaKey) {         // the set into (or out of) the comparison
          closePop();
          st.vennRegion = ((st.vennRegion || 0) ^ (1 << b)) || null;
          st.focus = null;
          renderMain();
        } else openPop(i, sets, label, wrap);
      });
      label.addEventListener('keydown', e => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openPop(i, sets, label, wrap); }
      });
      svg.append(label);
      if (gloss) {
        svg.append(s('text', { class: 'ov-venn-gloss', x: sh.label_x, y: sh.label_y + 10 / grow,
                               style: `font-size: ${13 / grow}px`, 'text-anchor': 'middle' },
                     shortGloss(gloss)));
      }
    });
    for (const region of venn.regions) {
      const ids = regions[region.mask], spots = placed[region.mask] || [];
      if (!ids.length) continue;              // an empty region (drawn as it could not be avoided) is left blank
      const words = s('g', { class: 'ov-venn-words' + (region.mask === st.vennRegion ? ' chosen' : ''),
                             'data-mask': region.mask, tabindex: 0, role: 'button',
                             style: `font-size: ${venn.text_size / grow}px` });
      words.append(s('title', {}, `${regionText(region.mask, chosen, sets)}: ${pluralize(ids.length, 'reflex', 'reflexes')}`));
      for (const [i, x, y] of spots) {
        const at = { x, y, 'text-anchor': 'middle', 'dominant-baseline': 'central' };
        if (i !== null) {
          const r = model.reflexes[ids[i]];
          words.append(s('text', Object.assign({ class: 'ov-venn-line' + (ids[i] === st.reflex ? ' mine' : ''),
                                                 'data-lex': r.id }, at),
                         s('title', {}, wordCardText(ids[i], chosen)),
                         s('tspan', { class: 'ov-venn-lg' }, r.lg), ` ${r.lx}`,
                         glossed[region.mask].has(ids[i])
                           ? s('tspan', { class: 'ov-venn-gl' }, glossText(ids[i])) : null));
        } else if (spots.length > 1) {
          words.append(s('text', Object.assign({ class: 'ov-venn-more' }, at), moreText(ids.length - spots.length + 1)));
        } else {
          words.append(s('text', Object.assign({ class: 'ov-venn-count' }, at), String(ids.length)));
        }
      }
      words.addEventListener('keydown', e => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); st.vennRegion = region.mask; st.focus = null; renderMain(); }
      });
      svg.append(words);
    }

    const maskAt = e => {
      const ctm = svg.getScreenCTM();
      if (!ctm) return 0;
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(ctm.inverse());
      return vennMaskAt(venn, p.x, p.y);
    };
    svg.addEventListener('mousemove', e => { svg.classList.toggle('ov-venn-over', !!maskAt(e)); });
    svg.addEventListener('mouseleave', () => { svg.classList.remove('ov-venn-over'); });
    svg.addEventListener('click', e => {
      closePop();
      const mask = maskAt(e);
      st.vennRegion = mask || null;
      if (mask) st.focus = null;
      renderMain();
    });
    // combinations no room was found for (past four sets): their reflexes, under the diagram
    const missing = (venn.missing || []).length ? h('div', { class: 'ov-venn-missing' },
      h('p', { class: 'text-muted', text: 'Not drawn: no room was found for these.' }),
      venn.missing.map(mask => h('p', {}, h('b', { text: `${regionText(mask, chosen, sets)}: ` }),
        regions[mask].map((ri, n) => [n ? ', ' : null, h('span', { class: 'ov-lg', text: model.reflexes[ri].lg }),
                                      ` ${model.reflexes[ri].lx}`, glossed[mask].has(ri) ? glossText(ri) : null])))) : null;
    const beside = h('div', { class: 'ov-venn-body' }, svg,
                     st.vennGlosses ? vennSide(venn, regions, chosen, sets) : null);
    wrap = h('div', { class: 'ov-venn-wrap' }, picker, beside, missing);
    return wrap;
  }

  // The reflexes drawn with their meanings, as Lowe and Mazaudon 1994 list
  // them beside their diagrams: a row per region, the sets it is in (a square
  // per set drawn, in its colour if the region is in it), then its reflexes;
  // the regions in most sets first. A row clicked compares the region's sets.
  function vennSide(venn, regions, chosen, sets) {
    const count = mask => { let n = 0; for (let m = mask; m; m &= m - 1) n++; return n; };
    const masks = Object.keys(regions).map(Number).filter(mask => regions[mask].length);
    // most sets first, then those with the sets drawn first (as REgtk orders them)
    masks.sort((a, b) => count(b) - count(a) || [...chosen.keys()].reduce((d, i) => d || ((b >> i & 1) - (a >> i & 1)), 0));
    const missing = new Set(venn.missing || []);
    const pick = mask => { closePop(); st.vennRegion = mask; st.focus = null; renderMain(); };
    return h('div', { class: 'ov-venn-side', role: 'list', 'aria-label': 'The reflexes drawn, with their meanings' },
      masks.map(mask => h('div', { class: 'ov-side-row' + (mask === st.vennRegion ? ' chosen' : ''), role: 'listitem',
                                   tabindex: 0, title: regionText(mask, chosen, sets) + (mask & (mask - 1) ? '. Click to see what keeps these sets apart.' : ''),
                                   onclick: () => pick(mask),
                                   onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(mask); } } },
        h('div', { class: 'ov-side-head' },
          venn.shapes.map((sh, b) => h('span', { class: 'ov-side-sq', style: `color: ${mask >> b & 1 ? sh.colour : 'var(--ov-line)'}`, text: '■' })),
          h('small', { class: 'text-muted', text: ` ${regions[mask].length}${missing.has(mask) ? ' · not drawn' : ''}` })),
        regions[mask].map(ri => {
          const r = model.reflexes[ri];
          return h('div', { class: 'ov-side-word' + (ri === st.reflex ? ' mine' : ''), 'data-lex': r.id },
            h('span', { class: 'ov-lg', text: r.lg }), ' ', h('span', { class: 'ov-form', text: r.lx }),
            r.gl ? [' ', h('span', { class: 'ov-gl', text: r.gl })] : null);
        }))));
  }

  /* ── what keeps sets apart: their correspondences and MELs, with links ─── */

  const corrIds = recon => (recon.rcn || '').trim().split(/\s+/).filter(Boolean);
  const melGlosses = set => (set.melgloss || '').split(',').map(g => g.trim()).filter(Boolean);
  const listed = (items, conj) => (items.length === 1 ? items[0]
                                   : `${items.slice(0, -1).join(', ')} ${conj} ${items[items.length - 1]}`);

  // A set as its name's tooltip has it: reconstructions with their ids, MEL, reflexes.
  function setCardText(i, sets) {
    const set = model.sets[i];
    const others = new Set(st.venn.filter(x => x !== i).flatMap(x => model.sets[x].reflexes));
    const alone = set.reflexes.filter(ri => !others.has(ri)).length;
    return [`${vennName(i, sets)}   Set ${set.id}`,
            ...set.recons.map(r => `${r.pfm}   ${corrIds(r).join(' ')}`),
            set.mel || set.melgloss ? `MEL ${set.mel}${set.melgloss ? ': ' + set.melgloss : ''}` : 'no MEL',
            `${pluralize(set.reflexes.length, 'reflex', 'reflexes')}, ${alone} in no other set drawn`,
            'Click for links to its MEL and correspondences; shift-click to compare it with others'].join('\n');
  }

  // A reflex as its tooltip has it: its whole meaning, the sets it is in not drawn.
  function wordCardText(ri, chosen) {
    const r = model.reflexes[ri];
    const others = r.sets.filter(x => !chosen.includes(x));
    const where = !others.length ? (r.sets.length > 1 ? `In ${r.sets.length} sets, all drawn here` : 'In this set only')
      : `Also in ${pluralize(others.length, 'set')} not drawn: ` +
        others.slice(0, 8).map(x => firstPfm(model.sets[x]) + (melGlosses(model.sets[x])[0] ? ` (${melGlosses(model.sets[x])[0]})` : ''))
          .join('; ') + (others.length > 8 ? ` … and ${others.length - 8} more` : '');
    return `${r.lg} ${reflexLabel(r)} ‘${r.gl}’\n${where}\nClick to compare its sets`;
  }

  // Why sets are apart, in a sentence: what would make them one (as REgtk has it).
  function apartText(inside) {
    const sets = inside.map(i => model.sets[i]);
    const corr = sets.map(set => set.recons.map(r => `${r.pfm} ${corrIds(r).join(' ')}`).sort().join('|'));
    const mels = sets.map(set => set.mel);
    const sameCorr = new Set(corr).size === 1, sameMel = new Set(mels).size === 1;
    const melNames = listed([...new Set(mels.filter(Boolean))].length ? [...new Set(mels.filter(Boolean))] : ['their MELs'], 'and');
    const label = cause => h('b', { text: `${model.cause_labels[cause]}: ` });
    if (sameCorr && sameMel) return [label('same'), 'made by different derivations of their reflexes.'];
    if (sameCorr) {
      const shared = melGlosses(sets[0]).filter(g => sets.slice(1).every(set => melGlosses(set).includes(g)));
      return [label('mel'), `they would be one set if MELs ${melNames} were one` +
              (shared.length ? ` (each has ${listed(shared.slice(0, 3).map(g => `‘${g}’`), 'and')}).` : ' (they have no gloss in common).')];
    }
    if (sameMel) {
      const single = sets.every(set => set.recons.length === 1) ? sets.map(set => corrIds(set.recons[0])) : null;
      if (single && new Set(single.map(ids => ids.length)).size === 1) {
        const differ = single[0].map((_, j) => j).filter(j => new Set(single.map(ids => ids[j])).size > 1);
        if (differ.length === 1) {
          return [label('recon'), `they would be one set if correspondences ${listed([...new Set(single.map(ids => ids[differ[0]]))], 'and')} were one.`];
        }
        return [label('recon'), `their reconstructions differ in ${differ.length} places (marked).`];
      }
      return [label('recon'), 'their reconstructions differ (the ids not in all of them marked).'];
    }
    return [label('both'), `both their correspondences (marked) and MELs ${melNames} would have to be made one.`];
  }

  function vennColour(i) {
    const b = vennShown ? vennShown.chosen.indexOf(i) : -1;
    return b >= 0 ? vennShown.venn.shapes[b].colour : null;
  }

  // A row per reconstruction of sets: the set (its details), the
  // reconstruction and its correspondence ids (links to their rows), its MEL
  // (a link to the MEL tab). Compared, the ids they differ in are marked
  // (slot by slot when the reconstructions are as long as each other), the
  // glosses every MEL has bold.
  function identityTable(inside, compare, sets) {
    const rows = inside.flatMap(i => model.sets[i].recons.map((r, p) => ({ i, p, r, ids: corrIds(r) })));
    const lengths = new Set(rows.map(row => row.ids.length));
    let marks = rows.map(() => new Set());
    if (compare && lengths.size === 1) {
      const differ = new Set(rows.length ? rows[0].ids.map((_, j) => j).filter(j => new Set(rows.map(row => row.ids[j])).size > 1) : []);
      marks = rows.map(() => differ);
    } else if (compare) {
      marks = rows.map(row => new Set(row.ids.map((id, j) => j).filter(j => !rows.every(o => o.ids.includes(row.ids[j])))));
    }
    const widths = lengths.size === 1 && rows.length ? rows[0].ids.map((_, j) => Math.max(...rows.map(row => row.ids[j].length))) : null;
    const shared = compare && new Set(inside.map(i => model.sets[i].mel)).size > 1
      ? new Set(melGlosses(model.sets[inside[0]]).filter(g => inside.every(i => melGlosses(model.sets[i]).includes(g)))) : new Set();
    return h('table', { class: 'ov-members ov-compare' }, h('tbody', {}, rows.map(({ i, p, r, ids }, n) => {
      const set = model.sets[i], colour = vennColour(i);
      const idCells = ids.map((id, j) => [j ? ' ' : null,
        h('a', { class: 'rcn-link' + (marks[n].has(j) ? ' ov-differ' : ''), href: '#', 'data-corr-id': id, text: id }),
        widths && widths[j] > id.length ? ' '.repeat(widths[j] - id.length) : null]);
      return h('tr', {},
        p === 0 ? h('td', { rowspan: set.recons.length },
          colour ? h('span', { class: 'ov-venn-swatch', style: `color: ${colour}`, text: '■' }) : null,
          h('button', { type: 'button', class: 'ov-link', text: `Set ${set.id}`, title: 'This set’s details',
                        onclick: () => { closePop(); if (sets && !sets.includes(i)) st.scope = 'cluster';
                                         st.focus = i; st.vennRegion = null; renderMain(); } })) : null,
        h('td', { class: 'ov-pfm-big', text: r.pfm }),
        h('td', { class: 'ov-ids' }, idCells),
        p === 0 ? h('td', { rowspan: set.recons.length, class: 'ov-mel-cell' },
          set.mel ? h('a', { class: 'mel-link', href: '#', 'data-mel': set.mel, title: 'Show it in the MEL tab',
                             text: `MEL ${set.mel}` }) : (set.melgloss ? 'MEL' : h('span', { class: 'text-muted', text: 'no MEL' })),
          set.melgloss ? ': ' : null,
          melGlosses(set).map((g, k) => [k ? ', ' : null, shared.has(g) ? h('b', { text: g }) : g])) : null);
    })));
  }

  // The sets compared (st.vennRegion, a mask of st.venn): why they are apart,
  // their identity rows, Merge; the region's reflexes (open when the diagram
  // could not write them all).
  function compareCard(sets) {
    const chosen = st.venn, mask = st.vennRegion;
    const inside = chosen.filter((_, b) => mask >> b & 1);
    const ids = vennRegions(chosen)[mask] || [];
    const cut = vennShown && vennShown.cut.has(mask);
    return h('div', { class: 'ov-card' },
      h('div', { class: 'ov-card-head' },
        h('strong', { text: regionText(mask, chosen, sets) }),
        h('span', { class: 'text-muted', text: pluralize(ids.length, 'reflex', 'reflexes') }),
        inside.length >= 2 ? h('button', { type: 'button', class: 'btn btn-sm btn-outline-primary',
                                           text: `Merge these ${inside.length} sets…`,
                                           onclick: () => { st.draft = { sets: inside.slice(), mel: '', note: '' };
                                                            st.saved = null; renderDetail(shownSets()); els.detail.scrollTop = 0; } }) : null),
      inside.length >= 2 ? h('p', { class: 'ov-apart' }, apartText(inside)) : null,
      identityTable(inside, inside.length >= 2, sets),
      ids.length ? h('details', { class: 'ov-region-words', open: cut ? true : null },
        h('summary', { text: `The region’s reflexes (${ids.length})` + (cut ? ', not all written in the diagram' : '') }),
        h('table', { class: 'ov-members' }, h('tbody', {}, ids.map(ri => {
          const r = model.reflexes[ri];
          const others = r.sets.filter(x => !chosen.includes(x));
          return h('tr', { 'data-lex': r.id, class: ri === st.reflex ? 'ov-mine' : null },
            h('td', {}, h('span', { class: 'ov-lg', text: r.lg })),
            h('td', { class: 'ov-form', text: reflexLabel(r) }),
            h('td', { class: 'ov-gl', text: r.gl }),
            h('td', { class: 'ov-also' }, others.length ? ['also in ', others.map((x, n) => [
              n ? ', ' : null,
              h('button', { type: 'button', class: 'ov-link', text: model.sets[x].id,
                            onclick: () => { if (!sets.includes(x)) st.scope = 'cluster'; st.focus = x;
                                             st.vennRegion = null; renderMain(); } })]
            )] : ''));
        })))) : null);
  }

  // A popover on a set's name: its reconstructions with links to their
  // correspondences, a link to its MEL; Show in Sets tab, Compare, Details.
  function closePop() {
    if (!els.pop) return;
    els.pop.remove();
    els.pop = null;
    document.removeEventListener('mousedown', onPopOutside, true);
    document.removeEventListener('keydown', onPopKey, true);
  }
  function onPopOutside(e) {
    if (els.pop && !els.pop.contains(e.target) && !e.target.closest('.ov-venn-name')) closePop();
  }
  function onPopKey(e) { if (e.key === 'Escape') closePop(); }

  function openPop(i, sets, label, wrap) {
    const again = els.pop && els.pop.dataset.set === String(i);
    closePop();
    if (again || !wrap) return;                  // a second click closes it
    const set = model.sets[i], colour = vennColour(i);
    const own = new Set(set.reflexes);
    const neighbours = st.venn.filter(x => x !== i && model.sets[x].reflexes.some(ri => own.has(ri)));
    const pop = h('div', { class: 'ov-card ov-pop', role: 'dialog', 'aria-label': `Set ${set.id}`, 'data-set': String(i) },
      h('div', { class: 'ov-card-head' },
        colour ? h('span', { class: 'ov-venn-swatch', style: `color: ${colour}`, text: '■' }) : null,
        h('strong', { text: vennName(i, sets) }),
        h('span', { class: 'text-muted', text: pluralize(set.reflexes.length, 'reflex', 'reflexes') }),
        h('button', { type: 'button', class: 'close ov-pop-close', 'aria-label': 'Close', text: '×', onclick: closePop })),
      identityTable([i], false, sets),
      h('div', { class: 'ov-actions' },
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary', text: 'Show in Sets tab',
                      onclick: () => { closePop(); showInSets(set.id); } }),
        neighbours.length ? h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary', text: 'Compare with its overlaps',
                                          title: 'What keeps this set apart from the sets drawn it shares reflexes with',
                                          onclick: () => { closePop();
                                                           st.vennRegion = [i, ...neighbours].reduce((m, x) => m | 1 << st.venn.indexOf(x), 0);
                                                           st.focus = null; renderMain(); } }) : null,
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary', text: 'Details',
                      onclick: () => { closePop(); st.focus = i; st.vennRegion = null; renderMain(); } })));
    wrap.append(pop);
    const wr = wrap.getBoundingClientRect(), lr = label.getBoundingClientRect();
    const left = lr.left - wr.left + lr.width / 2 - pop.offsetWidth / 2;
    pop.style.left = `${Math.max(0, Math.min(left, wrap.clientWidth - pop.offsetWidth))}px`;
    pop.style.top = `${lr.bottom - wr.top + 6}px`;
    els.pop = pop;
    document.addEventListener('mousedown', onPopOutside, true);
    document.addEventListener('keydown', onPopKey, true);
    const first = pop.querySelector('a, button');
    if (first) first.focus({ preventScroll: true });
  }

  /* ── detail ────────────────────────────────────────────────────────────── */

  function reconList(set) {
    return h('ul', { class: 'ov-recons' }, set.recons.map(r =>
      h('li', {}, h('span', { class: 'ov-pfm-big', text: r.pfm }), ' ',
        h('small', { class: 'text-muted' }, '[', rcnLinks(r.rcn), ']'),
        r.sup.length ? h('small', { class: 'ov-sup', title: 'The reflexes this reconstruction derives',
                                    text: ' → ' + r.sup.map(ri => `${model.reflexes[ri].lg} ${model.reflexes[ri].lx}`).join(', ') })
                     : null)));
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
      return h('tr', { 'data-lex': r.id },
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
        set.merged ? h('span', { class: 'ov-status ov-status-applied', text: `merged (merge ${set.merged.id})` }) : null,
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
        return h('div', { class: 'ov-diffitem', 'data-lex': r.id }, h('span', { class: 'ov-lg', text: r.lg }), ' ',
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
    if (st.draft) content = mergeDraftCard(sets);
    else if (st.saved) content = savedCard();
    else if (st.view === 'venn' && st.vennRegion && st.venn.length >= 2) content = compareCard(sets);
    else if (st.checked.length === 2) content = diffCard(st.checked[0], st.checked[1]);
    else if (st.focus !== null) content = setCard(st.focus, sets);
    else if (st.view === 'venn') content = h('p', { class: 'text-muted ov-hint',
      text: 'Click a region, or a set’s name.' });
    else content = h('p', { class: 'text-muted ov-hint',
      text: 'Click a set’s number for its details, or tick two sets to see how they differ.' });
    els.detail.replaceChildren(...[
      st.checked.length > 2 && !st.draft && !st.saved
        ? h('p', { class: 'text-muted', text: 'Tick exactly two sets to compare them, or merge the ticked sets.' }) : null,
      content].filter(Boolean));
  }

  /* ── merging ───────────────────────────────────────────────────────────── */

  const runAgainBtn = () => document.getElementById('btn-run-again');

  function postJson(url, body, method) {
    return fetch(url, { method: method || 'POST', headers: { 'Content-Type': 'application/json' },
                        body: body ? JSON.stringify(body) : undefined })
      .then(r => r.json().then(j => { if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`); return j; }));
  }

  function mergeDraftCard(shown) {
    const d = st.draft;
    const sets = d.sets.map(i => model.sets[i]);
    const union = new Set();
    sets.forEach(set => set.reflexes.forEach(ri => union.add(ri)));
    const mels = [];
    sets.forEach(set => { if (!mels.some(m => m.id === set.mel)) mels.push({ id: set.mel, gloss: set.melgloss }); });
    const biggest = sets.reduce((a, b) => (b.reflexes.length > a.reflexes.length ? b : a));
    if (!mels.some(m => m.id === d.mel)) d.mel = biggest.mel;

    const outside = new Map();                 // other sets sharing reflexes with the merge
    for (const ri of union) for (const x of model.reflexes[ri].sets) {
      if (!d.sets.includes(x)) outside.set(x, (outside.get(x) || 0) + 1);
    }
    const warnings = [];
    if (mels.length > 1) {
      warnings.push('These sets have different MELs. The merged set is filed under the MEL chosen below; ' +
                    'the other MELs are recorded with it.');
    }
    if (outside.size) {
      warnings.push('Still shared with sets outside this merge: ' +
        [...outside].map(([x, n]) => `${model.sets[x].id} (${pluralize(n, 'reflex', 'reflexes')})`).join(', ') +
        '. Those reflexes will remain in more than one set.');
    }

    const melChoice = mels.length > 1
      ? h('label', { class: 'ov-field' }, 'File under ',
          h('select', { class: 'custom-select custom-select-sm ov-inline',
                        onchange: e => { d.mel = e.target.value; } },
            mels.map(m => h('option', { value: m.id, text: `${m.id} ${m.gloss.split(',')[0]}`,
                                        selected: m.id === d.mel ? true : null }))))
      : h('div', { class: 'text-muted', text: `MEL: ${[mels[0].id, mels[0].gloss].filter(Boolean).join(' · ')}` });

    return h('div', { class: 'ov-card ov-merge' },
      h('div', { class: 'ov-card-head' },
        h('strong', { text: `Merge ${sets.length} sets into one cognate set` }),
        h('button', { type: 'button', class: 'btn btn-sm btn-primary', text: 'Save merge', onclick: saveMerge }),
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary', text: 'Cancel',
                      onclick: () => { st.draft = null; renderDetail(shown); } })),
      h('table', { class: 'ov-members' }, h('tbody', {}, sets.map(set => h('tr', {},
        h('td', {}, h('strong', { text: set.id })),
        h('td', { class: 'ov-pfm-big', text: set.recons.map(r => r.pfm).join(', ') }),
        h('td', { class: 'ov-gl', text: meaningAndMel(set) }),
        h('td', { class: 'ov-also', text: pluralize(set.reflexes.length, 'reflex', 'reflexes') }))))),
      h('p', { class: 'ov-merge-sum',
               text: `The merged set has ${pluralize(union.size, 'reflex', 'reflexes')} and keeps every reconstruction, ` +
                     'each with the reflexes it derives. It takes effect the next time the project is run.' }),
      melChoice,
      warnings.map(w => h('p', { class: 'ov-warning', text: w })),
      h('label', { class: 'ov-field' }, 'Note ',
        h('input', { type: 'text', class: 'form-control form-control-sm ov-note', value: d.note,
                     placeholder: 'why (optional)', oninput: e => { d.note = e.target.value; } })),
      h('p', { class: 'text-muted ov-merge-sum', text: 'Nothing changes until you press Save merge, and the merged set appears after the next run.' }));
  }

  function saveMerge() {
    const d = st.draft;
    const sets = d.sets.map(i => model.sets[i]);
    const differentMels = new Set(sets.map(x => x.mel)).size > 1;
    postJson(`/api/overlaps/${runId}/merge`,
             { sets: sets.map(x => x.id), mel: differentMels ? d.mel : '', note: d.note })
      .then(saved => {
        st.draft = null;
        st.checked = [];
        st.saved = saved;
        return loadDecisions();
      })
      .then(renderMain)
      .catch(err => alert(`Could not save the merge: ${err.message}`));
  }

  function runNow() {
    const btn = runAgainBtn();
    if (btn && !btn.disabled) btn.click();
  }

  function savedCard() {
    const saved = st.saved;
    return h('div', { class: 'ov-card ov-merge' },
      h('div', { class: 'ov-card-head' },
        h('strong', { text: saved.existed ? `Merge ${saved.id} was already recorded` : `Merge ${saved.id} recorded` }),
        h('span', { class: 'text-muted', text: `in ${saved.file}` })),
      h('p', { text: 'It takes effect the next time the project is run.' }),
      h('div', { class: 'ov-actions' },
        h('button', { type: 'button', class: 'btn btn-sm btn-primary', text: 'Run now', onclick: runNow }),
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary', text: 'Show merges',
                      onclick: () => { st.mode = 'merges'; st.merge = saved.id; st.saved = null;
                                       syncControls(); renderList(); renderMain(); } }),
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary', text: 'Close',
                      onclick: () => { st.saved = null; renderDetail(shownSets()); } })));
  }

  const STATUS_TEXT = {
    applied: 'applied by the last run',
    pending: 'will apply at the next run',
    stale: 'the last run did not find its sets',
  };

  function renderMergeList() {
    const pending = decisions.filter(d => d.status === 'pending').length;
    const items = [];
    if (pending) {
      items.push(h('div', { class: 'ov-pending' },
        `${pluralize(pending, 'merge')} will apply at the next run. `,
        h('button', { type: 'button', class: 'ov-link', text: 'Run now', onclick: runNow })));
    }
    for (const dec of decisions) {
      const reflexes = new Set(dec.parts.flatMap(p => p.reflexes.map(r => `${r.lg}\t${r.lx}\t${r.gl}`)));
      items.push(h('button', { type: 'button', role: 'option',
                               class: 'ov-item' + (dec.id === st.merge ? ' active' : ''),
                               'aria-selected': dec.id === st.merge ? 'true' : 'false',
                               onclick: () => { st.merge = dec.id; renderList(); renderMain(); } },
        h('span', { class: 'ov-lg', text: `#${dec.id}` }),
        h('span', { class: 'ov-item-form', text: dec.parts.map(p => p.recons[0] || '').join(' / ') }),
        h('span', { class: `ov-status ov-status-${dec.status}`, text: dec.status }),
        h('span', { class: 'ov-n', text: `${dec.parts.length}·${reflexes.size}` })));
    }
    els.count.textContent = decisions.length
      ? `${pluralize(decisions.length, 'merge')}${decisionsFile ? ' in ' + decisionsFile : ''}` : '';
    if (!decisions.length) {
      items.push(h('p', { class: 'text-muted ov-none',
        text: 'No merges yet. Tick two or more sets in the matrix and choose Merge.' }));
    }
    els.list.replaceChildren(...items);
  }

  function renderMergesMain() {
    els.title.replaceChildren();
    els.tools.replaceChildren();
    els.detail.replaceChildren();
    const dec = decisions.find(d => d.id === st.merge);
    if (!dec) {
      els.canvas.replaceChildren(h('p', { class: 'text-muted ov-hint',
        text: decisions.length ? 'Choose a merge on the left.' : 'No merges have been recorded for this project.' }));
      return;
    }
    const parts = dec.parts.map(part => h('div', { class: 'ov-part' },
      h('div', {}, h('strong', { text: part.recons.join(', ') || '(set)' }), ' ',
        h('span', { class: 'text-muted', text: part.mel })),
      h('div', { class: 'ov-gl', text: part.reflexes.map(r => `${r.lg} ${r.lx}`).join(', ') })));
    els.canvas.replaceChildren(h('div', { class: 'ov-card ov-merge' },
      h('div', { class: 'ov-card-head' },
        h('strong', { text: `Merge ${dec.id}` }),
        h('span', { class: `ov-status ov-status-${dec.status}`, text: STATUS_TEXT[dec.status] || dec.status }),
        dec.mel ? h('span', { class: 'text-muted', text: `filed under ${dec.mel}` }) : null,
        dec.note ? h('span', { class: 'text-muted', text: `“${dec.note}”` }) : null),
      h('p', { class: 'text-muted', text: `Merges ${pluralize(dec.parts.length, 'set')} (recorded in ${decisionsFile}):` }),
      parts,
      dec.status === 'stale'
        ? h('p', { class: 'ov-warning',
                   text: 'The last run did not find these sets; their reflexes or MEL have changed since. ' +
                         'Remove the decision, or merge the sets again.' }) : null,
      h('div', { class: 'ov-actions' },
        dec.status === 'pending' ? h('button', { type: 'button', class: 'btn btn-sm btn-primary', text: 'Run now',
                                                 onclick: runNow }) : null,
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-danger', text: 'Remove this merge',
                      onclick: () => removeMerge(dec) }))));
  }

  function removeMerge(dec) {
    if (!confirm(`Remove merge ${dec.id}? The sets will be separate again at the next run.`)) return;
    postJson(`/api/overlaps/${runId}/merges/${encodeURIComponent(dec.id)}`, null, 'DELETE')
      .then(() => { st.merge = null; return loadDecisions(); })
      .then(() => { syncControls(); renderList(); renderMain(); })
      .catch(err => alert(`Could not remove the merge: ${err.message}`));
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

  // A MEL's row in the MEL tab (its first cell is the MEL's id; the one shown
  // if the tab has several tables of MELs).
  function showMel(melId) {
    activateTab('tab-mel');
    const view = document.getElementById('mel-view-content');
    if (!view) return;
    const rows = [...view.querySelectorAll('tr')].filter(tr => tr.cells.length && tr.cells[0].textContent.trim() === melId);
    const row = rows.find(tr => tr.offsetParent !== null) || rows[0];
    if (!row) return;
    row.scrollIntoView({ behavior: 'smooth', block: 'center' });
    row.classList.add('ov-flash');
    setTimeout(() => row.classList.remove('ov-flash'), 2000);
  }

  function onRcnClick(e) {
    const mel = e.target.closest('a.mel-link');
    if (mel) {
      e.preventDefault();
      closePop();
      showMel(mel.dataset.mel);
      return;
    }
    const link = e.target.closest('a.rcn-link');
    if (!link) return;
    e.preventDefault();
    closePop();
    activateTab('tab-parameters');
    scrollToTocCorr(link.dataset.corrId, document.getElementById('parameters-view-content'));
  }

  return { reset, clear, show };
})();
