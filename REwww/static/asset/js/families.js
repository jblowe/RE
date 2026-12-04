/* Families tab: the families above the word of a run (stems, roots), for a
 * run whose table of correspondences has a morphology.
 *
 * A level is the <families> section of the run's sets XML rendered by
 * styles/families2html.xsl, through /api/tab/<run>/families?level=…; it is
 * fetched when the tab is first shown and when another level is chosen.
 * The search, the hiding of families that hold one thing and the counts
 * are done here, on the page, in any view the stylesheet made (the Browse
 * tab shows them too); the tab keeps them from level to level and run to
 * run. A set's id shows it in the Sets tab; "… n more" opens a set's
 * other analyses.
 */
const FamiliesPane = (function () {
  'use strict';

  let runId = null;          // the run whose families are in the tab, or being fetched
  let level = '';            // the level the tab shows ('' until one is: the coarsest)
  let timer = null;
  const st = { q: '', hideSingle: false, counts: true };   // the tab's toolbar
  const text = new WeakMap(); // a family: its text to search, {raw, folded}

  function view() { return document.getElementById('families-content'); }

  /* A new run: its families are fetched when the tab is next shown. */
  function reset() { runId = null; }

  function show() {
    if (typeof currentRunId === 'undefined' || !currentRunId) return;
    if (runId !== currentRunId) load(currentRunId, level);
  }

  function load(run, wanted) {
    const el = view();
    if (!el) return;
    runId = run;
    el.innerHTML = `<p class="text-muted">${spinnerHtml()}Loading…</p>`;
    const query = wanted ? `?level=${encodeURIComponent(wanted)}` : '';
    fetch(`/api/tab/${encodeURIComponent(run)}/families${query}`)
      .then(r => r.text())
      .then(html => {
        if (runId !== run) return;           // another run was asked for since
        el.innerHTML = html;
        const fv = el.querySelector('.fam-view');
        if (fv) { level = fv.dataset.level; sync(fv); }
      })
      .catch(err => {
        if (runId !== run) return;
        runId = null;
        el.innerHTML = `<p class="text-danger">Error: ${err}</p>`;
      });
  }

  /* The tab's toolbar as it was, and the families it shows. */
  function sync(fv) {
    const search = fv.querySelector('.fam-search');
    if (search) search.value = st.q;
    const hide = fv.querySelector('.fam-hide-single');
    if (hide) hide.checked = st.hideSingle;
    const counts = fv.querySelector('.fam-counts-toggle');
    if (counts) counts.checked = st.counts;
    fv.classList.toggle('fam-no-counts', !st.counts);
    filter(fv);
  }

  /* Letters without their diacritics, in lower case: krǫgl → krogl. */
  function fold(s) { return s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase(); }

  /* A family's keys, meanings, reconstructions and reflexes (with their
     languages); not the analyses folded away. */
  function searchText(fam) {
    let t = text.get(fam);
    if (!t) {
      const copy = fam.cloneNode(true);
      copy.querySelectorAll('.fam-more-list, .fam-more, .fam-counts').forEach(n => n.remove());
      const raw = copy.textContent.normalize('NFC').toLowerCase();
      t = { raw, folded: fold(raw) };
      text.set(fam, t);
    }
    return t;
  }

  /* A query with diacritics is matched as written; one without, ignoring
     them (krogl finds √krǫgl, krǫgl does not find krog-). */
  function matcher(q) {
    q = q.trim();
    if (!q) return null;
    if (/\p{M}/u.test(q.normalize('NFD'))) {
      const want = q.normalize('NFC').toLowerCase();
      return fam => searchText(fam).raw.includes(want);
    }
    const want = fold(q);
    return fam => searchText(fam).folded.includes(want);
  }

  /* A view's families as its toolbar's search and "Hide …" have them. */
  function filter(fv) {
    const fams = fv.querySelectorAll('.fam');
    const search = fv.querySelector('.fam-search');
    const hide = fv.querySelector('.fam-hide-single');
    const match = matcher(search ? search.value : '');
    const hideSingle = !!(hide && hide.checked);
    let shown = 0;
    fams.forEach(fam => {
      const visible = (!hideSingle || !fam.hasAttribute('data-single'))
                      && (!match || match(fam));
      fam.classList.toggle('d-none', !visible);
      if (visible) shown++;
    });
    const out = fv.querySelector('.fam-shown');
    if (out) out.textContent = shown === fams.length ? '' : `${shown} of ${fams.length} shown`;
  }

  /* The set in the Sets tab, scrolled to and lit for a moment. */
  function showInSets(setId) {
    activateTab('tab-sets');
    const cell = document.querySelector(`#sets-content [data-set-num="${CSS.escape(setId)}"]`);
    if (!cell) return;
    const row = cell.closest('tr') || cell.closest('li') || cell;
    row.scrollIntoView({ behavior: 'smooth', block: 'center' });
    row.classList.add('fam-flash');
    setTimeout(() => row.classList.remove('fam-flash'), 2000);
  }

  function inTab(node) { return !!node.closest('#families-content'); }

  document.addEventListener('click', e => {
    const fv = e.target.closest('.fam-view');
    if (!fv) return;
    const levelBtn = e.target.closest('[data-fam-level]');
    if (levelBtn) {
      if (!levelBtn.classList.contains('active') && runId && inTab(fv)) {
        load(runId, levelBtn.dataset.famLevel);
      }
      return;
    }
    const setLink = e.target.closest('.fam-set-link');
    if (setLink) {
      e.preventDefault();
      showInSets(setLink.dataset.setNum);
      return;
    }
    const more = e.target.closest('.fam-more');
    if (more) {
      const list = more.closest('.fam-set, .fam-joined').querySelector('.fam-more-list');
      if (!list) return;
      const open = list.classList.toggle('open');
      more.setAttribute('aria-expanded', open ? 'true' : 'false');
      more.textContent = open ? 'fewer' : `… ${more.dataset.more} more`;
    }
  });
  document.addEventListener('input', e => {
    if (!e.target.classList.contains('fam-search')) return;
    const fv = e.target.closest('.fam-view');
    if (!fv) return;
    if (inTab(fv)) st.q = e.target.value;
    clearTimeout(timer);
    timer = setTimeout(() => filter(fv), 150);
  });
  document.addEventListener('change', e => {
    const fv = e.target.closest('.fam-view');
    if (!fv) return;
    if (e.target.classList.contains('fam-hide-single')) {
      if (inTab(fv)) st.hideSingle = e.target.checked;
      filter(fv);
    } else if (e.target.classList.contains('fam-counts-toggle')) {
      if (inTab(fv)) st.counts = e.target.checked;
      fv.classList.toggle('fam-no-counts', !e.target.checked);
    }
  });

  return { show, reset };
})();
