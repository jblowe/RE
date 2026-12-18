/* Presets in the Projects pane (see src/presets.py).

   A preset is a run setup saved in the project, PROJECT.<name>.preset.toml: a
   table of correspondences or a tree of proto-languages reconstructed in
   stages, which languages are read, which of a language's lexicons, and which
   languages borrow another's column of the table. The Preset column of the
   Projects pane chooses one per project; a run only reads it. New… opens the
   dialog below to make a preset; with a preset chosen, Edit… opens it to
   change (saved in place, or under another name as a copy) or to delete.

   Server side (routes.py): /api/preset_options/<project> says what a preset
   can be made of; /api/presets/<project>[/<name>] makes, reads, changes and
   deletes one, validating what it saves.

   PresetsUI.selectHtml(project, presets) / .fill(select, presets, wanted)
   build the dropdown; .selected(project) is the choice (or null); .open() is
   the dialog; changing the dropdown to New… opens it. */
const PresetsUI = (function () {
  'use strict';

  const NEW  = '__new__';
  const EDIT = '__edit__';
  const el  = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"]/g,
    c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const lsKey = project => `re:${project}:preset`;

  /* ── The dropdown ─────────────────────────────────────────────────────── */

  function optionsHtml(presets) {
    let h = '<option value="">(none)</option>';
    presets.forEach(p => {
      if (p.error) {
        h += `<option value="${esc(p.name)}" disabled title="${esc(p.error)}">`
           + `${esc(p.name)} (cannot be read)</option>`;
      } else {
        h += `<option value="${esc(p.name)}" data-fixes-table="${p.fixes_table ? 1 : 0}" `
           + `title="${esc(p.summary)}">${esc(p.name)}</option>`;
      }
    });
    return h + `<option value="${NEW}">New…</option>`;
  }

  /* Fill select with the presets, choosing `wanted` if it is one of them. */
  function fill(sel, presets, wanted) {
    sel.innerHTML = optionsHtml(presets);
    const ok = wanted && [...sel.options].some(o => o.value === wanted && !o.disabled);
    sel.value = ok ? wanted : '';
    sel.dataset.last = sel.value;
    syncEditOption(sel);
    syncRecon(sel.dataset.project);
  }

  /* An Edit… entry for the preset chosen (none, none to edit). */
  function syncEditOption(sel) {
    [...sel.options].filter(o => o.value === EDIT).forEach(o => o.remove());
    if (!sel.value || sel.value === NEW) return;
    const o = document.createElement('option');
    o.value = EDIT;
    o.textContent = `Edit ${sel.value}…`;
    sel.appendChild(o);
  }

  /* The select for a project, its last-used preset restored. */
  function makeSelect(project, presets) {
    const sel = document.createElement('select');
    sel.className = 'form-control form-control-sm preset-select';
    sel.id = `sel-preset-${project}`;
    sel.dataset.project = project;
    let saved = null;
    try { saved = localStorage.getItem(lsKey(project)); } catch (e) { /* optional */ }
    fill(sel, presets, saved);
    return sel;
  }

  /* A preset that names a table or tree decides it: the Recon choice is not used. */
  function syncRecon(project) {
    const sel   = el(`sel-preset-${project}`);
    const recon = el(`sel-recon-${project}`);
    if (!sel || !recon) return;
    const opt   = sel.selectedOptions[0];
    const fixed = !!(opt && opt.dataset.fixesTable === '1');
    recon.disabled = fixed;
    recon.title = fixed ? 'The preset chooses the table, so this is not used' : '';
  }

  function selected(project) {
    const sel = el(`sel-preset-${project}`);
    return sel && sel.value && sel.value !== NEW ? sel.value : null;
  }

  document.addEventListener('change', e => {
    const sel = e.target.closest && e.target.closest('.preset-select');
    if (!sel) return;
    const project = sel.dataset.project;
    if (sel.value === NEW || sel.value === EDIT) {   // an action, not a choice: it does not stay chosen
      const wanted = sel.value;
      sel.value = sel.dataset.last || '';
      open(project, wanted === EDIT ? sel.dataset.last : null);
      return;
    }
    sel.dataset.last = sel.value;
    syncEditOption(sel);
    try {
      if (sel.value) localStorage.setItem(lsKey(project), sel.value);
      else           localStorage.removeItem(lsKey(project));
    } catch (err) { /* optional */ }
    syncRecon(project);
  });

  /* ── The New preset dialog ────────────────────────────────────────────── */

  let project = null;
  let opts    = null;        // what /api/preset_options gave
  let rows    = [];          // tree: [{name, daughters: [..], table}]
  let borrow  = [];          // columns: [{language, source}]
  let staged  = false;       // reconstruct in stages (a tree)?
  let editing = null;        // the name of the preset being edited (null: a new one)
  let initial = {};          // the setup it had (as the server's as_dict gives it)

  const json = url => fetch(url).then(r => r.json());

  /* The dialog for a new preset, or for the existing one called editName. */
  function open(forProject, editName) {
    project = forProject;
    const base = `/api/preset_options/${encodeURIComponent(project)}`;
    const wanted = editName
      ? Promise.all([json(base), json(`/api/presets/${encodeURIComponent(project)}/${encodeURIComponent(editName)}`)])
      : json(base).then(o => [o, null]);
    wanted.then(([o, preset]) => {
      if (o.error || (preset && preset.error)) {
        alert(`Cannot ${editName ? 'edit' : 'make'} a preset: ${o.error || preset.error}`);
        return;
      }
      opts = o; editing = editName || null;
      initial = preset ? preset.setup : {};
      staged = !!initial.tree;
      rows = Object.entries(initial.tree || {}).map(([name, daughters]) =>
        ({ name, daughters: daughters.slice(), table: (initial.tables || {})[name] || '' }));
      borrow = Object.entries(initial.columns || {}).map(([language, source]) => ({ language, source }));
      render();
      window.jQuery('#preset-modal').modal('show');
    }).catch(err => alert(`Cannot ${editName ? 'edit' : 'make'} a preset: ${err}`));
  }

  function tableOptions(blank, chosen) {
    return `<option value="">${esc(blank)}</option>` + opts.tables.map(
      t => `<option value="${esc(t)}"${t === chosen ? ' selected' : ''}>${esc(t)}</option>`).join('');
  }

  function render() {
    el('preset-modal-title').textContent =
      editing ? `Edit preset ${editing} — ${project}` : `New preset — ${project}`;
    el('preset-delete').style.display = editing ? '' : 'none';
    el('preset-error').style.display = 'none';
    const langs = opts.languages;
    const multi = langs.filter(lg => opts.lexicons[lg].length > 1);

    el('preset-modal-body').innerHTML = `
      <div class="form-group">
        <label for="preset-name"><strong>Name</strong></label>
        <input type="text" id="preset-name" class="form-control form-control-sm"
               autocomplete="off" placeholder="e.g. tree, standard, core" value="${esc(editing || '')}">
        <small class="text-muted">Saved in the project as
          <code>${esc(project)}.&lt;name&gt;.preset.toml</code>. Letters, digits, - and _.
          ${editing ? `Save changes ${esc(editing)} itself; give another name to keep it and save a copy.` : ''}</small>
      </div>

      <div class="form-group">
        <label for="preset-table"><strong>Table of correspondences</strong></label>
        <select id="preset-table" class="form-control form-control-sm">
          ${tableOptions('(none: use the Recon choice on the Projects page)', initial.table || '')}
        </select>
        <small class="text-muted">Used by a run with this preset in place of the Recon choice.</small>
      </div>

      <div class="form-group">
        <label><strong>Languages</strong>
          <a href="#" id="preset-all" class="small" style="margin-left:.5rem">all</a> ·
          <a href="#" id="preset-none" class="small">none</a></label>
        <div id="preset-languages" class="preset-checks">
          ${langs.map(lg => `<label class="mr-3 mb-1"><input type="checkbox" class="preset-lang"
              value="${esc(lg)}"${!initial.languages || initial.languages.includes(lg) ? ' checked' : ''}>
              ${esc(lg)}</label>`).join('')}
        </div>
        <small class="text-muted">Languages left out are not run (nor are they taken from the tree).</small>
      </div>

      ${multi.length ? `
      <div class="form-group">
        <label><strong>Lexicons</strong> <span class="text-muted small">
          (for a language with more than one)</span></label>
        ${multi.map(lg => `
          <div class="preset-row mb-1">
            <span class="preset-label">${esc(lg)}</span>
            <select class="form-control form-control-sm preset-grow preset-lexicon"
                data-language="${esc(lg)}">${opts.lexicons[lg].map(f =>
                  `<option value="${esc(f)}"${f === ((initial.lexicons || {})[lg] || opts.own[lg]) ? ' selected' : ''}>${esc(f)}</option>`
                ).join('')}</select>
          </div>`).join('')}
      </div>` : ''}

      <div class="form-group">
        <div class="form-check">
          <input type="checkbox" class="form-check-input" id="preset-staged"${staged ? ' checked' : ''}>
          <label class="form-check-label" for="preset-staged"><strong>Reconstruct in stages</strong>
            (a tree of proto-languages)</label>
        </div>
        <div id="preset-tree" class="mt-2"></div>
      </div>

      <div class="form-group">
        <label><strong>Columns</strong> <span class="text-muted small">
          (a language that reads another's column of the table)</span></label>
        <div id="preset-columns"></div>
        <button type="button" id="preset-add-column" class="btn btn-sm btn-outline-secondary">
          <i class="fas fa-plus"></i> Borrow a column</button>
      </div>`;

    el('preset-all').onclick  = e => { e.preventDefault(); setAll(true); };
    el('preset-none').onclick = e => { e.preventDefault(); setAll(false); };
    el('preset-staged').onchange = () => {
      staged = el('preset-staged').checked;
      if (staged && !rows.length) rows.push({ name: '', daughters: [], table: '' });
      renderTree();
    };
    el('preset-add-column').onclick = () => {
      borrow.push({ language: langs[0] || '', source: langs[1] || langs[0] || '' });
      renderColumns();
    };
    renderTree();
    renderColumns();
  }

  function setAll(on) {
    document.querySelectorAll('.preset-lang').forEach(c => { c.checked = on; });
  }

  /* The tree: one row per proto-language, the top first; its daughters are
     languages or other proto-languages of the tree. */
  function renderTree() {
    const box = el('preset-tree');
    if (!staged) { box.innerHTML = ''; return; }
    const protos = rows.map(r => r.name.trim()).filter(Boolean);
    box.innerHTML = rows.map((r, i) => {
      const others = protos.filter(p => p !== r.name.trim());
      const choices = opts.languages.concat(others);
      return `<div class="card card-body py-2 mb-2 preset-proto" data-row="${i}">
        <div class="preset-row mb-1">
          <input type="text" class="form-control form-control-sm preset-grow preset-proto-name"
               placeholder="proto-language, e.g. PIR" value="${esc(r.name)}">
          <select class="form-control form-control-sm preset-grow preset-proto-table">
               ${tableOptions('table: the one named after it', r.table)}</select>
          <button type="button" class="btn btn-sm btn-outline-danger
               preset-proto-del" title="Remove this proto-language">&times;</button>
        </div>
        <div class="preset-checks small">
          ${choices.length ? choices.map(c => `<label class="mr-3 mb-0"><input type="checkbox"
              class="preset-daughter" value="${esc(c)}"${r.daughters.includes(c) ? ' checked' : ''}>
              ${esc(c)}</label>`).join('') : '<span class="text-muted">no languages</span>'}
        </div></div>`;
    }).join('') + `<button type="button" id="preset-add-proto" class="btn btn-sm btn-outline-secondary">
          <i class="fas fa-plus"></i> Add a proto-language</button>`;

    el('preset-add-proto').onclick = () => {
      rows.push({ name: '', daughters: [], table: '' });
      renderTree();
    };
    box.querySelectorAll('.preset-proto').forEach(card => {
      const i = +card.dataset.row, r = rows[i];
      const name = card.querySelector('.preset-proto-name');
      name.oninput  = () => { r.name = name.value; };
      name.onchange = () => {              // others may now choose it as a daughter
        r.name = name.value; syncRows(); renderTree();
      };
      card.querySelector('.preset-proto-table').onchange = e => { r.table = e.target.value; };
      card.querySelector('.preset-proto-del').onclick = () => {
        rows.splice(i, 1); renderTree();
      };
      card.querySelectorAll('.preset-daughter').forEach(cb => {
        cb.onchange = () => {
          r.daughters = r.daughters.filter(d => d !== cb.value);
          if (cb.checked) r.daughters.push(cb.value);
        };
      });
    });
  }

  /* A renamed proto-language is dropped from the daughters that named it. */
  function syncRows() {
    const known = new Set(opts.languages.concat(rows.map(r => r.name.trim()).filter(Boolean)));
    rows.forEach(r => { r.daughters = r.daughters.filter(d => known.has(d)); });
  }

  function renderColumns() {
    const box = el('preset-columns');
    const pick = (value, cls) => `<select class="form-control form-control-sm preset-short ${cls}">${
      opts.languages.map(lg => `<option${lg === value ? ' selected' : ''}>${esc(lg)}</option>`).join('')
    }</select>`;
    box.innerHTML = borrow.map((b, i) => `
      <div class="preset-row mb-1" data-row="${i}">
        ${pick(b.language, 'preset-col-lang')}
        <span>reads the column of</span>
        ${pick(b.source, 'preset-col-src')}
        <button type="button" class="btn btn-sm btn-outline-danger
             preset-col-del" title="Remove">&times;</button>
      </div>`).join('');
    box.querySelectorAll('[data-row]').forEach(row => {
      const b = borrow[+row.dataset.row];
      row.querySelector('.preset-col-lang').onchange = e => { b.language = e.target.value; };
      row.querySelector('.preset-col-src').onchange  = e => { b.source   = e.target.value; };
      row.querySelector('.preset-col-del').onclick   = () => {
        borrow.splice(+row.dataset.row, 1); renderColumns();
      };
    });
  }

  /* The setup the dialog shows, as the server's RunSetup.from_dict takes it. */
  function collect() {
    const langs = [...document.querySelectorAll('.preset-lang')];
    const chosen = langs.filter(c => c.checked).map(c => c.value);
    const setup = { table: el('preset-table').value || null };
    if (chosen.length !== langs.length) setup.languages = chosen;     // all of them: leave it out

    const lexicons = {};
    Object.entries(initial.lexicons || {}).forEach(([lg, f]) => {   // a language the dialog has no choice for
      if (!document.querySelector(`.preset-lexicon[data-language="${CSS.escape(lg)}"]`)) lexicons[lg] = f;
    });
    document.querySelectorAll('.preset-lexicon').forEach(s => {
      if (s.value !== opts.own[s.dataset.language]) lexicons[s.dataset.language] = s.value;
    });
    setup.lexicons = lexicons;

    if (staged) {
      const tree = {}, tables = {};
      rows.forEach(r => {
        const name = r.name.trim();
        if (!name) return;
        tree[name] = r.daughters;
        if (r.table) tables[name] = r.table;
      });
      setup.tree = tree; setup.tables = tables;
    }
    const columns = {};
    borrow.forEach(b => { if (b.language !== b.source) columns[b.language] = b.source; });
    setup.columns = columns;
    return setup;
  }

  function problem() {
    const name = el('preset-name').value.trim();
    if (!name) return 'Give it a name.';
    if (!/^[\w-]+$/.test(name)) return 'Use letters, digits, - and _ only.';
    if (name !== editing && opts.existing.includes(name)) return `There is already a preset called ${name}.`;
    if (!document.querySelector('.preset-lang:checked')) return 'Choose at least one language.';
    if (staged) {
      if (rows.some(r => !r.name.trim())) return 'Every proto-language needs a name.';
      const bare = rows.find(r => !r.daughters.length);
      if (bare) return `${bare.name.trim()} has no daughters: tick the languages it is reconstructed from.`;
    }
    return null;
  }

  function showError(text) {
    const box = el('preset-error');
    box.textContent = text;
    box.style.display = '';
  }

  /* A chosen preset is kept after saving; the dropdown is refilled from the
     server's list. */
  function refill(presets, wanted) {
    const sel = el(`sel-preset-${project}`);
    if (!sel) return;
    fill(sel, presets, wanted);
    try {
      if (wanted) localStorage.setItem(lsKey(project), wanted);
      else        localStorage.removeItem(lsKey(project));
    } catch (e) { /* optional */ }
  }

  function save() {
    const why = problem();
    if (why) { showError(why); return; }
    const name = el('preset-name').value.trim();
    const btn  = el('preset-save');
    btn.disabled = true;
    // the same name as the one being edited changes it in place; another is a new preset
    const inPlace = editing && name === editing;
    const url = `/api/presets/${encodeURIComponent(project)}` + (inPlace ? `/${encodeURIComponent(name)}` : '');
    fetch(url, {
      method: inPlace ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, setup: collect() }),
    })
      .then(r => r.json())
      .then(data => {
        if (data.error) { showError(data.error); return; }
        window.jQuery('#preset-modal').modal('hide');
        refill(data.presets, data.name);
      })
      .catch(err => showError(`Could not save: ${err}`))
      .finally(() => { btn.disabled = false; });
  }

  function remove() {
    if (!editing) return;
    if (!confirm(`Delete the preset ${editing}? This cannot be undone.`)) return;
    const sel = el(`sel-preset-${project}`);
    const kept = sel && sel.dataset.last !== editing ? sel.dataset.last : '';
    fetch(`/api/presets/${encodeURIComponent(project)}/${encodeURIComponent(editing)}`,
          { method: 'DELETE' })
      .then(r => r.json())
      .then(data => {
        if (data.error) { showError(data.error); return; }
        window.jQuery('#preset-modal').modal('hide');
        refill(data.presets, kept);
      })
      .catch(err => showError(`Could not delete: ${err}`));
  }

  document.addEventListener('click', e => {
    if (!e.target.closest) return;
    if (e.target.closest('#preset-save')) save();
    else if (e.target.closest('#preset-delete')) remove();
  });

  return { makeSelect, fill, optionsHtml, selected, syncRecon, open };
})();
